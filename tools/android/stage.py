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
import hashlib
import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

IGNORE = ("__pycache__", ".venv", "*.pyc")

# ncnn 模型与 fp16 sidecar 由 tools/android/convert_ocr_ncnn.py 生成并提交在仓库里。
# 选了 NCNN 推理后框架不会回退 onnxruntime，模型文件缺了 OCR 会整片失败
NCNN_REQUIRED_FILES = (
    "det.ncnn.param",
    "det.ncnn.bin",
    "rec.ncnn.param",
    "rec.ncnn.bin",
)
# sidecar 是可选的：删掉某个模型的 sidecar，框架就按 fp32 加载它
NCNN_OPTIONAL_FILES = ("det.ncnn.json", "rec.ncnn.json")
# 转换脚本写下的来源记录：ncnn 模型是从哪一套 onnx 转出来的
NCNN_MANIFEST = "manifest.json"


def ocr_ncnn_dir() -> Path:
    """ncnn 模型的来源目录；按调用时的 ROOT 算，不写在默认参数里。"""
    return ROOT / "assets" / "ocr_ncnn" / "ppocr_v4" / "zh_cn"


def read_ncnn_manifest(ncnn_src: Path) -> dict[str, str]:
    """读出 ncnn 模型的来源（onnx 文件名到 sha256）；读不到或格式不对直接退出。"""
    path = ncnn_src / NCNN_MANIFEST
    try:
        source = json.loads(path.read_text(encoding="utf-8"))["source"]
        valid = isinstance(source, dict) and all(
            isinstance(name, str) and isinstance(digest, str)
            for name, digest in source.items()
        )
    except (OSError, ValueError, KeyError, TypeError):
        valid = False
    if not valid or not source:
        raise SystemExit(
            f"[stage] 读不到 ncnn 模型的来源记录 {path}，"
            "用 tools/android/convert_ocr_ncnn.py 重新生成"
        )
    return source


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as model:
        for chunk in iter(lambda: model.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def stage_ocr_ncnn(ocr_dst: Path, ncnn_src: Path) -> list[str]:
    """把 ncnn 模型与 fp16 sidecar 拷进 OCR 目录，和 onnx 模型同目录；返回拷贝的文件名。

    先校验再拷贝，有问题直接退出：与其出一个 OCR 用错模型的包，不如让打包失败。
    """
    missing = [name for name in NCNN_REQUIRED_FILES if not (ncnn_src / name).is_file()]
    if missing:
        raise SystemExit(
            f"[stage] 缺少 ncnn OCR 模型：{', '.join(missing)}"
            f"（{ncnn_src}，用 tools/android/convert_ocr_ncnn.py 重新生成）"
        )
    source_hashes = read_ncnn_manifest(ncnn_src)

    # ncnn 必须和 OCR 目录里的 onnx 是同一套模型。换了 OCR 模型（比如外服适配换了语言）
    # 却没重新转换时，开着 NCNN 开关会用到另一套模型，识别结果全错
    for name, expected in sorted(source_hashes.items()):
        staged = ocr_dst / name
        if not staged.is_file() or sha256_of(staged) != expected:
            raise SystemExit(
                f"[stage] OCR 目录里的 {name} 和 ncnn 模型不是同一套："
                f"ncnn 来自 {ncnn_src}，按 {NCNN_MANIFEST} 的记录对不上 {ocr_dst}。"
                "换了 OCR 模型就用 tools/android/convert_ocr_ncnn.py --source <新的 onnx 目录> 重新转换"
            )

    # keys.txt 两套后端共用，不记在 manifest 里（文本文件，换行符随检出的平台变化），只查它在不在
    if not (ocr_dst / "keys.txt").is_file():
        raise SystemExit(f"[stage] OCR 目录里缺少 keys.txt：{ocr_dst}")

    copied = []
    for name in NCNN_REQUIRED_FILES + NCNN_OPTIONAL_FILES:
        if (ncnn_src / name).is_file():
            shutil.copy2(ncnn_src / name, ocr_dst / name)
            copied.append(name)
    print(f"[stage] ncnn OCR 模型：{len(copied)} 个文件 -> {ocr_dst}")
    return copied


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

    interface = json.loads(
        (ROOT / "assets" / "interface.json").read_text(encoding="utf-8")
    )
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
    # 资源目录里如果已经带着一套 OCR 模型（那个目录被 git 忽略，可以换），就以它为准，
    # 由 manifest 校验它和 ncnn 是同一套
    ocr_dst = out / "resource" / "base" / "model" / "ocr"
    ocr_src = ROOT / "assets" / "MaaCommonAssets" / "OCR" / "ppocr_v4" / "zh_cn"
    if not ocr_dst.exists():
        if not ocr_src.is_dir():
            raise SystemExit(
                f"[stage] 找不到 OCR 模型：{ocr_src}（assets/MaaCommonAssets 子模块没拉？）"
            )
        shutil.copytree(ocr_src, ocr_dst, dirs_exist_ok=True)
        print(
            f"[stage] OCR 模型：{ocr_src.relative_to(ROOT)} -> resource/base/model/ocr"
        )

    stage_ocr_ncnn(ocr_dst, ocr_ncnn_dir())

    print(f"[stage] 已生成：{out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
