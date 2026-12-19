# Android 端 OCR 改用 NCNN（fp16）设计

> 状态：已实施，待提交与真机验证。日期：2026-12-19。实施细节见 `docs/superpowers/plans/2026-12-19-android-ncnn-ocr.md`。

## 背景与目标

手机上跑 MaaGumballs 时，约 46% 的运行时间花在 OCR 推理上，原因是 onnxruntime 只走 CPU。MaaFramework 从 v5.15.0 起提供 Android 专用的 NCNN 推理后端（PR #1559），本项目钉在 `maafw==5.14.3`，用不上。

目标：

1. Android 端 OCR 推理改用 NCNN，并开启 fp16。
2. 设置页提供开关，默认开；关掉后回到 onnxruntime。同一个 APK 可来回切换。
3. 桌面端行为不变。

不在范围：

- 神经网络分类/检测模型的 ncnn 版本（当前 pipeline 没有使用 NN 模型）。
- 调整 pipeline 的 `next` 候选、固定延时等（另一项工作）。

## 已确认的约束

以下均来自 MaaFramework 源码与文档，变更前需复核：

- NCNN 仅 Android、仅 CPU，不会被 `Auto` 选中。必须在第一次 `MaaResourcePost*` 之前设置 `MaaResOption_InferenceExecutionProvider = MaaInferenceExecutionProvider_NCNN (6)`。
- 资源开始加载后，切到或切出 NCNN 都会失败，除非先 `MaaResourceClear` 或重建资源。
- 没有回退：选了 NCNN 就必须有 ncnn 模型，缺失时识别直接失败。
- OCR 目录的登记仍按 `det.onnx` / `rec.onnx` / `keys.txt` 判断，所以 `keys.txt` 必须保留。
- fp16 按模型通过 sidecar 开启，只接受三个键：`use_fp16_packed`、`use_fp16_storage`、`use_fp16_arithmetic`。默认全关（fp32）。fp16 是运行时选项，不改变模型文件体积。
- v6.0.0 起 `libMaaFramework.so` 依赖 `libMaaControlUnit.so` 和 `libncnn.so`。
- MaaFwApp 外壳（fork 与上游）没有 `MaaResourceSetOption` 绑定，资源在 `MaaRunner.prepare` 里创建后直接加载，所以只升级框架不会生效。

## 方案

分两个仓库、按顺序交付。外壳的 PR 先合并，本仓库再跟上，因为本仓库需要把子模块指到包含 v6 适配的外壳提交。

### 1. 外壳：Darknessbeer/MaaFwApp 的 `android-shell` 分支

经 KhazixW2 的 fork 建分支提 PR。

**合并上游 main。** 带回三个 v6 适配提交：`MaaStatus.CANCELLED (6000)`、铺库脚本（排除 iOS 库、校验新增的两个库、最低版本 6.0.0）、内核 tag `3.13.15-maafw6.0.0`。

**绑定。** `maa/MaaFrameworkLibrary.kt` 增加 `MaaResourceSetOption(res, key, value, valSize)`，以及 `MaaResOption_InferenceExecutionProvider` 和 `MaaInferenceExecutionProvider_NCNN` 常量。

**加载。** `remote/MaaRunner.kt` 的 `prepare`：创建资源后、任何 `MaaResourcePostBundle` 之前，开关打开时设置推理后端为 NCNN。设置失败（返回 0）视为准备失败并给出原因，不带着错误的后端继续加载。不设置 `InferenceDevice`，保持默认。

**资源缓存。** 资源复用条件现在是“路径列表相同”，改为“路径列表相同且开关取值相同”。切换开关后重建资源，避免触发“加载后禁止切换”的错误。

**传输。** `runner/RunPlanPayload.kt` 增加布尔字段，默认 `true`。`MaaFrameworkRunnerPort` 构造 payload 时填入设置值。字段带默认值，旧的调用方不受影响。

**设置。**

- `settings/AppSettings.kt` 增加 `ncnnInference: String = "true"`，沿用“布尔以文本落盘”的现有约定。
- `AppSettingsManager`、`SettingsContracts`、`SettingsViewModel` 按现有布尔设置的写法补齐读写。
- 设置页增加开关，文案标明“实验性”，说明关闭后回到原来的识别方式。补中英文案和设置搜索项。
- 不加入配置导出/导入清单。

**测试。** 外壳仓库没有 CI，只能本地跑。本机有 JDK 17，没有 Android SDK，需要装到临时目录。新增单测覆盖：开关到 payload 字段的映射、资源复用条件随开关变化。现有单测全部通过。

### 2. 本仓库

**框架版本。**

- `requirements.txt`：`maafw==6.0.0`。
- `.github/workflows/install.yml`：`MAA_FRAMEWORK_VERSION: "v6.0.0"`。
- Android 构建已从 `requirements.txt` 读版本，无需改动；内核 tag 由版本号推出，已有对应发布包。
- `.github/workflows/android-build.yml` 的 APK 自检库列表加上 `libMaaControlUnit.so` 和 `libncnn.so`。

**ncnn 模型。**

- 新增 `tools/android/convert_ocr_ncnn.py`：用固定版本的 pnnx 把 `assets/MaaCommonAssets/OCR/ppocr_v4/zh_cn/` 的 `det.onnx`、`rec.onnx` 转成 `det.ncnn.param/.bin`、`rec.ncnn.param/.bin`。脚本只依赖标准库加 pnnx 可执行文件，版本号写在脚本里。
- 产物提交到 `assets/ocr_ncnn/ppocr_v4/zh_cn/`。现有的 `assets/resource/base/model/ocr/` 被 `.gitignore` 忽略，不能放那里。
- 同目录提交 `det.ncnn.json` 和 `rec.ncnn.json`，内容均为：

  ```json
  { "options": { "use_fp16_packed": true, "use_fp16_storage": true, "use_fp16_arithmetic": true } }
  ```

- `tools/android/stage.py` 在拷贝 onnx 模型之后，把上述文件拷到 `stage/resource/base/model/ocr/`。ncnn 文件缺失时脚本直接失败，避免出一个 OCR 全挂的包。onnx 保留，关掉开关时要用。

**Python agent。** 预计不改代码。agent 只使用 `Context`、`CustomAction`、`AgentServer`、`RecognitionDetail`，没有依赖任务状态码的逻辑。升级后在开发模式跑一轮确认。

**子模块。** 外壳 PR 合并后，把 `Android/MaaFwApp` 指到新提交。

**文档。** `docs/zh_cn/manual/安卓端.md` 增加开关的说明：作用、怎么关、什么时候该关。

## 验证

| 项目 | 方法 | 通过标准 |
| --- | --- | --- |
| 模型文件 | 检查 `.param` 可解析、输入输出 blob 非空、`.bin` 非空 | 四个文件齐全且可读 |
| 桌面端 | 升级后开发模式跑一轮 | agent 启动、识别正常 |
| 外壳单测 | `gradlew :app:testDebugUnitTest` | 全部通过 |
| CI | Android 出包 | 自检通过，stage 不报缺文件 |
| 真机开 | 打开开关跑一次固定任务 | 日志出现 `Using NCNN CPU for OCR`；`ncnn ocr loaded` 一行的 `use_fp16_storage` 为 1；OCR 结果正常 |
| 真机关 | 关掉开关跑同一任务 | 日志走 onnxruntime；OCR 结果正常 |
| 对比 | 两次日志的 OCR `cost=` | 记录数字，决定是否保留默认开 |

真机验证需要用户操作。

## 风险

- 收益没有实测数据。框架 PR 作者的性能评估尚未完成，能快多少要等真机对比。
- fp16 会损失精度，而 OCR 的置信度阈值是按 onnxruntime 调的。可能表现为漏识别或误识别。缓解手段是开关。
- fp16 的加速主要来自支持 fp16 运算的 CPU（ARMv8.2 及以上）。老机型上的表现没有数据。
- 转换后的模型在电脑上无法端到端验证，NCNN 只编进了 Android 版框架。真机第一次跑之前，转换是否正确只能靠文件完整性检查。
- 6.0.0 改了 `task end` 日志的 `ret` 字段。仓库内没有解析它的脚本，影响范围是仓库外的分析工具。
