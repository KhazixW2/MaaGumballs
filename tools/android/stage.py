#!/usr/bin/env python3
"""把仓库里的 PI 资源摊平到 Android/stage，供 Android/profile.yaml 使用。

布局与桌面端 tools/install.py 安装出来的目录一致：
    stage/interface.json   ← assets/interface.json（可注入 version）
    stage/resource/        ← assets/resource（另加 OCR 模型：onnx 来自子模块，ncnn 来自 assets/ocr_ncnn）
    stage/table/           ← assets/table
    stage/agent/           ← agent

只依赖标准库，CI 和本地都能跑：
    python tools/android/stage.py
    python tools/android/stage.py --out Android/stage --version v2.5.4
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

IGNORE = ("__pycache__", ".venv", "*.pyc")

# ncnn 模型与 fp16 sidecar 由 tools/android/convert_ocr_ncnn.py 生成并提交在仓库里。
# 选了 NCNN 推理后框架不会回退 onnxruntime，缺任何一个文件 OCR 都会整片失败
OCR_NCNN_DIR = ROOT / "assets" / "ocr_ncnn" / "ppocr_v4" / "zh_cn"
NCNN_OCR_FILES = (
    "det.ncnn.param",
    "det.ncnn.bin",
    "det.ncnn.json",
    "rec.ncnn.param",
    "rec.ncnn.bin",
    "rec.ncnn.json",
)


def stage_ocr_ncnn(ocr_dst: Path, ncnn_src: Path = OCR_NCNN_DIR) -> list[str]:
    """把 ncnn 模型与 fp16 sidecar 拷进 OCR 目录，和 onnx 模型同目录；返回拷贝的文件名。

    先校验再拷贝，缺文件直接退出：与其出一个 OCR 全挂的包，不如让打包失败。
    """
    missing = [name for name in NCNN_OCR_FILES if not (ncnn_src / name).is_file()]
    if missing:
        raise SystemExit(
            f"[stage] 缺少 ncnn OCR 模型：{', '.join(missing)}"
            f"（{ncnn_src}，用 tools/android/convert_ocr_ncnn.py 重新生成）"
        )

    for name in NCNN_OCR_FILES:
        shutil.copy2(ncnn_src / name, ocr_dst / name)
    print(f"[stage] ncnn OCR 模型：{len(NCNN_OCR_FILES)} 个文件 -> {ocr_dst}")
    return list(NCNN_OCR_FILES)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(ROOT / "Android" / "stage"))
    parser.add_argument(
        "--version",
        default=os.environ.get("GUMBALLS_VERSION", ""),
        help="写入 interface.json 的 version；留空则不写（与桌面 install.py 相同）",
    )
    args = parser.parse_args()

    out = Path(args.out)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    interface = json.loads((ROOT / "assets" / "interface.json").read_text(encoding="utf-8"))
    if args.version:
        interface["version"] = args.version
    (out / "interface.json").write_text(
        json.dumps(interface, ensure_ascii=False, indent=4), encoding="utf-8"
    )

    pairs = [
        (ROOT / "assets" / "resource", out / "resource"),
        (ROOT / "assets" / "table", out / "table"),
        (ROOT / "agent", out / "agent"),
    ]
    for src, dst in pairs:
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns(*IGNORE))
        else:
            print(f"[stage] 跳过不存在的目录：{src.relative_to(ROOT)}")

    # OCR 模型：仓库里没有提交（由子模块 MaaCommonAssets 提供）。
    # 桌面端 install.py 的 configure_ocr_model() 会把它复制到 resource/base/model/ocr；
    # Android 打包同样需要，否则 OCR 识别全挂。
    # onnx 与 ncnn 放在同一个目录：开着 NCNN 开关时读 ncnn，关掉时回到 onnxruntime。
    ocr_dst = out / "resource" / "base" / "model" / "ocr"
    ocr_src = ROOT / "assets" / "MaaCommonAssets" / "OCR" / "ppocr_v4" / "zh_cn"
    if not ocr_dst.exists():
        if not ocr_src.is_dir():
            raise SystemExit(f"[stage] 找不到 OCR 模型：{ocr_src}（assets/MaaCommonAssets 子模块没拉？）")
        shutil.copytree(ocr_src, ocr_dst, dirs_exist_ok=True)
        print(f"[stage] OCR 模型：{ocr_src.relative_to(ROOT)} -> resource/base/model/ocr")

    stage_ocr_ncnn(ocr_dst)

    print(f"[stage] 已生成：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
