# Android 端 OCR 改用 NCNN（fp16）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Android 端 OCR 推理改用 NCNN 并开启 fp16，设置页有开关（默认开），桌面端不变。

**Architecture:** 两个仓库按顺序交付。外壳（MaaFwApp 的 `android-shell`）负责在加载资源前选择推理后端，并提供开关；本仓库负责升级框架到 v6.0.0、提供 ncnn 模型与 fp16 sidecar、在打包时把它们放进资源目录。

**Tech Stack:** Kotlin + JNA + DataStore（外壳）；MaaFramework v6.0.0；pnnx（onnx → ncnn）；Python 3 标准库（打包脚本）。

**设计文档:** `docs/superpowers/specs/2026-12-19-android-ncnn-ocr-design.md`

## Global Constraints

- 框架版本固定为 v6.0.0：`requirements.txt` 写 `maafw==6.0.0`，`install.yml` 写 `MAA_FRAMEWORK_VERSION: "v6.0.0"`。
- NCNN 后端枚举值为 `MaaInferenceExecutionProvider_NCNN = 6`，选项键为 `MaaResOption_InferenceExecutionProvider = 2`，值类型是 4 字节 int。
- 推理后端必须在第一次 `MaaResourcePost*` 之前设置；加载开始后不能切到或切出 NCNN。
- fp16 sidecar 只接受三个键：`use_fp16_packed`、`use_fp16_storage`、`use_fp16_arithmetic`。
- OCR 目录里必须同时有 `keys.txt`、onnx 模型和 ncnn 模型。
- 外壳 Kotlin 源码（注释以外）不出现中文字面量，界面文案走 `strings.xml`，中英文都要加。
- Python 代码遵循 PEP 8，函数签名带类型注解。
- 提交、推送、开 PR 之前必须先征得用户确认。

---

## A 部分：外壳（临时克隆 `%TEMP%\maafwapp_src`，分支 `feat/ncnn-inference`）

### Task 0: 合并上游 main（已完成）

- [x] 从 `android-shell`（`a07b0ad`）建分支 `feat/ncnn-inference`
- [x] 合并 `upstream/main`（`66ba63e`），无冲突，合并提交 `2c619af`

### Task 1: 绑定与后端选择

**Files:**
- Modify: `app/src/main/java/com/aliothmoon/maafw/maa/MaaFrameworkLibrary.kt`
- Create: `app/src/main/java/com/aliothmoon/maafw/remote/InferenceBackend.kt`
- Modify: `app/src/main/java/com/aliothmoon/maafw/remote/MaaRunner.kt`
- Test: `app/src/test/java/com/aliothmoon/maafw/remote/InferenceBackendTest.kt`

**Interfaces:**
- Produces: `MaaFrameworkLibrary.MaaResourceSetOption(res, key, value, valSize): Byte`；`MaaResOption.INFERENCE_EXECUTION_PROVIDER`；`MaaInferenceExecutionProvider.NCNN`；`PrepareFailureCode.INFERENCE_BACKEND`；`RunPlanPayload.ncnnInference: Boolean = true`；顶层函数 `selectInferenceBackend` 与 `canReuseResource`。

`InferenceBackendTest.kt`：(a) 开关关时不写入选项；(b) 开关开时写入的值是 `MaaInferenceExecutionProvider.NCNN`，写入被接受时结果为 null；(c) 写入被拒绝时结果是 `PrepareFailureCode.INFERENCE_BACKEND`；(d) `canReuseResource` 在路径相同但开关不同、开关相同但路径不同、未加载过三种情况下返回 false，路径与开关都相同时返回 true。

> 实施时的调整：JVM 单测里没有 JNA 的本机库，`Memory` 分配不了，所以 `selectInferenceBackend` 改成接收“写入选项值”的函数，决策逻辑与 JNA 调用分开；JNA 调用放在 `MaaRunner.setResourceIntOption`。

- [x] **Step 1: 加失败测试**
- [x] **Step 2: 运行确认失败**（未实现时 25 处未解析引用，测试全部编译失败）
- [x] **Step 3: 实现**
- [x] **Step 4: 运行确认通过**

### Task 2: 开关随运行计划传到特权进程

**Files:**
- Modify: `app/src/main/java/com/aliothmoon/maafw/runner/RunPlanPayload.kt`
- Modify: `app/src/main/java/com/aliothmoon/maafw/runner/MaaFrameworkRunnerPort.kt`
- Modify: `app/src/main/java/com/aliothmoon/maafw/di/RunnerModule.kt`
- Test: `app/src/test/java/com/aliothmoon/maafw/runner/MaaFrameworkRunnerPortTest.kt`

- [x] Step 1: 测试拆成三个：开关默认开时运行计划里是 true；关掉后是 false；没有该字段的旧格式 JSON 解析出来是 true
- [x] Step 2-4: 红 → 实现 → 绿

### Task 3: 设置项与界面

**Files:**
- Modify: `settings/AppSettings.kt`、`AppSettingsGateway.kt`、`AppSettingsManager.kt`
- Modify: `settings/SettingsContracts.kt`、`settings/SettingsViewModel.kt`
- Modify: `ui/settings/SettingsScreen.kt`、`settings/search/SettingSearch.kt`
- Modify: `runner/PrepareFailureMessages.kt`、`res/values/strings.xml`、`res/values-en/strings.xml`
- Modify (test fake): `test/.../settings/FakeAppSettingsGateway.kt`
- Test: `test/.../settings/SettingsViewModelTest.kt`

- [x] Step 1: 测试 `ncnn inference toggle reaches the ui state and persists`
- [x] Step 2-4: 红 → 实现 → 绿
- [x] Step 5: `python scripts/check_i18n_strings.py` 没有新增错误（脚本原本就有 26 条，是 fork 自带文案缺英文，改动前后一致）

### Task 4: 外壳全量单测

- [x] `gradlew :app:testDebugUnitTest`：1286 个测试，失败 7 个，与不含本改动的基线完全相同（`GameFps*` 与 `OnboardingDialog` 的既有失败）；新增的 8 个全部通过

---

## B 部分：本仓库（分支 `perf/android-ncnn-ocr`，自 `origin/main`）

### Task 5: ncnn 模型与 sidecar

**Files:**
- Create: `tools/android/convert_ocr_ncnn.py`
- Create: `assets/ocr_ncnn/ppocr_v4/zh_cn/{det,rec}.ncnn.{param,bin}`
- Create: `assets/ocr_ncnn/ppocr_v4/zh_cn/{det,rec}.ncnn.json`

- [x] Step 1: 写转换脚本（固定 pnnx 版本 `20261020`，校验 `.param` 魔数与输入输出层）
- [x] Step 2: 下载 pnnx 并执行转换
- [x] Step 3: 检查产物（魔数 `7767517`、Input 层与输出层存在、`.bin` 非空、权重体积与 onnx 相当）

### Task 6: 打包脚本带上 ncnn 模型

**Files:**
- Modify: `tools/android/stage.py`
- Test: `tests/test_android_stage.py`

- [x] Step 1: 测试 stage 后 `model/ocr/` 下六个 ncnn 文件齐全；源目录缺失时脚本失败
- [x] Step 2-4: 红 → 实现 → 绿

### Task 7: 框架版本与 CI

- [x] `requirements.txt`、`install.yml`、`android-build.yml`（自检库列表加 `libMaaControlUnit.so`、`libncnn.so`）

### Task 8: 文档

- [x] `docs/zh_cn/manual/安卓端.md` 增加开关说明

### Task 9: 验证

- [x] 桌面端：安装 `maafw==6.0.0` 后加载 `assets/resource/base` 并对一张截图跑 OCR
- [x] 本仓库单测通过

### Task 10: 提交与 PR

- [x] 两个仓库本地提交（2026-12-19）：本仓库分支 `perf/android-ncnn-ocr` 三个提交；外壳分支 `feat/ncnn-inference` 两个提交
- [x] 推送并开 PR（2026-12-19）：外壳经 KhazixW2 名下的 fork 推送，向 `Darknessbeer/MaaFwApp` 的 `android-shell` 开 PR；本仓库向 `main` 开草稿 PR
- [x] 外壳 PR 合并后（`android-shell` 现为 `139a391`），本仓库把 `Android/MaaFwApp` 指到新提交，Android debug 包构建通过，草稿 PR 已转为正式

外壳 PR 必须先合并：在那之前把本仓库合进主线不会启用 NCNN，而且旧外壳配 v6 框架时停止任务的状态处理有问题。
