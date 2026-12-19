# ppocr_v4 zh_cn 的 ncnn 模型

MaaFramework 的 NCNN 推理后端（仅 Android）读这一套文件，由 `tools/android/convert_ocr_ncnn.py` 生成，打包时拷到资源的 `model/ocr/` 目录，和 `MaaCommonAssets/OCR/ppocr_v4/zh_cn` 的 onnx 模型放在一起。

| 文件 | 内容 |
|---|---|
| `det.ncnn.param` / `det.ncnn.bin` | 文字检测，由 `det.onnx` 转换 |
| `rec.ncnn.param` / `rec.ncnn.bin` | 文字识别，由 `rec.onnx` 转换 |
| `det.ncnn.json` / `rec.ncnn.json` | fp16 sidecar，让框架用 fp16 加载和计算 |
| `manifest.json` | 来源记录：pnnx 版本，以及 `det.onnx`、`rec.onnx` 的 sha256 |

`keys.txt` 不在这里，沿用 onnx 目录那一份。

## 怎么生成的

- 工具：pnnx `20261020`（<https://github.com/pnnx/pnnx/releases>）
- 参数：`fp16=0`，权重保持 fp32
- 命令：`python tools/android/convert_ocr_ncnn.py --pnnx <pnnx 可执行文件>`
- 换了 OCR 模型时加 `--source <放 det.onnx、rec.onnx 的目录>`

两个模型都转成功后才会落盘，转到一半失败时这里还是原来完整的一套。

## 改动前要知道

- **精度由 sidecar 决定。** MaaFramework 默认按 fp32 跑 ncnn，只有在 sidecar 里打开的模型才用 fp16。某个模型在真机上识别不对时，删掉它的 sidecar 就回到 fp32，不用重新转换；打包不要求 sidecar 存在。之后重跑转换脚本会把它写回来。
- **sidecar 只认三个键**：`use_fp16_packed`、`use_fp16_storage`、`use_fp16_arithmetic`，都必须是布尔值，其他键会被忽略。
- **没有回退。** 开着 NCNN 开关时框架只读 ncnn 文件，缺了或坏了识别直接失败，不会改用 onnx。
- **必须和打包用的 onnx 是同一套。** 打包时按 `manifest.json` 核对 OCR 目录里的 onnx。子模块更新了模型，或者外服适配的 fork 换了别的语言，都要用 `--source` 重新转换，否则打包失败。
- **换 pnnx 版本要整组重新生成。** 产物随工具版本变化，不要手工改这里的文件。
