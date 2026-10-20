# A16-VERSION-R2-handoff：版本验收用例局部返修

任务 `G02-VERSION-R2`（派发书 `docs/agent-tasks/implementation-v2/deepseek-dispatch/G02-VERSION-R2.md`）。
本 handoff 由本会话独占写；平台组、公共 conftest、`native/src`、公共候选绑定实现、
别人的 handoff、root 台账一律未改。交付后停写。

- 独占输出：`outputs/external-cooperation/G02-VERSION-R2/`
- 密封：`outputs/external-cooperation/G02-VERSION-R2/delivery.json`、
  `.../writer-status.json`
- 逐项答复：`outputs/external-cooperation/G02-VERSION-R2/review-response.md`
- 候选绑定清单：`outputs/external-cooperation/G02-VERSION-R2/candidate-binding.md`

## 1. 固定输入（已物理复核）

| 输入 | 期望 SHA256 | 实际 |
| --- | --- | --- |
| `outputs/external-cooperation/G02-VERSION-CASES/delivery.json` | `36d6005149db7cd73acf94091f85c6ea3a0e4ea50e7bf6f9c5f6517ed164c158` | 一致 |
| `outputs/sprint-20261018-a16/external-cases-review/delivery.json` | `d03ee993243eafe0541d032d6fc1031acf8a7d5acbf1d0c839b5b7a679e0b4f1` | 一致 |
| `outputs/sprint-20261018-a13/external-case-repair/partial-handoff.json` | `baca4b22acbb909caf3093004765a8d587747e0a562de44938c46882245b7455` | 一致 |

证据 `checks/inputs-verified.json`。A13 的 partial-handoff `implementation_status` 为
`no_changes`、`pending_binding.status` 为 `not_approved_not_implemented`，因此本轮不含
A13 未批准的候选绑定建议，也没有与其重复实施。

## 2. 改了哪些文件（全部在 staged 镜像内）

套件身份 `A16-G02-VERSION-CASES-20261018-v2`；freeze schema
`g02-external-version-freeze/2`；v2 freeze
`5f26be4cc2d33a93e1c8fba603a2566c7fb8365b8e1c2a6b37b33b95f7758988`
（45 套件文件 / 25 源守卫 / 7 密封收据 / 8 既有基线）。

| 文件 | 旧 SHA256 | 新 SHA256 |
| --- | --- | --- |
| `generate.py` | `468187d7…2aa2` | `e67ff833…5132` |
| `oracle.py` | `21305cfd…fef7` | `35e10370…b3bc` |
| `guard.py` | `67158ebd…f3ba` | `f406b221…e9d2` |
| `native_chain.py` | `a0669149…57d0` | `3a13d7a1…016e` |
| `run_chain.py` | `f0babe99…d7db` | `5efa9626…038d` |
| `test_version_cases.py` | `24ca1931…8dbd` | `8cc2b76b…c4b6` |
| `cases.json` | `f92770eb…fa51` | `c95edc85…772e` |
| `README.md` | `e6cb23e0…ec3e` | `1fa1e9a8…f45f` |

新增 `fixtures/v07-history-metrics.json`（`b5868d4b…aefa`）；
派生 `freeze.json`（`5f26be4c…8988`）与 `seal.py`（`a7ebdf9c…ea16`，由
`generate.py --seal` 生成，不手改）。完整 SHA 与逐文件 patch 见
`patches/manifest.json`（8 个 patch 全部 `round_trip_verified: true`）。

36 个生成输入中 **35 个字节未变**；唯一变更是
`v03-same-operation/open_e1/hitrace/target.ftrace`
（`406e75d4…b6b7` → `d0bb309d…8d670`）：在帧 51 之后紧接一帧 53，其起点正好等于该操作的
排他右边界，用来让同一份原始输入同时承载物理正边界与负边界。依据与逐项 SHA 见
`checks/input-revision.json` 与 `review-response.md`。

## 3. 实际函数 / 字段 / 单位 / 版本

### 3.1 操作时间域（VERSION-R1）

- 生产单位换算：`native/unit_operations.cpp::normalized_bound_ns`，`time_domain == "trace"`
  时 `ns = us * 1000`，不减 Trace 首事件；非 `trace`/`unix` 域返回 `nullopt`。
- 生产绑定规则：帧被绑定需 `op.start_ns <= frame.start_ns`、
  `op.end_ns > frame.start_ns`、`frame.end_ns <= op.end_ns`（`unit_operations.cpp`
  的 `active` / `frame_crosses_operation_boundary` 分支）。
- 本套件书写：`generate.operation()` 只声明帧 identity；
  `generate.operation_window()` 由帧计划推导 `[first_frame_start, last_frame_end)`
  的整数微秒包络，并断言 `start_us*1000 == start_ns`、`end_us*1000 == end_ns`。
- 独立复算：`oracle.operation_bound_ns` / `oracle.inside_window` /
  `oracle.operation_window_report`（正边界 `bound`、负边界 `at_or_after_end`、
  `start_instant_is_inside=True`、`end_instant_is_inside=False`）/
  `oracle.legacy_window_report`（v1 常量窗 `[90_000, 200_000)` us 的反例）。
- 版本：套件 v2；冻结 `operation_bounds = {time_domain: "trace",
  rule: "ns = us * 1000 in the trace domain; membership is [start, end)",
  ns_per_us: 1000, derived_from: "authored_frame_plan_not_product_output"}`。
- 生产 `native/unit_operations.cpp` 与 `src/perfsage/vnext/local_tools.py`
  **未修改**，只加进 v2 源守卫。

### 3.2 操作装配（VERSION-R3）

- 生产调用链（未改）：
  `run_admission.create_run(acquisition_metadata=…)`
  → `local_tools.collect(prepared=…)` → `run_admission._create_run`
  → `import.json.local_scopes` → `engine.analyze_run`
  → `native_execution.run_trace` → `case_batches.source_batches(local_scopes)`
  → `native/unit_operations.cpp::build_operation_inventory(local_scopes)`。
- 写入字段（归一化后与 `local_tools._scope_rows` 同形）：`side`、`data_directory`、
  `start_us`、`end_us`、`test_case_name`、`test_case_execution_id`、
  `operation_name`、`operation_index`、`time_domain`；`source_id` 省略时由 C++ 按
  `(side, test_case_name, test_case_execution_id)` 绑定。
- 关键性质：`acquisition_metadata` **不进**冻结 `config`，所以这次装配不改变
  `_analysis_fingerprint` 的组成项；`local_scopes` 本身是身份项（顺序敏感），
  与源顺序同一语义。
- 读回字段：`import.json.local_scopes`、`import.json.local_tool_status.scope_catalog`
  （`status` / `records` / `filtered_records` / `time_domains` / `reused_directories`）、
  运行结果 `operation_frame_inventory`（`frame_count` / `assigned_frames` /
  `unassigned_frames` / `unassigned_frame_observations[].operation_alignment.reason`）、
  `operation_frame_observations.alignment[]`（`matched` / `unmatched` /
  `catalog_records` / `bound_records` / `eligible_records` / `clock_status` / `offset_ns`）。

### 3.3 缺测量（VERSION-R2）

- 生产路径：`history_snapshots._saved_summaries` 对 `result_refs[run_id] is None`
  产出 `{run_id, status: "unavailable", reason: "registered_result_missing"}`；
  `freeze_history` / `frozen_history_summary` / `history_reduction_input` 把它冻结进
  `native-history-input/1` 的 `result_summaries`；
  原生 `unit_comparison.cpp::historical_population` 把它放进
  `history-comparison-detail/1` 的 `unavailable`，不填 0、不丢、不进 cohort。
- cohort 字段与判据：`status`（`comparable` iff `missing == []`，否则 `partial`）、
  `missing`、`sample_count`、`measured_samples`、`unknown_samples`、
  `members[].value`（未知为 `null`）、`dimensions.{hardware,refresh_policy,refresh_hz,
  metric,side,scope,sampling,coverage}`。
  `missing` 取值来源：`hardware`/`refresh_policy`/`collection_signature`/`product`/
  `platform`/`scenario`、`metric_definition`、`refresh_hz`、`side`、`metric_unit`、
  `coverage_complete`（`coverage_status != "complete"`）。
- 本次脚本反例：① 空 cohort 上 `all(value is not None)` 为真（空通过）；
  ② `[None]` 与 `[0, None]` 被该谓词拒绝（把未知当错误而不是未知）。
- 真实已测样本：`fixtures/v07-history-metrics.json`
  （`metric_kind: "jank"`、`count: 3`、`scope.refresh_hz: 60`、
  `comparison_scope` 只有 hardware/product/platform/scenario），
  经 `importer.read_metric_bundle` + `contracts.validate_metric` 校验。

### 3.4 恢复前提（VERSION-E1）

- 恢复资产：`<run>/native-unit-order.json`（`native-analysis-unit-order/1`）+
  其中每个 `receipts[].path` 文件存在且 SHA 与 `receipts[].sha256` 一致。
- `native_chain.recovery_assets()` 在无 order、无收据、收据文件缺失、内容被改时都拒绝。
- 完整输入准入单列：`source_snapshot._source_snapshot_error` 对已删除 raw 返回
  `imported source is no longer available: …`；`analyze_run(resume=True)` 必须失败关闭，
  结果记为 `resume_after_raw_delete: {status: "failed_closed", …}`。
- 未改产品恢复能力，也未把 checkpoint-only reduce 与完整 resume 混成一条成功断言。

## 4. 生产 / 消费

- 生产：本任务只产 `outputs/external-cooperation/G02-VERSION-R2/` 与其 handoff。
- 消费：本目录面向领航 / A01 的独立复验与公共候选绑定；`tests/g02_external_version/`
  与产品一律不消费本目录（staged 是镜像，需领航按 `patches/` 应用后才成为仓库文件）。
- 本任务**没有**修改产品源码、公共头、契约、类图、迁移计划或台账；因此没有跨模块接口变化
  需要同步契约/类图。唯一对外可见的“接口”是验收套件自己的 freeze schema
  （`g02-external-version-freeze/1` → `/2`，仅套件内部使用）与套件身份（v1 → v2）。

## 5. 异常与边界

- 时间域：只接受 `trace`。`oracle.operation_bound_ns` 对其他域直接 `OracleError`，
  避免把 `unix` 语义套到 `trace` 输入上。
- 单位：要求整数微秒且 `us*1000` 精确等于实际 ns；不满足即断言失败，不做四舍五入。
- 半开区间：左界含、右界排他；跨右界帧、起点等于右界帧都不得绑定。
- 空 catalog：`create_run` 不带 `acquisition_metadata` 时 `local_scopes == []`、
  `scope_catalog.status == "not_installed"`（这是 V08 原缺陷的负例，被显式断言）。
- 目录/身份：`prepared_local_tools` 用 `case_identity.from_trace_path` 取
  `case_directory`（产品自己的函数，不复制规则）；找不到目录身份即断言失败。
- 缺测：`result_refs` 必须与 `history_runs` 同集合（产品自身校验），
  `None` 引用只能表达“无登记结果”，不能表达“有结果但无值”。
- 恢复：asset 门在前，replay 声明在后；raw 删除后仍存在的资产才算数。
- 候选：无候选 → `WaitingForCandidate`；默认库 / 过期 / 身份不符 → `FreezeViolation`。

## 6. 实际命令与结果

在仓库根 `F:\Pythonproject\PerfSage`，`PYTHONPATH=src`：

| 目的 | 命令 | 结果 |
| --- | --- | --- |
| 固定输入 SHA | 见 `checks/inputs-verified.json` | 3/3 一致 |
| 生成器逐字节自检 | `python outputs/external-cooperation/G02-VERSION-R2/staged/tests/g02_external_version/generate.py --check` | 退出 0，36 输入 / 11 用例 |
| 封版 | `... generate.py --seal` | `files=45 source_guard=25 sealed_receipts=7`，freeze `5f26be4c…8988` |
| 可运行机制检查 | `python -m pytest outputs/external-cooperation/G02-VERSION-R2/staged/tests/g02_external_version -q -p no:cacheprovider` | **31 passed**，0 native 调用（`checks/pytest.log`） |
| 全部反例证据 | `python outputs/external-cooperation/G02-VERSION-R2/checks/run_checks.py` | 退出 0，10 份证据 JSON |
| patch 与 SHA | `python outputs/external-cooperation/G02-VERSION-R2/checks/make_patches.py` | 8 个 patch，全部回放校验通过 |
| 原 v1 套件完整性 | 逐文件 SHA256 对比 `tests/g02_external_version/freeze.json` | 45/45 一致，`source_drift` 与 v1 `files` 漂移均为空 |

环境记事（不掩盖）：本会话开始处理前，曾在原目录跑过一次
`python -m pytest tests/g02_external_version -q`，结果为 **20 passed**（即 v1 原状仍通过）。
该次执行只经原套件自己的 `scratch` fixture 在**已存在**的
`outputs/external-cooperation/G02-VERSION-CASES/scratch/` 下建/删了一个
`pytest-<uuid>` 子目录，退出时由 fixture 自行删除，该目录内容与之前一致（现无
`pytest-*` 残留）。此后为免向 v1 交付目录写入，本任务的复验一律在独占目录内进行，
封版时改用“逐文件 SHA256 对比 v1 freeze”这种纯只读方式证明原目录未改。

状态分档：

- `passed`：固定输入 SHA；生成器逐字节复现；封版与锚；源守卫 25 项无漂移；
  31 项可运行检查；时间不相交反例（7 条操作全部 `legacy_disjoint` 且
  `derived_intersects`）；本文件 §3 各条纯 IO/装配结论；patch 回放。
- `failed`：无。本轮没有出现先前失败再靠重跑掩盖的情况；唯一一次中间失败是
  `test_operation_catalog_duplicates_and_order_do_not_change_the_identity`
  首版错误地假设“反序不改变指纹”，实测发现 `local_scopes` 顺序属身份项，
  遂把断言改为“坐标不变、身份因顺序而不同”，并保留该语义说明。
- `skipped`：无。
- `prepared_not_run`：8 组真实原生链
  （`version_ab`、`multi_case`、`operation`、`correspondence`、`target_zero`、
  `history_zero`、`failed_cycle`、`recovery_duplicate_order`）、安装态、性能、
  真实设备业务效果。原因：当前工作树不是冻结候选，任务书禁止构建 / 替换默认库 /
  用旧 DLL 冒充。`checks/native-chain-status.json` 记
  `status=prepared_not_run, passed=0, built=false, native_loaded=false, old_dll_used=false`。

环境：Windows 10 19045，Python 3.12.14（`runtime\venv`），无构建、无原生加载。
唯一的 ACL 相关既有目录 `.acl-recovery-g02-version/` 与本任务无关，未动。

## 7. 未完成项 / 未决（明确列出，不伪造）

1. **`members[].value = null` / `unknown_samples > 0` 无法构造。**
   `perfsage.vnext.contracts.validate_metric` 对 jank 记录 `setdefault('count', 1)`、
   对 startup 记录强制 `measurement.value` 有限，因此不存在“已登记但无值”的产品合法样本；
   要覆盖它必须新增产品侧的“显式未测样本”表达（owner：metrics ingress / contracts），
   或改 `history-comparison-detail/1` 合同。两者都不在本任务范围，手写 `analysis.json`
   冒充原生缺测事实被禁止。已在 `checks/missing-measurement.json.unresolved` 记录。
2. **原生断言仍未实测。** `V03` 的 `assigned_frames=1 / unassigned_frames=1 /
   unassigned_frame_identities=[53] / reason=frame_outside_operation_intervals`、
   `V07` 的 cohort `status/missing/null` 与 `history_sample_count=1`、
   `V08` 的 `aligned_groups==1` 与 `eligible_records==bound_records`、
   `V09` 的 `failed_closed`，都是从已读产品规则与帧计划推导的 `prepared` 期望，
   需领航绑定真实候选后由 8 组链实测确认。
3. **公共候选绑定未实现**（任务书写明属领航 / A01）。本任务只交消费点与
   path → SHA 清单（`candidate-binding.md`）。
4. **未来候选的重绑协议未实现**，只写清协议步骤：按新 source snapshot 另立套件身份 →
   `generate.py --seal` → 保留旧封版为历史；不新增任何旁路开关。
5. 安装态、性能、真实设备业务效果未评估。

## 8. 保护与停写

- 未提交任何 git 改动；工作树原有的未提交修改全部保留（`git status` 中
  `M docs/…`、`M native/…`、`M src/…`、`??` 等条目均非本任务产生）。
- 未构建、未替换默认库、未部署、未重启服务、未打开报告、未改 ACL、未删用户数据、
  未运行交付里的未知 exe 或构建脚本、未修改 root 台账。
- 交付后停写，不自行接平台组或公共绑定工作；本目录之外只写了本 handoff 与
  `writer-status.json` 所指向的独占交付文件。
