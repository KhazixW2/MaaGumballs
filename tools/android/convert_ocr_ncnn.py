#!/usr/bin/env python3
"""把 ppocr 的 onnx 模型转成 ncnn，供 MaaFramework 的 NCNN 推理后端使用（仅 Android）。

用固定版本的 pnnx 转换 MaaCommonAssets/OCR/ppocr_v4/zh_cn 下的 det.onnx、rec.onnx，
产物连同开启 fp16 的 sidecar 一起写到 assets/ocr_ncnn/ppocr_v4/zh_cn；
打包时由 tools/android/stage.py 拷进资源的 OCR 目录，和 onnx 模型放在一起。

产物是提交进仓库的，平时不用跑。换 pnnx 版本或更新 onnx 模型后重新生成并提交：

    python tools/android/convert_ocr_ncnn.py --pnnx <pnnx 可执行文件>

pnnx 可执行文件从 https://github.com/pnnx/pnnx/releases 下载，版本必须是 PNNX_VERSION。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# 换 pnnx 版本会改变产物，必须整组重新生成并提交
PNNX_VERSION = "20261020"

DEFAULT_SOURCE = ROOT / "assets" / "MaaCommonAssets" / "OCR" / "ppocr_v4" / "zh_cn"
DEFAULT_OUT = ROOT / "assets" / "ocr_ncnn" / "ppocr_v4" / "zh_cn"

MODELS = ("det", "rec")

# 来源记录：打包时（tools/android/stage.py）用它核对 OCR 目录里的 onnx 就是转出这套 ncnn 的那一套。
# 只记 onnx：keys.txt 是文本文件，换行符会随检出的平台变化
MANIFEST_NAME = "manifest.json"
SOURCE_MODEL_FILES = ("det.onnx", "rec.onnx")

# ncnn 参数文件首行的魔数
NCNN_PARAM_MAGIC = "7767517"

# MaaFramework 默认按 fp32 跑 ncnn，只为和 onnxruntime 的分数对齐；
# fp16 更快但会损失精度，按模型放进 sidecar 里开启。框架只认 options 下的这三个键
FP16_SIDECAR = {
    "options": {
        "use_fp16_packed": True,
        "use_fp16_storage": True,
        "use_fp16_arithmetic": True,
    }
}


def validate_ncnn_param(text: str, name: str) -> None:
    """检查 pnnx 吐出来的参数文件像一份能加载的 ncnn 模型，不像就抛 ValueError。"""
    lines = text.splitlines()
    if not lines or lines[0].strip() != NCNN_PARAM_MAGIC:
        raise ValueError(f"{name}: 首行不是 ncnn 魔数 {NCNN_PARAM_MAGIC}：{lines[:1]}")
    header = lines[1].split() if len(lines) > 1 else []
    if len(header) < 2 or not header[0].isdigit():
        raise ValueError(f"{name}: 第二行应该是层数和 blob 数：{lines[1:2]}")
    layer_count = int(header[0])
    layers = [line for line in lines[2:] if line.strip()]
    if len(layers) != layer_count:
        raise ValueError(f"{name}: 声明 {layer_count} 层，实际 {len(layers)} 层")
    if not any(line.split()[0] == "Input" for line in layers):
        raise ValueError(f"{name}: 没有 Input 层")


def write_fp16_sidecar(path: Path) -> None:
    """写 det.ncnn.json / rec.ncnn.json，让 MaaFramework 用 fp16 加载这个模型。"""
    path.write_text(json.dumps(FP16_SIDECAR, indent=4) + "\n", encoding="utf-8")


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as model:
        for chunk in iter(lambda: model.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_manifest(path: Path, source: Path) -> None:
    """写下 pnnx 版本和来源 onnx 的 sha256。"""
    manifest = {
        "pnnx_version": PNNX_VERSION,
        "source": {name: sha256_of(source / name) for name in SOURCE_MODEL_FILES},
    }
    path.write_text(json.dumps(manifest, indent=4) + "\n", encoding="utf-8")


def prepare_pnnx(pnnx: str | Path) -> Path:
    """把 --pnnx 解析成绝对路径并确认它在。

    转换是在临时目录里跑的，相对路径到那儿就找不到了。
    """
    resolved = Path(pnnx).expanduser().resolve()
    if not resolved.is_file():
        raise SystemExit(f"[convert] 找不到 pnnx：{pnnx}")
    return resolved


def unverified_pnnx_version_warning(pnnx: Path) -> str | None:
    """pnnx 不报告自己的版本，只能看路径里有没有那串版本号；对不上就返回一句提醒。

    返回 None 表示路径里带着期望的版本号（这不能证明二进制就是那个版本，只是没理由怀疑）。
    """
    if any(PNNX_VERSION in part for part in pnnx.parts):
        return None
    return (
        f"[convert] 提醒：请确认 {pnnx} 是 pnnx {PNNX_VERSION}，"
        "其他版本转出来的产物不保证和仓库里的一致"
    )


def run_pnnx(pnnx: Path, onnx: Path, workdir: Path) -> None:
    """在 workdir 里对 onnx 跑 pnnx，失败时把它的输出带出来。"""
    # pnnx 默认 fp16=1（权重直接存成 fp16）；这里保持 fp32 权重，精度只由 sidecar 决定，
    # 这样某个模型在真机上精度不行时，删掉 sidecar 就能回到 fp32，不用重新转换
    result = subprocess.run(
        [str(pnnx), onnx.name, "fp16=0"],
        cwd=workdir,
        check=False,
        capture_output=True,
    )
    if result.returncode != 0:
        output = result.stderr.decode("utf-8", errors="replace").strip()
        raise SystemExit(
            f"[convert] pnnx 转换 {onnx.name} 失败（退出码 {result.returncode}）：\n{output}"
        )


def convert_model(pnnx: Path, onnx: Path, workdir: Path) -> tuple[Path, Path]:
    """转换一个 onnx，返回 (ncnn.param, ncnn.bin)。"""
    stem = onnx.stem
    shutil.copy2(onnx, workdir / onnx.name)
    run_pnnx(pnnx, onnx, workdir)
    param = workdir / f"{stem}.ncnn.param"
    bin_file = workdir / f"{stem}.ncnn.bin"
    for path in (param, bin_file):
        if not path.is_file() or path.stat().st_size == 0:
            raise SystemExit(
                f"[convert] pnnx 没有生成 {path.name}，检查 pnnx 是否能正常转换 {onnx.name}"
            )
    return param, bin_file


def convert_ocr_models(pnnx: Path, source: Path, out: Path) -> list[Path]:
    """转换 det、rec 两个模型，连同 fp16 sidecar 和来源记录一起写到 out；返回写出的文件。

    整组都转成功后才落盘：转到一半失败时，out 里留着的是上一套完整的模型，不会一半新一半旧。
    """
    with tempfile.TemporaryDirectory(prefix="ocr2ncnn-") as tmp:
        workdir = Path(tmp)
        pending = workdir / "out"
        pending.mkdir()
        for stem in MODELS:
            onnx = source / f"{stem}.onnx"
            if not onnx.is_file():
                raise SystemExit(f"[convert] 找不到 {onnx}")
            param, bin_file = convert_model(pnnx, onnx, workdir)
            validate_ncnn_param(param.read_text(encoding="utf-8"), param.name)

            for path in (param, bin_file):
                shutil.copy2(path, pending / path.name)
            write_fp16_sidecar(pending / f"{stem}.ncnn.json")
        write_manifest(pending / MANIFEST_NAME, source)

        out.mkdir(parents=True, exist_ok=True)
        written = []
        for path in sorted(pending.iterdir()):
            shutil.copy2(path, out / path.name)
            written.append(out / path.name)
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pnnx",
        required=True,
        help=f"pnnx {PNNX_VERSION} 的可执行文件路径",
    )
    parser.add_argument(
        "--source", default=str(DEFAULT_SOURCE), help="放 det.onnx、rec.onnx 的目录"
    )
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="产物目录")
    args = parser.parse_args()

    pnnx = prepare_pnnx(Path(args.pnnx))
    warning = unverified_pnnx_version_warning(pnnx)
    if warning:
        print(warning)
    written = convert_ocr_models(pnnx, Path(args.source), Path(args.out))
    for path in written:
        shown = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        print(f"[convert] {shown}  {path.stat().st_size} 字节")
    return 0


if __name__ == "__main__":
    sys.exit(main())
