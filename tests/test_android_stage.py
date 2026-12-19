"""tools/android/stage.py 的单测：Android 打包时 OCR 目录要带上 ncnn 模型。"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "tools" / "android" / "stage.py"

NCNN_FILES = (
    "det.ncnn.param",
    "det.ncnn.bin",
    "det.ncnn.json",
    "rec.ncnn.param",
    "rec.ncnn.bin",
    "rec.ncnn.json",
)


def load_stage():
    spec = importlib.util.spec_from_file_location("android_stage", SCRIPT_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def write_ncnn_source(root: Path, names: tuple[str, ...] = NCNN_FILES) -> Path:
    source = root / "ocr_ncnn"
    source.mkdir(parents=True)
    for name in names:
        (source / name).write_bytes(name.encode("ascii"))
    return source


def test_stage_ocr_ncnn_copies_every_model_file_next_to_the_onnx_models(
    tmp_path: Path,
) -> None:
    stage = load_stage()
    source = write_ncnn_source(tmp_path)
    ocr_dir = tmp_path / "model" / "ocr"
    ocr_dir.mkdir(parents=True)
    (ocr_dir / "det.onnx").write_bytes(b"onnx")

    copied = stage.stage_ocr_ncnn(ocr_dir, ncnn_src=source)

    assert sorted(copied) == sorted(NCNN_FILES)
    assert sorted(p.name for p in ocr_dir.iterdir()) == sorted(
        NCNN_FILES + ("det.onnx",)
    )
    assert (ocr_dir / "rec.ncnn.bin").read_bytes() == b"rec.ncnn.bin"


def test_stage_ocr_ncnn_fails_when_a_model_file_is_missing(tmp_path: Path) -> None:
    stage = load_stage()
    incomplete = tuple(name for name in NCNN_FILES if name != "rec.ncnn.bin")
    source = write_ncnn_source(tmp_path, incomplete)
    ocr_dir = tmp_path / "model" / "ocr"
    ocr_dir.mkdir(parents=True)

    with pytest.raises(SystemExit, match="rec.ncnn.bin"):
        stage.stage_ocr_ncnn(ocr_dir, ncnn_src=source)

    assert list(ocr_dir.iterdir()) == []


def test_stage_ocr_ncnn_fails_when_the_source_directory_is_absent(
    tmp_path: Path,
) -> None:
    stage = load_stage()
    ocr_dir = tmp_path / "model" / "ocr"
    ocr_dir.mkdir(parents=True)

    with pytest.raises(SystemExit, match="det.ncnn.param"):
        stage.stage_ocr_ncnn(ocr_dir, ncnn_src=tmp_path / "missing")


def make_fake_repo(root: Path, with_onnx: bool = True) -> None:
    """搭一个最小的仓库布局：interface.json、资源目录、OCR 的 onnx 与 ncnn 来源。"""
    assets = root / "assets"
    (assets / "resource" / "base" / "pipeline").mkdir(parents=True)
    (assets / "resource" / "base" / "pipeline" / "a.json").write_text(
        "{}", encoding="utf-8"
    )
    (assets / "interface.json").write_text(
        json.dumps({"name": "demo"}), encoding="utf-8"
    )
    onnx_dir = assets / "MaaCommonAssets" / "OCR" / "ppocr_v4" / "zh_cn"
    if with_onnx:
        onnx_dir.mkdir(parents=True)
        for name in ("det.onnx", "rec.onnx", "keys.txt"):
            (onnx_dir / name).write_bytes(b"onnx-model")
    ncnn_dir = assets / "ocr_ncnn" / "ppocr_v4" / "zh_cn"
    ncnn_dir.mkdir(parents=True)
    for name in NCNN_FILES:
        (ncnn_dir / name).write_bytes(b"ncnn-model")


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
        NCNN_FILES + ("det.onnx", "rec.onnx", "keys.txt")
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
