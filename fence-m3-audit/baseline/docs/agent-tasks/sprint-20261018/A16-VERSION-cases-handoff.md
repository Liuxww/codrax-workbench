# A16 / G02-VERSION-CASES：版本比较独立验收输入

任务：`G02-VERSION-CASES`（[任务书](../../implementation-v2/external-dispatch/G02-VERSION-CASES.md)），
负责人 A16。2026-10-18。只执行本项，不开展 H02、Q01 或下一个任务；完成后停写。

## 认领、前置与边界

- 已读根 `AGENTS.md`、[V2 README](../../implementation-v2/README.md)、priority-and-depth、
  本任务书与同目录 README、architecture-v1 contracts/migration/README 相关节、原 ledger、
  以及 M01/M02/M03（[A03-handoff](A03-handoff.md)）、H01（[A04-handoff](A04-handoff.md)、
  [A02-handoff](A02-handoff.md)）和既有 G02（`tests/g02_acceptance/`、`A16-handoff.md`）。
- 开工 `git status` 保护脏树：其他会话仍在直接改 C++，本任务**不构建、不替换 DLL、不重启、
  不部署**，也不把当前工作树当冻结候选。
- 只写：`outputs/external-cooperation/G02-VERSION-CASES/`、本文件、
  `tests/g02_external_version/`（独占）。未改产品源码、作者测试、公共 conftest、默认库、
  冻结输出基线、ledger 或架构文件。
- 台账状态未由本任务修改；`ready_tasks` 仍含 `G02-VERSION-CASES`，交领航核收。

## 局部实施设计

| 层 | 实际入口 | 本任务用途 | 原生 |
| --- | --- | --- | --- |
| 正式准入 | `vnext/run_admission.py::create_run` → `importer.scan`、`case_identity.from_trace_path`、`import.json` | 从 `<case>_<execution>/hitrace/*.ftrace` 派生 `side`/`sha256`/`test_case_name`/`test_case_execution_id`，并原样冻结 | 否 |
| 请求装配 | `vnext/native_execution.py::_request` | `native-analysis-unit-request/1`：unit/fingerprint/attempt、manifest 源顺序、空 `input_assets`/`budget_receipt` | 否 |
| 恢复身份 | `vnext/native_checkpoints.py::_request_identity` | attempt/assets/slots/continuation 不重定义观测；输入顺序变化改变身份（旧 checkpoint 不得静默复用） | 否 |
| 收据暂存 | `native_checkpoints.py::stage_derived_receipts` | reference 原样透传；普通收据按 `case-checkpoint-receipt/1` 原字节落盘；重复不静默去重/改写 | 否 |
| 正式执行 | `engine.analyze_run` → `native_execution.run_trace` → `_execute_jobs` → `native_unit.execute` → `_save_outcome` → `_reduce` → `publish_trace` | 版本 AB、多用例多执行、历史/失败周期 | 是（prepared） |
| 派生发布 | `engine.publish_derived_run` → `publish_case_receipts` → `publish_receipts` → `_reduce` | 已提交 case 收据的全局归并、重复收据不翻倍 | 是（prepared） |
| 读回 | `result_store.ResultReader.read(keys)` | 已保存投影的身份/合同读回，不触发重新分析 | 是（prepared） |
| 守卫 | 本任务 `guard.py` | 冻结/源码 SHA/密封收据/候选绑定，拒绝默认库、缺失、过期与漂移 | 否 |

**输入与期望依据**（均为独立编写，未从产品结果反推）：

1. **半开区间**：帧区间 `[start_ns,end_ns)`；相邻帧共享边界但不共享时间点。
   `V01/V04/V06` 专门构造相邻帧（adjacency 1/2/1），`oracle.py` 复算并拒绝重叠。
2. **身份**：`source_id/sha256/side` 与 `test_case_name+test_case_execution_id` 原样保留；
   基线引用只能来自 `baseline`；输入顺序属于请求身份。
3. **完整分母**：`frame_count == normal+anomaly+unknown`；异常数只随
   `duration_ns > threshold_ns`（20 ms）变化。`V01` 的帧 12/13 与 `V02` 的帧 32/43
   没有任何嵌套工作点位，仍必须计入异常分母，故计数与根因命中解耦。
4. **事实与 unknown**：不可用来源保持 unknown 并记录原因；**基线 0** 是实测 0 样本
   （`sample_count=0` 的真实前序 run），不冒充 `normal_samples`，不做除零比例；
   缺测量不填 0。
5. **已密封版本**：只引用已接收的 `perfsage-vnext-frame-matching/1`、
   `exact_operation_frame_correspondence/3`、`frame-matching-audit/1`、
   `history-comparison-detail/1`、`comparison-measurements/1`、`native-analysis-unit-*/1`，
   以及 104r2 已密封候选身份（artifact `1041003f…`、build `55d342a3…`）。
   H02 差值/解释变化仍在途，本套件不写其期望。

## 用例与覆盖

11 例：`V01` 目标AB+基线AB、`V02` 2 用例 × 2 execution、`V03/V03N` 同操作跨 Trace 正反例、
`V04/V04N` 插入与缺帧、`V05` 歧义、`V06` 正常基线与目标 0 异常、`V07` 基线 0 与缺测量、
`V08` 执行周期失败/缺操作/钟表对齐失败、`V09` 增量恢复/重复收据/输入顺序变化。
逐项要求→用例→期望→检查见
`outputs/external-cooperation/G02-VERSION-CASES/coverage-matrix.json`。

- 适配器：`formal_task`（真实 `create_run`/`analyze_run`/派生发布）与 `native_unit`
  （正式原生单元，`local_scopes` 作为冻结输入记录，不从结果推操作）。
- 负例：每例都有不同期望的对照例（同操作/错操作、插入/缺帧、正常基线/目标 0、
  有历史/无历史等），见 `cases.json.negative_control`。
- 输入独立性：36 份小 `ftrace` 全部由生成器写出；与 `tests/g02_acceptance/inputs`、
  `tests/fixtures/native_parallel` 无相同内容摘要，未复用作者 fixture。

## 实际改动（全部新增）

- `tests/g02_external_version/`：`generate.py`、`oracle.py`、`guard.py`、`cases.json`、
  `inputs/`（36 份）、`native_chain.py`、`run_chain.py`、`test_version_cases.py`、
  `freeze.json`、`seal.py`、`README.md`。
- `outputs/external-cooperation/G02-VERSION-CASES/`：`README.md`、`coverage-matrix.json`、
  `status.json`、`ingress_probe.py` + `ingress-receipt.json`、`summarize_checks.py`、
  `checks.log/xml/json`、`delivery.json`。
- 本文件。
- 无产品/测试/默认配置/冻结基线改动；无真实 Trace、私有配置或凭据。

## 实际运行与收据

```powershell
$env:PYTHONPATH='src'
runtime\venv\Scripts\python.exe tests/g02_external_version/generate.py --check
runtime\venv\Scripts\python.exe tests/g02_external_version/generate.py --seal
runtime\venv\Scripts\python.exe -m pytest tests/g02_external_version -q -p no:cacheprovider `
  --junitxml=outputs\external-cooperation\G02-VERSION-CASES\checks.xml
runtime\venv\Scripts\python.exe outputs\external-cooperation\G02-VERSION-CASES\ingress_probe.py
runtime\venv\Scripts\python.exe outputs\external-cooperation\G02-VERSION-CASES\summarize_checks.py
```

- 生成器：36 输入 + 11 例，`generate.py --check` 字节一致；`--seal` 产出
  `freeze.json`（SHA256 `8cc543b6…`，44 文件、23 项源码守卫、7 份密封收据、
  G02 既有 8 份基线 SHA）。
- 测试：**20 passed / 0 failed / 0 skipped**，`checks.log` 墙钟 4.96s、junit 合计 6.793s
  （`checks.log/xml/json`，python 3.12.14）。覆盖：冻结与锚、生成器可复现、源码守卫、覆盖矩阵、负例存在性、
  原文法与半开区间复算、正式 `create_run`（原始 ftrace → 冻结 manifest）、
  请求身份顺序敏感/attempt 不敏感、重复收据暂存、候选拒绝与 `prepared_not_run` 边界。
- 正式准入：`ingress-receipt.json` 记录 4 个 source（2 target + 2 baseline）、
  原字节 SHA、`launch/e1`、`launch/e2` 身份与 `local_scopes=[]`；
  `native_called=false`、`analysis_written=false`、`result_json_written=false`。
- 冻结基线：G02 8 份既有 golden/保存报告只读校验通过，未重算。
- 成本：可运行检查 4.96s（合成小输入）；未测 USS/RSS、4000 份吞吐或真实收益，
  不据此声明性能。

## 原生链：prepared_not_run

`tests/g02_external_version/native_chain.py` 已实现 8 组断言（`version_ab`、`multi_case`、
`operation`、`correspondence`、`target_zero`、`history_zero`、`failed_cycle`、
`recovery_duplicate_order`），但**本任务不构建/不运行**：

- 现状：当前工作树不是冻结候选（其他会话仍在改 C++），既有候选不能代表新源码；
  按任务书与 README，真实原生检查清楚写 `prepared_not_run`。
- `run_chain.py` 无候选时返回退出码 2，且不创建输出目录（`test_prepared_chain_is_not_run_without_a_candidate`）。
- 绑定条件：显式候选、非默认库、build 侧车 `artifact_sha256` 与实际字节一致、
  必需生产 TU（`analysis_unit/unit_comparison/unit_frame_matching/unit_population/
  unit_scopes/unit_sources/unit_work_evidence`）齐全、侧车全部源摘要与磁盘一致、
  冻结 23 项 `source_guard` 无漂移、加载的 `implementation_identity()` 与侧车一致。
- 预期失败反例（机制已自检）：默认库、缺失候选、错误 artifact 摘要、过期源快照、
  源码漂移均被拒绝；未绑定候选不产生通过收据。
- 执行命令（领航在源码冻结后）：
  `runtime\venv\Scripts\python.exe tests/g02_external_version/run_chain.py --candidate <dll> --build <build.json> --output outputs/external-cooperation/G02-VERSION-CASES/chain-<id>`。
- 多 run 场景（`V07`）的期望人口来自**本套件真实前序 run 的 `analysis.json`**，
  不手写结果 JSON；`V09` 删除自建原始输入后由 checkpoint reduce，并用 `ResultReader`
  读回同一分析身份。

## 契约/版本与兼容

- 未改公开请求/结果/收据/order/reduce 版本、ABI、事实/解析缓存或默认库；
  只用 `native-analysis-unit-request/1`、`native-analysis-unit-result/1`、
  `native-analysis-unit-receipt/1`、`native-analysis-unit-order/1`、
  `native-analysis-unit-reduce/1` 与上述已密封分析合同。
- 新增仅验收侧信封：`g02-external-version-suite/1`、`g02-external-version-freeze/1`、
  `g02-external-version-checks/1`、`g02-external-version-ingress-receipt/1`、
  `g02-external-version-chain-receipt/1`。不是产品 API。
- H02 未实现/未验收，不作为本任务前置；本套件不改变原首根因、顺序、统计或冻结输出。

## 剩余项 / 等待项

1. **领航**：确认源码冻结后提供源码一致候选，执行 `run_chain.py` 8 组；任何源码漂移
   须重基本套件（`freeze.source_guard` 会拒绝旧期望）。
2. **H02（A04）**：版本差值/解释变化在途，本套件只引用已密封版本，不预写期望。
3. **真实数据/收益**：合成样例不证明设备版本、用户业务收益或生产批准；4000 份规模、
   进程树内存与吞吐未评估。
4. 环境备注：workspace-write 沙箱下 `outputs/external-cooperation` 新目录曾被 Windows
   文件权限拒绝；ACL 修复脚本因 `outputs` 缺少当前用户 `WRITE_DAC` 而拒绝修复，
   报告在 `.acl-recovery-g02-version/acl-report-869deca6d5894888a5b7d19c0bf7aa92.jsonl`。
   用户切到 full access 后写入成功；本任务未手工改 ACL/所有者/产品文件。

本任务交付到此停止，不自动开展下一项、不更新 ledger、不部署、不打开报告。
