"""tools/android/convert_ocr_ncnn.py 的单测：参数文件校验、来源清单、产物落盘的时机。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT_PATH = (
    Path(__file__).resolve().parents[1] / "tools" / "android" / "convert_ocr_ncnn.py"
)

VALID_PARAM = (
    "7767517\n"
    "2 2\n"
    "Input            data                     0 1 data 0 4 640 640\n"
    "Convolution       conv1                    1 1 data conv1 0 16 3 3 1 1 1 1"
)


def load_converter():
    spec = importlib.util.spec_from_file_location("convert_ocr_ncnn", SCRIPT_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def make_source(tmp_path: Path) -> Path:
    """搭一个 OCR 目录：两个 onnx 模型和 keys.txt，各写不一样的内容好分辨。"""
    source = tmp_path / "source"
    source.mkdir()
    (source / "det.onnx").write_bytes(b"det-weights")
    (source / "rec.onnx").write_bytes(b"rec-weights")
    (source / "keys.txt").write_bytes(b"keys")
    return source


def fake_pnnx(fail_on: str | None = None):
    """冒充 pnnx：不跑真模型，直接写出结构合法的参数文件。"""

    def run(pnnx: Path, onnx: Path, workdir: Path) -> None:
        if onnx.stem == fail_on:
            raise SystemExit("pnnx failed")
        (workdir / f"{onnx.stem}.ncnn.param").write_text(VALID_PARAM, encoding="utf-8")
        (workdir / f"{onnx.stem}.ncnn.bin").write_bytes(f"{onnx.stem}-ncnn".encode())

    return run


def test_validate_ncnn_param_accepts_a_well_formed_model() -> None:
    converter = load_converter()

    converter.validate_ncnn_param(VALID_PARAM, "det.ncnn.param")


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("", "首行不是 ncnn 魔数"),
        ("not-ncnn\n1 1\nInput x 0 1 y", "首行不是 ncnn 魔数"),
        ("7767517", "第二行应该是层数和 blob 数"),
        ("7767517\nabc 3\nInput x 0 1 y", "第二行应该是层数和 blob 数"),
        ("7767517\n3 3\nInput x 0 1 y", "声明 3 层，实际 1 层"),
        ("7767517\n1 1\nConvolution c 1 1 x y", "没有 Input 层"),
    ],
)
def test_validate_ncnn_param_rejects_broken_files(text: str, reason: str) -> None:
    converter = load_converter()

    with pytest.raises(ValueError, match=reason):
        converter.validate_ncnn_param(text, "det.ncnn.param")


def test_write_fp16_sidecar_turns_on_every_fp16_option(tmp_path: Path) -> None:
    converter = load_converter()
    sidecar = tmp_path / "rec.ncnn.json"

    converter.write_fp16_sidecar(sidecar)

    assert json.loads(sidecar.read_text(encoding="utf-8")) == {
        "options": {
            "use_fp16_packed": True,
            "use_fp16_storage": True,
            "use_fp16_arithmetic": True,
        }
    }


def test_prepare_pnnx_resolves_a_relative_path_from_the_callers_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    converter = load_converter()
    pnnx = tmp_path / f"pnnx-{converter.PNNX_VERSION}-windows" / "pnnx.exe"
    pnnx.parent.mkdir()
    pnnx.write_bytes(b"")
    monkeypatch.chdir(tmp_path)

    # 转换是在临时目录里跑的，相对路径到那儿就找不到了，必须先解析成绝对路径
    prepared = converter.prepare_pnnx(pnnx.parent.name + "/" + pnnx.name)

    assert prepared == pnnx.resolve()


def test_prepare_pnnx_fails_when_the_executable_does_not_exist(tmp_path: Path) -> None:
    converter = load_converter()

    with pytest.raises(SystemExit, match="找不到 pnnx"):
        converter.prepare_pnnx(tmp_path / "nowhere" / "pnnx.exe")


def test_version_warning_is_silent_when_the_path_names_the_pinned_version() -> None:
    converter = load_converter()

    assert (
        converter.unverified_pnnx_version_warning(
            Path("tools") / f"pnnx-{converter.PNNX_VERSION}-windows" / "pnnx.exe"
        )
        is None
    )


def test_version_warning_names_the_pinned_version_when_the_path_does_not() -> None:
    converter = load_converter()

    warning = converter.unverified_pnnx_version_warning(Path("tools") / "pnnx.exe")

    assert warning is not None
    assert converter.PNNX_VERSION in warning


def test_run_pnnx_reports_the_exit_code_and_the_tool_output_when_conversion_fails(
    tmp_path: Path,
) -> None:
    converter = load_converter()
    onnx = tmp_path / "det.onnx"
    onnx.write_bytes(b"onnx")

    # 用解释器冒充 pnnx：它会把 det.onnx 当脚本去跑，退出码非零，并在 stderr 里点名这个文件
    with pytest.raises(SystemExit) as failure:
        converter.run_pnnx(Path(sys.executable), onnx, tmp_path)

    assert "退出码" in str(failure.value)
    assert "det.onnx" in str(failure.value)


def test_convert_publishes_nothing_when_a_later_model_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    converter = load_converter()
    source = make_source(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    for name in ("det.ncnn.bin", "rec.ncnn.bin"):
        (out / name).write_bytes(b"previous-model")
    monkeypatch.setattr(converter, "run_pnnx", fake_pnnx(fail_on="rec"))

    # det 转成功了也不能落盘，否则 out 里会是一新一半旧的一套
    with pytest.raises(SystemExit, match="pnnx failed"):
        converter.convert_ocr_models(Path("pnnx"), source, out)

    assert sorted(p.name for p in out.iterdir()) == ["det.ncnn.bin", "rec.ncnn.bin"]
    assert (out / "det.ncnn.bin").read_bytes() == b"previous-model"
    assert (out / "rec.ncnn.bin").read_bytes() == b"previous-model"


def test_convert_writes_the_models_and_a_manifest_naming_their_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    converter = load_converter()
    source = make_source(tmp_path)
    out = tmp_path / "out"
    monkeypatch.setattr(converter, "run_pnnx", fake_pnnx())

    written = converter.convert_ocr_models(Path("pnnx"), source, out)

    assert sorted(path.name for path in written) == [
        "det.ncnn.bin",
        "det.ncnn.json",
        "det.ncnn.param",
        "manifest.json",
        "rec.ncnn.bin",
        "rec.ncnn.json",
        "rec.ncnn.param",
    ]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest == {
        "pnnx_version": converter.PNNX_VERSION,
        "source": {
            "det.onnx": hashlib.sha256(b"det-weights").hexdigest(),
            "rec.onnx": hashlib.sha256(b"rec-weights").hexdigest(),
        },
    }
