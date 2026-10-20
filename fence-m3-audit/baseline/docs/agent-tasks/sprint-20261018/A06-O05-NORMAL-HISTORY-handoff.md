# A06-O05-NORMAL-HISTORY 交接：正常对照与历史反证的 C++ 实现

任务书：`docs/agent-tasks/implementation-v2/deepseek-dispatch/O05-NORMAL-HISTORY.md`。
范围只服务丢帧与应用启动；不接 O06、不生成方案、不改 A01 当前五小时候选构建输入。

## 1. 固定输入核验（开工时与封版前各一次）

| 输入 | 声明 SHA256 | 实测 | 结论 |
|---|---|---|---|
| `outputs/sprint-20261018-a06/o04/rev3/staged/native/unit_cross_frame_opportunities.cpp` | `3395bbc2…db9f3` | 一致 | 通过 |
| `outputs/sprint-20261018-a06/o04/staged/native/unit_cross_frame_opportunities.h` | `53ac1a71…bd1c21` | 一致 | 通过 |
| `outputs/sprint-20261018-a04/h02/rev2/delivery.json` | `b6737008…26268a` | 一致 | 通过 |
| `outputs/external-cooperation/G02-H02-R2-REVIEW/delivery.json` | `37692dd0…d4663` | 一致 | 通过 |
| `outputs/sprint-20261018-a01/batch-integration-prep/rev4-v05/delivery.json` | `6d5ec102…ad5a1c` | 一致 | 通过 |

接线目标的**固定前像**（生成 patch 时读取，封版前复核，见 `patch-manifest.json`）：

| 目标（只接线，不改） | 前像 SHA256 |
|---|---|
| `native/analysis_unit.cpp` | `67d9a54e35463686bb26594886f4c9882104197aed05649f0117bb05f41cf84f` |
| `native/unit_population.cpp` | `f61edfe504e46b281f099a6d1353c468bca615113134587a647fb6ac47de7112` |

两个文件在他会话中处于未提交修改状态。本任务只读它们、把 postimage 与 patch 放在自己的
目录，未写仓库文件；封版时再核一次前像，漂移即按 `patch-manifest.json` 的
`apply_only_to_pinned_base` 重新绑定，不猜内容。

## 2. 实际函数 / 字段映射（实现前先写，见 `design-mapping.md`）

新增独占模块 `native/unit_opportunity_validation.cpp/.h`（命名空间 `perfsage::unit`）：

```cpp
struct OpportunityComparisonInputs {           // 全部借用只读
    const Value *depth_summary;   // U02 analysis-depth-summary/1（单元或 reduce 后）
    const Value *work_summary;    // U02 work-evidence-summary/1
    const WorkEvidenceView *work_view;  // U02 真实 typed 视图（逐工作正常对照能力）
    const Value *history_differences;   // H02 history-comparison-differences/1
    const Value *work_comparison;       // M03 comparison-measurements/1
};
Value validate_cross_frame_opportunities(Value &opportunities,
        const OpportunityComparisonInputs &,const ControlView &,
        const EvidenceMemoryReservation &prepaid,EvidenceMemoryReservation *own);
Value reduce_opportunity_validation(Value &reduced_opportunities,
        const OpportunityComparisonInputs &,const ControlView &,
        const EvidenceMemoryReservation &prepaid,EvidenceMemoryReservation *own);
```

消费的真实字段（不改生产者）：

- O04 候选：`candidate_id`、`pattern_id`、`status`、`population_ref`、`scope_refs`、
  `work_refs`、`semantic_evidence[]`（`work_ref`、`evidence_ref`、`required_work`、
  `work_kind`/`object_lifetime`/`input_generation`/`target`/`consumer`、
  `queue`/`task`/`predecessor_task`/`ready_ns`/`explicit_edge_attested`、
  `origin_operation_ref`/`current_operation_ref`/`request_generation`/`current_request_generation`）、
  `relation_evidence[]`（`explicit_queue_predecessor` 的 predecessor/successor）、
  `evidence_refs[]`、`counterevidence[]`、`coverage`、`impact_basis`。两种真实形状都走同一份
  代码：单元 `candidates[]`，reduce 后 `unit_summaries[].candidates[]`。
- U02：`view.scopes[]`（`source_index/tid/start_ns/end_ns/control/observation/first_work/work_count/evidence`）、
  `view.call_index/scope_index`、`identities.sources[].descriptor`
  （`source_id/side/test_case_name/test_case_execution_id`）、`identities.unit_ref.analysis_fingerprint`、
  `normal_population`、`omitted_scopes`、`capacity_limited`；
  `analysis-depth-summary/1` 的 `normal_population{eligible,examined,unknown,status,unit}`、
  `population_coverage.status`、`scope_records[]{scope_ref,assessment}`；
  `work-evidence-summary/1` 的 `complete`。
- H02：`comparison_pairs_identity`/`snapshot_identity`、`status`、`measurements[]`
  （`comparison_id`、`status`、`measurement_change`、
  `explanation_change{implementation,versions,rule_version}`）、`omitted_comparisons`。
- M03：`status`、`completeness.population_complete`/`omitted_pair_comparisons`、
  `pair_comparisons[]{comparison_ref,comparability{status,reasons}}`。

输出只有一个新增可选字段 `candidate.comparison_evidence`（G00 核准，10 个子字段，不增不减）：
`validator_revision`=`o05/1`、`claim`=`abnormal_specific`、
`status`∈`supported_pattern|needs_evidence|refuted|not_evaluated`、`comparison_ref`、
`comparability{status,dimensions{work_identity,workload,thermal_state,version,fact_capability},reasons[]}`、
`coverage{eligible,examined,unknown,omitted,complete}`（未知为 null）、`evidence_refs[]`、
`missing[]`、`interpretation_changed`。原 `status`/`candidate_id`/`pattern_id`/`impact_basis`/
`coverage`/直接证据一律不改，测试用“去掉新字段后逐字节相等”断言。

## 3. 判定规则（两个入口共用同一实现）

1. `claim=abnormal_specific` 与候选自身 `pattern exists`（原 `status`）是两个主张；本模块只反证前者。
2. 原候选 `status=refuted`（必要条件已完整反证）→ `not_evaluated` +
   `candidate_refuted_by_necessary_condition`；不重复反证、不抹除直接证据。
3. 模式身份（`work_kind`/`object_lifetime`/`input_generation`/`target`，前驱 `queue`/`task`/`predecessor_task`，
   过期工作 `target`+请求代次+操作对）不完整 → `needs_evidence` 并给精确缺口。
4. 同一 source-local 业务执行域（`source_id`+`side`+`test_case_name`+`test_case_execution_id`）内的
   真实正常对照行（`WorkEvidenceView::Scope::control==true` 且该 scope 有真实 work 绑定）出现同模式：
   重复工作需 ≥2 个不同 `work_instance`（一次不算重复）；前驱积压要求 successor 与其显式
   predecessor witness 落在同一正常观测；过期工作一个正常成员即足。命中且
   `comparability.status=complete` → `refuted`；命中但 comparability 不完整 → `needs_evidence`。
5. 显式前驱边落在正常观测内、但其 predecessor witness 未被该观测准入 →
   记 `normal_predecessor_witness_not_examined` 并停在 `needs_evidence`（不完整检查不等于不存在）。
6. 同域正常观测已检查且无同模式、人口覆盖完整 → `supported_pattern`。
7. 缺正常人口 / 工作量 / 冷热状态 / 能力覆盖 / 历史测量 → `needs_evidence`；完全没给对照 →
   `not_evaluated`。未测样本永远不记 0，也不记 normal。
8. 同域对照的 workload/thermal/version 由构造共享（同一 Trace 同一执行），因此记 `equal`；
   跨域只认 M03 显式维度与 `analysis_fingerprint`，其余记 `unknown`，任一 `different` 即
   `not_comparable` 并保持 `needs_evidence`（不同负载不可比）。
9. `interpretation_changed` 只在 H02 出现“测量未变（`measurement_change=unchanged`）且
   implementation/versions/rule_version 变化”时为 true；本模块不写任何测量值、不写回归结论。
10. `impact_basis.duration_ns` 之类的墙钟值从不参与判定（测试用 1 ms 与 9000 s 两个取值断言结果逐字节相同），
    不把墙钟当 Running 或 CPU 成本。
11. 全局入口单向补全：已有 `comparison_evidence` 只允许 `interpretation_changed` false→true 与
    补齐 `comparison_ref`；`status`/`claim`/`coverage`/`missing` 不重算。重复 `candidate_id` 只注解一次并计数。

## 4. 有界索引、预算与顺序

- 一次调用建一次 `NormalIndex`：`scopes`/`scope_records` ≤8192，`by_work` 以 O04 的
  `(source_id, side, tid, source_call, start_ns, end_ns)` 六元组为键，`control` 覆盖非 control；
  每域的正常观测数按 `(domain, observation_id)` 去重后一次算出。候选只做查表，候选之间从不互相比较。
- 预算：沿用既有 8 MiB / 256 KiB 共享可选证据封套，`prepaid` 由宿主传入，`own` 只返回本次增量
  （`meter.bytes - prepaid.derived_bytes`）。不新增用户配置、不提高上限、不从保存 JSON 造授权。
  注解开销在写入前按固定上界 + 实际文本大小计入；**一次投入全部注解或全部不写**，容量不足时文档
  原样返回并在 audit 里给 `capacity_limited`/`omitted_candidates`，不产生“部分候选有新字段”的顺序依赖结果。
- 取消：每个循环按 `ControlView` 轮询，取消抛 `opportunity validation cancelled`，`own` 保持 `{0,0}`。
- 顺序：结果只依赖 `candidate_id` 与本候选证据，不依赖到达顺序（测试用正序/逆序两次注解逐字节相同）。

## 5. 接线（只交 patch，未改仓库文件）

| 位置 | 前像 → 后像 | 内容 |
|---|---|---|
| `native/analysis_unit.cpp` `execute_unit` | `67d9a54e…` → `8ce488f3…` | 加 include；在 O04 `discover_cross_frame_opportunities` 结果并入 `analysis` 之后、`receipt` 组装之前调用 `validate_cross_frame_opportunities`，输入取真实 `analysis_depth_summary`/`work_evidence_summary`/`work_view`/`comparisons.contract.comparison_measurements`；`own` 折回 `completed_optional_reservation` 并回写 O04 文档的 `shared_total_*` 两个既有字段（不加新字段） |
| `native/unit_population.cpp` `reduce_receipts` | `f61edfe5…` → `220009b2…` | 加 include；在 H02 `history_comparison_differences` 合并之后、`project_native_frame_explanations`/返回之前调用 `reduce_opportunity_validation`，输入取 `result.analysis_depth_summary`、`result.comparison_contract.{comparison_measurements,history_comparison_differences}` |

unit 人口、global 人口与重复收据分开：单元入口用 typed view（逐工作正常对照），全局入口只用
saved 摘要 + H02/M03（并显式记 `normal_control_work_binding_not_recorded`），重复 `candidate_id`
只在 audit 单独计数。报告/发布阶段不新增任何调用，保存读回直接复用已落盘字段（无 Python 侧对照算法）。

`patch-roundtrip.json`：独立严格 unified-diff applier 把两个 patch 从固定前像重放，
postimage 与 staged 文件逐字节相等（6/6 检查通过）。`git apply` 在本仓库内以仓库根解析路径，
故不作为往返证据（首次尝试输出 `Skipped patch`，两侧 SHA 复核未变，仓库文件未被改动）。

## 6. 实际命令与结果（全部在本目录内构建，不构建产品整库、不加载任何 DLL）

```
# 1) 模块严格编译（产品同款 -O3 -Wall -Wextra -Werror）
clang++ -std=c++17 -O3 -Wall -Wextra -Werror -I native -I <staged>/native \
        -c <staged>/native/unit_opportunity_validation.cpp -o <build>/module.o
-> exit 0

# 2) 最小原生 TU 链接并执行（真实链接新模块 + 生产的 fact_store/unit_json）
clang++ -std=c++17 -O2 -Wall -Wextra -Werror -UNDEBUG -I native -I <staged>/native \
        <staged>/tests/native_opportunity_validation_o05.cpp \
        <staged>/native/unit_opportunity_validation.cpp \
        native/unit_json.cpp native/fact_store.cpp <build>/external_kernel_hooks.cpp \
        -o <build>/o05-native.exe
-> exit 0；运行 -> "O05 native checks passed"，exit 0（15 组）

# 3) 局部成本（300 个真实 scope 的正常索引 + 128 个真实候选，5 次取最优）
<build>/o05-native.exe cost
-> scopes=300 candidates=128 annotated=128 own_derived_bytes=385696
   own_string_bytes=137216 best_ms=7.62（另两次运行 7.13 / 11.09 ms，机器有其他会话负载）

# 4) 两个 patched 集成单元的语法检查（不链接、不建库）
clang++ -std=c++17 -fsyntax-only -Wall -Wextra -Werror -I native -I <staged>/native \
        <staged>/native/analysis_unit.cpp      -> exit 0
clang++ ... <staged>/native/unit_population.cpp -> exit 0

# 5) patch 往返
python outputs/external-cooperation/O05-NORMAL-HISTORY/verify_patches.py -> failures 0
```

一键复现：`outputs/external-cooperation/O05-NORMAL-HISTORY/build_and_run.cmd`（本次实际跑通，
exit 0）。`local-build/external_kernel_hooks.cpp` 只为链接 `fact_store.cpp` 引用的两个
Trace-streamer C ABI 符号存在，本 TU 不解析 Trace、不调用它们，且其实现为“拒绝”返回值，
不冒充任何算法。

## 7. 实际 C++ 正反例（`staged/tests/native_opportunity_validation_o05.cpp`，15 组全通过）

| # | 用例 | 断言要点 |
|---|---|---|
| 1 | 同负载正常反例 | `refuted`；`claim=abnormal_specific`；候选原 `status` 仍 `supported_pattern`；去掉新字段后候选逐字节不变 |
| 2 | 不同负载不可比 | M03 `workload_different` → `needs_evidence`、`comparability=not_comparable`、`workload=different`、`thermal_state=unknown` |
| 3 | 缺覆盖 | 已检查同域正常观测但人口 `partial` → `needs_evidence`、`coverage.unknown=6`、`complete=false`、`normal_population_incomplete` |
| 4 | 零测量 vs 缺测量 | 记录 0 → `eligible=0`；未记录 → `eligible=null`、`unknown=null`；两者不相等 |
| 5 | 真实必要条件反证 | 原 `status=refuted` + `counterevidence` → `not_evaluated`、候选状态/反证/直接证据全保留 |
| 6 | 另一机制并存 | 正常观测里有一条 stale 工作、只有 1 个同身份重复 → 重复候选 `supported_pattern`，过期候选 `refuted` |
| 7 | 策略变化 | H02 同测量 + rule/implementation changed → `interpretation_changed=true`，不写任何测量/回归断言 |
| 8 | 重复输入 | 同一 `candidate_id` 两次 → 只注解一次、`duplicate_candidates=1`、`complete=false` |
| 9 | 乱序 | 正序/逆序注解按 `candidate_id` 逐字节相同 |
| 10 | 预算 | prepaid 只剩 1 KiB → 一个注解都不写、文档前后逐字节相同、`own={0,0}`、`capacity_limited` |
| 11 | 取消 | 抛 `opportunity validation cancelled`，`own={0,0}`，无注解 |
| 12 | 全局单向补全 | 已决候选 `status/claim/coverage` 不变，只 `interpretation_changed` false→true、补 `comparison_ref`，`resolved=1`、`unit_identities=2` |
| 13 | 墙钟不当成本 | 1 ms 与 9000 s 两个 `duration_ns` → 注解逐字节相同 |
| 14 | 前驱正常见证 | 前驱+后继都在正常观测 → `refuted`；只有 successor 在正常观测 → `needs_evidence` + `normal_predecessor_witness_not_examined` |
| 15 | 有证据无基线 | 全不给对照 → `not_evaluated` + `baseline_population_and_comparison_not_supplied`，直接证据保留、候选逐字节不变 |

## 8. 状态分类

- **passed**：模块 -O3/-Werror 编译；最小原生 TU 链接并执行 15 组（含 ASAN 复跑，见下）；
  局部成本实测；两个 patched 集成单元 `-fsyntax-only -Werror`；patch 独立往返 6/6；
  `build_and_run.cmd` 一键复现 exit 0。
- **failed（已保留，不用后次成功覆盖）**：
  1. ASAN 二进制首次运行为 `0xC0000135`（找不到 `clang_rt.asan_dynamic-x86_64.dll`）——
     环境缺 DLL 搜索路径，不是内存错误；把 `.toolchain/LLVM/lib/clang/22/lib/windows`
     加入 `PATH` 后复跑 15 组全过、exit 0。
  2. `git apply -p1` 在本仓库内按仓库根解析路径并输出 `Skipped patch`，未产生可用往返证据；
     复核 `native/analysis_unit.cpp`/`unit_population.cpp` SHA 仍等于固定前像（未改动仓库文件），
     改由 `verify_patches.py` 的严格 applier 出往返证据。
- **skipped**：早期草稿里一轮 fixture 索引错误（`call_index` 误用全局行号）在本地 10 项断言失败，
  修好后重跑全过；该中间态不作为证据保留，只记在此处避免“一次就通过”的误导。
- **prepared_not_run（交 A01/独立验收）**：产品整库构建与真实 CABI
  （`perfsage_execute_analysis_unit`/`perfsage_reduce_analysis_units`）端到端；真实 Trace 上的
  丢帧/启动业务效果；默认库/DLL/服务/部署；报告与保存读回的真实消费；A01 当前五小时候选构建。

## 9. 影响与未完成项

- 资源：无新增查询（`additional_queries=0`），无新增用户配置，无新预算维度；新增开销是
  “一次有界索引 + 每候选一次查表 + 每个候选约 0.4 KB 文本注解”，实测 300 scope/128 候选 7–11 ms、
  own 385,696 B derived / 137,216 B string（128 候选全部注解完成，未截断）。
- 产品行为：O05 只在候选上追加可选字段；原首根因、计数、异常人口、冻结基线、候选身份与
  `impact_basis` 均不改（测试逐字节断言）。
- 未完成 / 需下游确认：
  1. **全局入口的能力上限（如实登记）**：`reduce_work_evidence` 的 reduced
     `analysis-depth-summary/1` 不带顶层 `normal_population` 与 `population_coverage`，也不带
     逐工作正常绑定。因此全局入口能用真实 unit_summaries 汇总出 `eligible`/`unknown`，但
     `coverage.complete` 因缺覆盖证明保持 false，未注解的候选落在 `needs_evidence` +
     `normal_control_work_binding_not_recorded`。要提升到 `supported_pattern` 需要 U02 在
     reduce 层补一层显式覆盖证明或逐工作绑定——属 U02 owner 的业务契约增量，不在本任务内私造。
  2. `patch` 前像来自他会话仍在编辑的 `analysis_unit.cpp`/`unit_population.cpp`；应用前须按
     `patch-manifest.json` 复核 SHA，漂移则重新绑定，不按聊天内容重放。
  3. H02/M03 与候选之间没有可信的逐候选关联键（候选是工作级，H02/M03 是运行级指标对），
     因此 `comparison_ref` 指向冻结对照文档身份、`interpretation_changed` 是**人口级**结论，
     不冒充逐候选因果。要在候选级绑定，需要 O04/候选人重新发布带 `comparison_id` 的关联字段，
     属 G00 契约决策。
  4. `contracts.md`/UML 尚未登记 `comparison_evidence` 字段与 `o05/1` 修订号；按 README，
     跨模块接口登记由领航在合入时完成，本任务不改架构文档。
  5. 方案生成（S03）、多范围归并（O06）未接，也不在本任务范围。

## 10. 交付

见 `delivery.json`（文件字典为完整仓库相对路径到小写 SHA256）与本文件。
本交接与 `delivery.json`、`writer-status.json` 写完后停止写入，后续由独立会话验收。
