"""tools/android/convert_ocr_ncnn.py 的单测：参数文件校验与 fp16 sidecar 的内容。"""

from __future__ import annotations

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


def test_run_pnnx_reports_the_tool_output_when_conversion_fails(tmp_path: Path) -> None:
    converter = load_converter()
    onnx = tmp_path / "det.onnx"
    onnx.write_bytes(b"onnx")

    # 用解释器冒充 pnnx：它会把 det.onnx 当脚本去跑，退出码非零并在 stderr 里说明原因
    with pytest.raises(SystemExit, match="退出码"):
        converter.run_pnnx(Path(sys.executable), onnx, tmp_path)
