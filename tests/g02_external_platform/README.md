# G02 平台与窗口独立验收输入

本目录是任务 `G02-PLATFORM-CASES` 的独占测试资产，身份
`A16-G02-PLATFORM-CASES-independent-20261018-v1`，合同 `g02-platform-suite/1`。
它只覆盖**单 Trace 内的平台/窗口/启动边界**：

- 同一 Trace 的 AOSP、卓易通（guest）和 OH 应用帧人口；
- Fence 应用侧旧长帧/多短帧兜底、半开区间、CompThread 线程代次与 postAndWait 责任替换；
- Excel 窗口、直接 Trace、自动启动三个入口的正式冻结请求；
- 缺主线程/缺调度/缺桌面桥接时不制造“正常”或因果；
- 正式请求装配 → native 执行 → 保存 → 只读报告投影的独立断言。

不覆盖：跨 Trace 版本聚合、帧匹配算法改动、新的操作响应慢业务、R13 的
`pre_main`/`presentation`/`AMS` 附件。那些继续由 VERSION 组、R13 独审和原 owner 负责。

## 输入与独立性

`inputs/` 由 `generate_inputs.py` 确定性生成（两次运行字节一致），
`projection_population.json` 是显式保存结果 fixture，均以 `freeze.json` 的 SHA256 绑定。
`freeze.json` 同时记录四个只读既有基线（公共 conftest、G02 冻结摘要、两个开发 fixture），
运行前后校验，防止本任务改写冻结输出。

| 输入 | 来源类别 | 用途 |
| --- | --- | --- |
| `platform_mixed.ftrace` | 原始 Trace（合成 ftrace） | 同一 Trace 内 AOSP/guest/OH 帧；故意无调度行，验证丢帧计数不依赖结论 |
| `platform_mixed_facts.db` | 直接事实（Trace Streamer 风格 SQLite） | 显式标注为已解码事实路径，不冒充解析器测试 |
| `fence_fallback_long.ftrace` / `fence_fallback_short.ftrace` | 原始 Trace | 无合成标记 → 固定回看兜底；长帧/多短帧分类 |
| `fence_boundary.ftrace` | 原始 Trace | 窗口 `[start,end)`：恰好 `end==start` 为 prior，`start==end` 被排除 |
| `fence_thread_generation.ftrace` / `..._jump.ftrace` | 原始 Trace | 同一 CompThread 的 PresentFence 序号代次连续/跳变 |
| `post_and_wait.ftrace` / `..._missing.ftrace` | 原始 Trace | 完整 postAndWait 责任替换 vs 仅累计线程时间 |
| `startup_oh_multi.ftrace` | 原始 Trace | 同一 TID 两次 OH `OnStart` → 两次启动，不按线程去重 |
| `startup_oh_nested.ftrace` | 原始 Trace | 同步祖先证明 OnForeground 属于同一 OnStart → 只一次启动 |
| `startup_guest_no_bridge.ftrace` / `startup_focus_only.ftrace` | 原始 Trace | 缺桌面点击桥接 → 环境 unknown / 不生成启动 |
| `fence_windows.xlsx` / `startup_windows.xlsx` | Excel 窗口 | 生产 `read_windows`/`read_window_kind` 解码与正式提交 |
| `projection_population.json` | 已保存结果 fixture | 只读报告页人口一致；明确 `native_origin: none`，不是解析器/native 证据 |

`expected_basis` 在 `suite.json` 中逐条指向实际源码行或函数；`negative_control` 写明该用例
要拒绝的错误结论。合成 Trace 不能证明真实设备版本、生产批准或业务收益。

## 可执行检查（不需要 current native candidate）

```powershell
.\runtime\venv\Scripts\python.exe -X utf8 tests/g02_external_platform/test_platform_harness.py
.\runtime\venv\Scripts\python.exe -X utf8 tests/g02_external_platform/run_platform_cases.py `
  --output outputs/external-cooperation/G02-PLATFORM-CASES/run-<new>
```

`test_platform_harness.py` 现在执行 15 项：冻结摘要、suite 合同、生成器确定性、输入与开发
fixture 摘要分离、无开发 helper 导入、来源类别分离、既有基线未改、Excel 解码、18 个
native 请求装配（不执行 native）、保存 fixture 自洽、窗口负例、C++ 平台/半开/启动接口
锚点、错误标注拒绝。`run_platform_cases.py` 在无候选时执行 5 个入口/校验用例，19 个
native/保存投影用例写 `prepared_not_run`。

运行目录必须是 `outputs/external-cooperation/G02-PLATFORM-CASES/` 下的新目录；已存在即拒绝。
收据逐条记录 `passed/failed/prepared_not_run`，`native_called=false` 和 `not_claimed` 字段
明确未执行项不是通过。

## 候选稳定后的原生命令

领航确定稳定源码并构建 G01 候选后，用同一次构建的 `.build.json`：

```powershell
.\runtime\venv\Scripts\python.exe -X utf8 tests/g02_external_platform/run_platform_cases.py `
  --output outputs/external-cooperation/G02-PLATFORM-CASES/candidate-<new> `
  --native-library <G01候选库> --build-receipt <同次构建的.build.json>
```

运行器拒绝默认 `build/perfsage_vnext.dll`、字节与收据不符的库、以及未绑定
`analysis_unit.cpp`、`unit_scopes.cpp`、`unit_investigation.cpp`、`fence_chain.cpp`、
`analysis_dependencies.cpp`、`unit_population.cpp` 或其源码摘要过期的候选。原生用例缓存
`native-facts` 由 native 自己生成，测试不注入事实。

预期：19 个 native/投影用例从 `prepared_not_run` 变为实际结果；全绿要求 24/24。
典型反例：guest 选择出现 `openharmony` 平台；`end==start` 的帧被计入窗口；两次 OnStart
只产生一次启动；缺调度时出现 supported 主结论；postAndWait 不完整却报 `responsibility_path`。

## 明确未证明

- 合成 Trace 只证明工程边界，不证明商业设备/版本、生产批准或真实收益；
- 保存投影用例需要 current candidate 的结论身份 ABI；默认 DLL 不是当前源码，禁止替代；
- 本目录不是第二台账，不修改 `ledger.json`、公共 conftest、冻结报告或产品源码；
- 实际交付状态以 [A16-PLATFORM-cases-handoff](../../docs/agent-tasks/sprint-20261018/A16-PLATFORM-cases-handoff.md)
  和 `outputs/external-cooperation/G02-PLATFORM-CASES/delivery.json` 为准。
