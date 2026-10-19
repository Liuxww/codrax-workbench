# A16 G02-PLATFORM-CASES 交接

任务：`G02-PLATFORM-CASES`（平台与窗口独立验收输入）。只执行本任务，不开展 VERSION 组、
R13 附件实现、E05/Q01 或其他主线的后续工作。实际进度权威仍是
`docs/agent-tasks/sprint-20261018/ledger.json`，本文不复制台账。

## 1. 边界与已读依据

已读取根 `AGENTS.md`、`docs/agent-tasks/implementation-v2/README.md`、
`priority-and-depth.md`、`external-dispatch/README.md`、本任务书、`work-items.md` 的 G02
和实际生产链；并核对 A16-handoff 的 G02 记录、A10-U01 合同文件、G02-R13-REVIEW 的
`delivery.json`。R13 的 `pre_main`/`presentation`/`AMS` 三种
新附件继续交 R13 独审，本例不实现、不重复审查。

本任务只写：

- `tests/g02_external_platform/`（独占测试资产）；
- `outputs/external-cooperation/G02-PLATFORM-CASES/`（运行收据与密封交付）；
- 本文。

未修改产品源码、公共 `tests/conftest.py`、`tests/g02_acceptance/`、冻结报告、默认 DLL、
`ledger.json`、架构合同或 RS2 文件。工作树中其他在途 C++/Python 修改未触碰。

## 2. 实施设计

### 2.1 生产链与输入输出映射

正式装配入口按实际产品路径执行，不另写分析入口：

```text
Excel/窗口: window_inputs.read_window_kind/read_windows/validate_window_rows
          -> window_tasks.submit_window_task -> 仅替换 engine_revision 的 native identity
          -> 冻结 request(schema=window-task/1, kind/rows/sources/configuration/engine_revision)

直接 Trace: window_tasks.submit_trace_task -> _submit_trace_inputs -> 冻结 inputs/baseline/sources
自动启动:   window_tasks.submit_startup_task -> 同上，kind=startup

Trace 执行: native_execution._request -> native_unit.execute
          -> native/analysis_unit.cpp -> native/unit_scopes.cpp collect_frames/auto_startup_scopes
          -> native/unit_investigation.cpp / analysis_dependencies.cpp / fence_chain.cpp
          -> trace_result -> result_store.write_result -> frame_explanation_assets.prepare
          -> external_report.project_report（只读保存结果）

Fence 窗口: validate_window_rows -> _request(kind=fence-gap) -> native_unit.execute
          -> native/unit_scopes.cpp 应用帧选择 -> native/fence_chain.cpp 测量
          -> mode_result -> atomic_json(result.json) -> window_report.build_fence_window_payload
          -> ReportRenderer（禁止再次 native 或 Trace IO）

启动:       _request(kind=startup, config._native_startup_execution={}) -> native_unit.execute
          -> unit_scopes auto_startup_scopes/auto_guest_startup_scopes
          -> mode_result(startup) -> atomic_json(result.json) -> startup_report.render_startup_report
```

输入身份：`plan`/`sheet` 的行号、Trace 路径、应用名、毫秒半开窗口；source 的
`source_id/path/format/sha256/side/status/platform`；fence 的 `PresentFence_<display> <serial>`
与 `Waiting for PresentFence_...` 序列；启动的 `JsUIAbility::OnStart`/`OnForeground`、
`HandleLaunchAbility##pkg`、`MarshRSTransactionData`。输出投影使用产品既有
`report_layout`/`overview`/`frame` 契约，不新增 ABI 或共享字段。

异常/分支：窗口 `end<=start`、非 ms、非 trace-local、缺应用名、重复行号均拒绝；同一
`request_id` 不同 payload 拒绝；目录无 Trace、同一路径同时作为 target/baseline 拒绝；
缺调度时只保留指标/原始帧，不产生 supported 主结论；缺桌面桥接时只保留 unmatched/
unknown，不生成匹配或因果。

持久化：测试只写自己的新输出目录；提交入口在临时 workspace 写
`catalog.sqlite` + 冻结 payload；native 收据/`result.json` 只写该 workspace。没有第二台账。

### 2.2 输入语料

`generate_inputs.py` 生成 13 份 Trace/事实文件与 2 份 xlsx；`projection_population.json`
是手工构造的已保存结果 fixture。生成器两次运行字节一致（xlsx 使用固定 ZIP 时间戳）。
`saved_result_fixture` 明确 `native_origin: none`，不允许当作解析器或 native 证据。

覆盖：同 Trace AOSP/guest/OH；无调度；直接事实 AOSP/OH；Fence 回看长/短帧；半开边界；
CompThread 序号连续/跳变；postAndWait 完整/缺失；OH 同 TID 两次 OnStart；嵌套 OnForeground；
guest 缺点击桥接；focus-only 无主生命周期。

### 2.3 契约/版本

- `g02-platform-suite/1`：24 个实例，字段 `id/track/adapter/source_kind/input/expected/
  expected_basis/negative_control/product_path`；native 用例单 Trace；saved fixture 只能走
  `saved_result_projection`。
- `g02-platform-freeze/1`：16 个输入 SHA256 + 4 个只读既有基线 SHA256。
- `g02-platform-receipt/1`：逐条 `passed/failed/prepared_not_run`，并记录
  `native_called`、`engine_seam`、`not_claimed` 字段。
- `g02-platform-harness/1`：测试资产自检，不等同产品验收。
- 未新增产品 ABI、共享 schema 或缓存版本。

## 3. 实际改动（全部在独占范围）

- `tests/g02_external_platform/generate_inputs.py`：确定性语料/Excel/事实 SQLite 生成器。
- `tests/g02_external_platform/make_freeze.py`：一次性冻结工具；运行器没有 regenerate 开关。
- `tests/g02_external_platform/freeze.json`：16 输入 + 4 既有基线摘要。
- `tests/g02_external_platform/suite.json`：24 个独立实例。
- `tests/g02_external_platform/run_platform_cases.py`：正式装配/提交与 native 验收运行器。
- `tests/g02_external_platform/test_platform_harness.py`：15 项无候选自检。
- `tests/g02_external_platform/README.md`：执行说明和未证明边界。
- `tests/g02_external_platform/inputs/`：生成 Trace、事实 DB、xlsx、保存结果 fixture。
- `outputs/external-cooperation/G02-PLATFORM-CASES/`：`harness-5.json`、`run-006/`、
  `run-006.log`、`seal_delivery.py`、`delivery.json`、`writer-status.json`。

未写 `outputs/external-cooperation/G02-PLATFORM-CASES/staged/`：本任务没有产品修改候选。

## 4. 用例矩阵

| 类别 | 数量 | 适配器 | 状态 |
| --- | --- | --- | --- |
| 同 Trace 平台（AOSP/guest/OH/all、直接事实） | 6 | native_trace | prepared_not_run |
| 平台缺失调度降级 | 1 | native_trace | prepared_not_run |
| Fence 旧应用侧长/短帧、半开、线程代次、postAndWait | 5 | native_fence_window | prepared_not_run |
| 启动 OH 多次执行、嵌套、缺桥接、focus-only | 4 | native_startup | prepared_not_run |
| Excel/直接 Trace/自动启动正式请求 | 4 | submission_stub | 已执行，5/5 中 4 条 |
| 窗口输入负例 | 1 | python_window_validation | 已执行 |
| 保存结果只读报告人口 | 1 | saved_result_projection | prepared_not_run（结论身份 ABI） |

`run-006`：`passed=5, prepared_not_run=19, failed=0`。5 条为 4 个正式提交入口和窗口负例；
19 条 native/投影未执行，不记为通过。

期望来源逐条在 `suite.json.expected_basis`，例如：

- 平台选择：`native/unit_scopes.cpp:120-134`（guest→aosp、harmony 只收 OH 回调）、
  `:192-261 collect_frames`、`:1380-1417` 指标；
- 半开/兜底：`unit_scopes.cpp:1053-1054`、`:1255-1258`、`:1271-1284`；
  `fence_chain.cpp:723-761`；
- 线程代次：`fence_chain.cpp:300-321`、`:354-411`；
- postAndWait：`analysis_dependencies.cpp:919-974`、`unit_investigation.cpp:788-892`；
- 启动去重：`unit_scopes.cpp:2880-3004`、guest 桥接 `:2263-2437`；
- 报告人口：`legacy_report_adapter.py:1336-1398`、`window_report.py:34-218`。

## 5. 已执行检查与结果

```powershell
.\runtime\venv\Scripts\python.exe -X utf8 tests/g02_external_platform/test_platform_harness.py
# passed=15 failed=0（harness-5.json）

.\runtime\venv\Scripts\python.exe -X utf8 tests/g02_external_platform/run_platform_cases.py `
  --output outputs/external-cooperation/G02-PLATFORM-CASES/run-006
# counts: passed=5 prepared_not_run=19 failed=0; native_called=false
```

自检逐项：freeze、suite、生成器确定性、输入独立性（与 17 份开发 Trace 摘要无重合）、
无开发 helper 导入、来源类别分离、既有基线未改、Excel 解码、18 个 native 正式请求装配
（不执行 native）、保存 fixture 自洽、窗口 5 个负例、C++ 平台/半开/启动接口锚点、
错误标注拒绝。

环境说明：本会话最初在 workspace-write 下无法创建新目录，经会话切到完全权限后继续；
未执行 ACL 修复脚本，未改动文件权限/所有者。此环境限制不影响测试结论。

## 6. 未执行项与候选命令

19 条 `prepared_not_run` 的原因统一记录在 `run-006/receipt.json`：需要源码绑定的 current
candidate；默认 `build/perfsage_vnext.dll`、Python 回退和旧 DLL 均被拒绝。保存投影还依赖
当前结论身份 ABI（`perfsage_conclusion_merge_abi==4`），旧 DLL 不能满足。

候选稳定后由领航执行：

```powershell
.\runtime\venv\Scripts\python.exe -X utf8 tests/g02_external_platform/run_platform_cases.py `
  --output outputs/external-cooperation/G02-PLATFORM-CASES/candidate-<new> `
  --native-library <G01候选库> --build-receipt <同次构建的.build.json>
```

运行器校验库字节、同次 `.build.json`、候选源码摘要，要求绑定
`analysis_unit.cpp/unit_scopes.cpp/unit_investigation.cpp/fence_chain.cpp/
analysis_dependencies.cpp/unit_population.cpp`。候选执行后 24/24 通过才算本组行为通过；
`native_called=true` 只表示原生调用发生，不表示业务收益或生产批准。

## 7. 失败反例（已固定为期望）

1. guest 选择出现 `openharmony` 指标；2. OH 选择出现 aosp 指标；3. `end==start` 帧计入
窗口；4. `start==end` 帧进入候选；5. 两次同 TID `OnStart` 只产生一次启动；6. 嵌套
OnForeground 产生第二次启动；7. 无调度行却给出 supported 主结论或“正常”；8. 缺桌面点击
却 `matched` 或声称因果；9. 不完全 postAndWait 报 `responsibility_path`；10. 保存报告
重新打开 Trace 或过滤未知帧；11. 同一 `request_id` 接受不同 payload；12. 声明“通过”
但实际 `prepared_not_run`。

## 8. 成本

生成语料总计约 20 KB（15 份输入 + fixture），无网络、无服务、无大 Trace。自检毫秒级；
`run-006` 主要为 5 次请求装配和 SQLite 写入，约 1 秒。未测 4000 份吞吐，也不声称加速。

## 9. 未修改与所有权

未修改 `src/`、`native/`、`pyproject.toml`、默认配置、`tests/conftest.py`、
`tests/g02_acceptance/`、冻结输出、`ledger.json`、架构/UML 或 RS2。V02–V05、R13、
VERSION 组和原 owner 的文件继续由各自持有；本组不派后续任务，不自动通知其他会话。

## 10. 剩余项

1. 领航在稳定源码上构建 G01 候选并执行上述命令；本组 19 条 native/投影用例尚未运行。
2. 保存投影依赖当前结论身份 ABI；若候选仍不满足，按 `prepared_not_run` 返回原 owner，
   不以旧 DLL 或手写最终 JSON 代替。
3. 真实设备/版本、生产批准、真实收益未评估；合成样例不能替代。
4. 若原生实际结果与独立期望不同，保留本版本期望，由总控派原 owner 修复；不因失败重生期望。

## 11. 密封

`outputs/external-cooperation/G02-PLATFORM-CASES/delivery.json` 记录逐文件 SHA256、命令、
通过/失败/未运行计数、实际调用点、契约、边界和剩余项；`writer-status.json` 记录最终
delivery/handoff 摘要。生成 `writer-status.json` 后本会话停止写。
