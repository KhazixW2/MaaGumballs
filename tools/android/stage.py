#!/usr/bin/env python3
"""把仓库里的 PI 资源摊平到 Android/stage，供 Android/profile.yaml 使用。

布局与桌面端 tools/install.py 安装出来的目录一致：
    stage/interface.json   ← assets/interface.json（可注入 version）
    stage/resource/        ← assets/resource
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
    ocr_dst = out / "resource" / "base" / "model" / "ocr"
    ocr_src = ROOT / "assets" / "MaaCommonAssets" / "OCR" / "ppocr_v4" / "zh_cn"
    if not ocr_dst.exists():
        if ocr_src.is_dir():
            shutil.copytree(ocr_src, ocr_dst, dirs_exist_ok=True)
            print(f"[stage] OCR 模型：{ocr_src.relative_to(ROOT)} -> resource/base/model/ocr")
        else:
            print("[stage] 警告：找不到 OCR 模型（assets/MaaCommonAssets 子模块没拉？）")

    print(f"[stage] 已生成：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
