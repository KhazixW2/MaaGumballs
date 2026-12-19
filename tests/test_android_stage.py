"""tools/android/stage.py 的单测：Android 打包时 OCR 目录要带上 ncnn 模型。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "tools" / "android" / "stage.py"

NCNN_MODELS = ("det.ncnn.param", "det.ncnn.bin", "rec.ncnn.param", "rec.ncnn.bin")
SIDECARS = ("det.ncnn.json", "rec.ncnn.json")
MANIFEST = "manifest.json"

ONNX_MODEL = b"the-default-onnx-model"


def load_stage():
    spec = importlib.util.spec_from_file_location("android_stage", SCRIPT_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def hashes_of(content: bytes) -> dict[str, str]:
    """manifest.json 里记录的来源：ncnn 模型是从哪一套 onnx 转出来的。"""
    return {
        name: hashlib.sha256(content).hexdigest() for name in ("det.onnx", "rec.onnx")
    }


def write_ncnn_source(
    root: Path,
    names: tuple[str, ...] = NCNN_MODELS + SIDECARS,
    source_hashes: dict[str, str] | None = None,
) -> Path:
    """搭一个 assets/ocr_ncnn 目录：ncnn 文件各写自己的文件名，外加来源清单。"""
    source = root / "ocr_ncnn"
    source.mkdir(parents=True)
    for name in names:
        (source / name).write_bytes(name.encode("ascii"))
    if source_hashes is None:
        source_hashes = hashes_of(ONNX_MODEL)
    (source / MANIFEST).write_text(
        json.dumps({"source": source_hashes}), encoding="utf-8"
    )
    return source


def write_onnx_models(ocr_dir: Path, content: bytes = ONNX_MODEL) -> None:
    ocr_dir.mkdir(parents=True, exist_ok=True)
    for name in ("det.onnx", "rec.onnx", "keys.txt"):
        (ocr_dir / name).write_bytes(content)


def test_stage_ocr_ncnn_copies_models_and_sidecars_next_to_the_onnx_models(
    tmp_path: Path,
) -> None:
    stage = load_stage()
    source = write_ncnn_source(tmp_path)
    ocr_dir = tmp_path / "model" / "ocr"
    write_onnx_models(ocr_dir)

    copied = stage.stage_ocr_ncnn(ocr_dir, source)

    assert sorted(copied) == sorted(NCNN_MODELS + SIDECARS)
    assert sorted(p.name for p in ocr_dir.iterdir()) == sorted(
        NCNN_MODELS + SIDECARS + ("det.onnx", "rec.onnx", "keys.txt")
    )
    assert (ocr_dir / "rec.ncnn.bin").read_bytes() == b"rec.ncnn.bin"


def test_stage_ocr_ncnn_copies_models_when_a_sidecar_was_removed_to_fall_back_to_fp32(
    tmp_path: Path,
) -> None:
    stage = load_stage()
    without_det_sidecar = tuple(
        n for n in NCNN_MODELS + SIDECARS if n != "det.ncnn.json"
    )
    source = write_ncnn_source(tmp_path, without_det_sidecar)
    ocr_dir = tmp_path / "model" / "ocr"
    write_onnx_models(ocr_dir)

    copied = stage.stage_ocr_ncnn(ocr_dir, source)

    assert sorted(copied) == sorted(without_det_sidecar)
    assert not (ocr_dir / "det.ncnn.json").exists()


def test_stage_ocr_ncnn_fails_when_a_model_file_is_missing(tmp_path: Path) -> None:
    stage = load_stage()
    incomplete = tuple(n for n in NCNN_MODELS + SIDECARS if n != "rec.ncnn.bin")
    source = write_ncnn_source(tmp_path, incomplete)
    ocr_dir = tmp_path / "model" / "ocr"
    write_onnx_models(ocr_dir)

    with pytest.raises(SystemExit, match="rec.ncnn.bin"):
        stage.stage_ocr_ncnn(ocr_dir, source)

    assert sorted(p.name for p in ocr_dir.iterdir()) == sorted(
        ("det.onnx", "rec.onnx", "keys.txt")
    )


def test_stage_ocr_ncnn_fails_when_the_source_directory_is_absent(
    tmp_path: Path,
) -> None:
    stage = load_stage()
    ocr_dir = tmp_path / "model" / "ocr"
    write_onnx_models(ocr_dir)

    with pytest.raises(SystemExit, match="det.ncnn.param"):
        stage.stage_ocr_ncnn(ocr_dir, tmp_path / "missing")


def test_stage_ocr_ncnn_fails_when_the_onnx_models_are_not_the_ones_ncnn_came_from(
    tmp_path: Path,
) -> None:
    stage = load_stage()
    source = write_ncnn_source(tmp_path)
    ocr_dir = tmp_path / "model" / "ocr"
    write_onnx_models(ocr_dir, content=b"a-different-ocr-model")

    # 换过 OCR 模型（比如外服适配换了语言）却没重新转换：开着 NCNN 会用到另一套模型
    with pytest.raises(SystemExit, match="不是同一套"):
        stage.stage_ocr_ncnn(ocr_dir, source)

    assert sorted(p.name for p in ocr_dir.iterdir()) == sorted(
        ("det.onnx", "rec.onnx", "keys.txt")
    )


def test_stage_ocr_ncnn_fails_when_the_keys_file_is_missing(tmp_path: Path) -> None:
    stage = load_stage()
    source = write_ncnn_source(tmp_path)
    ocr_dir = tmp_path / "model" / "ocr"
    write_onnx_models(ocr_dir)
    (ocr_dir / "keys.txt").unlink()

    # keys.txt 两套后端共用：没有它，onnx 和 ncnn 都解不出字
    with pytest.raises(SystemExit, match="keys.txt"):
        stage.stage_ocr_ncnn(ocr_dir, source)

    assert sorted(p.name for p in ocr_dir.iterdir()) == ["det.onnx", "rec.onnx"]


def test_read_ncnn_manifest_fails_when_the_manifest_is_missing(tmp_path: Path) -> None:
    stage = load_stage()
    source = tmp_path / "ocr_ncnn"
    source.mkdir()
    (source / "det.ncnn.param").write_bytes(b"param")

    with pytest.raises(SystemExit, match="manifest"):
        stage.read_ncnn_manifest(source)


@pytest.mark.parametrize(
    "manifest", [{}, {"source": "det.onnx"}, {"source": {"det.onnx": 42}}]
)
def test_read_ncnn_manifest_rejects_a_manifest_without_source_hashes(
    tmp_path: Path, manifest: object
) -> None:
    stage = load_stage()
    source = tmp_path / "ocr_ncnn"
    source.mkdir()
    (source / MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(SystemExit, match="manifest"):
        stage.read_ncnn_manifest(source)


def make_fake_repo(
    root: Path,
    with_onnx: bool = True,
    with_ncnn: bool = True,
    staged_model: bytes | None = None,
) -> None:
    """搭一个最小的仓库布局：interface.json、资源目录、OCR 的 onnx 与 ncnn 来源。

    staged_model 不是 None 时，资源目录里预先放一套自己的 OCR 模型（那个目录被 git 忽略，
    开发者或外服适配的 fork 可以换掉它）。
    """
    assets = root / "assets"
    (assets / "resource" / "base" / "pipeline").mkdir(parents=True)
    (assets / "resource" / "base" / "pipeline" / "a.json").write_text(
        "{}", encoding="utf-8"
    )
    (assets / "interface.json").write_text(
        json.dumps({"name": "demo"}), encoding="utf-8"
    )
    if staged_model is not None:
        write_onnx_models(assets / "resource" / "base" / "model" / "ocr", staged_model)
    onnx_dir = assets / "MaaCommonAssets" / "OCR" / "ppocr_v4" / "zh_cn"
    if with_onnx:
        onnx_dir.mkdir(parents=True)
        for name in ("det.onnx", "rec.onnx", "keys.txt"):
            (onnx_dir / name).write_bytes(ONNX_MODEL)
    if with_ncnn:
        ncnn_dir = assets / "ocr_ncnn" / "ppocr_v4" / "zh_cn"
        ncnn_dir.mkdir(parents=True)
        for name in NCNN_MODELS + SIDECARS:
            (ncnn_dir / name).write_bytes(b"ncnn-model")
        (ncnn_dir / MANIFEST).write_text(
            json.dumps({"source": hashes_of(ONNX_MODEL)}), encoding="utf-8"
        )


def run_stage_main(
    stage_module, monkeypatch: pytest.MonkeyPatch, root: Path, out: Path
) -> int:
    monkeypatch.setattr(stage_module, "ROOT", root)
    monkeypatch.setattr(
        sys, "argv", ["stage.py", "--out", str(out), "--version", "v1.2.3"]
    )
    return int(stage_module.main())


def test_main_puts_onnx_and_ncnn_models_in_the_same_ocr_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = load_stage()
    root = tmp_path / "repo"
    make_fake_repo(root)
    out = tmp_path / "stage"

    assert run_stage_main(stage, monkeypatch, root, out) == 0

    ocr_dir = out / "resource" / "base" / "model" / "ocr"
    assert sorted(p.name for p in ocr_dir.iterdir()) == sorted(
        NCNN_MODELS + SIDECARS + ("det.onnx", "rec.onnx", "keys.txt")
    )
    assert (
        json.loads((out / "interface.json").read_text(encoding="utf-8"))["version"]
        == "v1.2.3"
    )


def test_main_fails_when_the_onnx_models_are_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = load_stage()
    root = tmp_path / "repo"
    make_fake_repo(root, with_onnx=False)
    out = tmp_path / "stage"

    with pytest.raises(SystemExit, match="MaaCommonAssets"):
        run_stage_main(stage, monkeypatch, root, out)


def test_main_reads_the_ncnn_models_from_the_repository_being_staged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = load_stage()
    root = tmp_path / "repo"
    make_fake_repo(root, with_ncnn=False)
    out = tmp_path / "stage"

    # 夹具里没有 ncnn 模型：打包必须失败，不能悄悄用当前检出里真实的那一套
    with pytest.raises(SystemExit, match="缺少 ncnn OCR 模型"):
        run_stage_main(stage, monkeypatch, root, out)


def test_main_fails_when_the_resources_carry_a_different_ocr_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    stage = load_stage()
    root = tmp_path / "repo"
    make_fake_repo(root, staged_model=b"a-different-ocr-model")
    out = tmp_path / "stage"

    with pytest.raises(SystemExit, match="不是同一套"):
        run_stage_main(stage, monkeypatch, root, out)
