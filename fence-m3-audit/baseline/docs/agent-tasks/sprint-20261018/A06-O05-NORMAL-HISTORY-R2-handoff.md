# A06-O05-NORMAL-HISTORY-R2 交接：R01–R07 原作者定点返修

任务依据：`docs/agent-tasks/sprint-20261018/A16-O05-NORMAL-HISTORY-R2-repair-tasks.md`。
只修独立裁决 R01–R07；同一模块由同一写入者统一修订。范围仍只服务丢帧与应用启动，
操作响应慢暂停。未改产品源码、公共头、正式构建输入、架构/UML、原 ledger、冻结测试或基线，
未构建产品整库、未加载任何 DLL、未部署或打开报告。

## 1. 固定输入核验（开工一次，封版前再一次）

| 固定输入 | 声明 SHA256 | 实测 | 结论 |
|---|---|---|---|
| `outputs/external-cooperation/O05-NORMAL-HISTORY/delivery.json` | `c98c9a2d…771f22` | 一致 | 通过 |
| `outputs/external-cooperation/G02-O05-NORMAL-HISTORY-REVIEW/delivery.json` | `3b986cc7…4ad0a8` | 一致 | 通过 |

另核对独审 `writer-status.json`（delivery/handoff 双 SHA）、`files` 字典与 `checks.json`：
R1 的 15 项制品与 5 个固定输入的字节一致，停写状态成立。`decisions.json` 给出
5 accepted / 7 revise / 4 needs_evidence；本轮只处理 7 项 revise，N01 作为窄入口边界一并收口。
R2 路径开工时为空（无既有交付、无同名 handoff），未覆盖或重复启动任何会话成果。

## 2. 实际函数 / 字段 / 异常 / 版本映射

完整映射见 `staged/design-r2.md`（R07 修正版，不覆盖 R1 已密封的 `design-mapping.md`）。
要点：

- 实际接口就是头文件里的 `OpportunityComparisonInputs`（5 个借用只读指针）+
  `validate_cross_frame_opportunities` / `reduce_opportunity_validation`。
  **没有** `global_depth_summary` 参数；全局 depth 输入即
  `OpportunityComparisonInputs::depth_summary`（R07）。
- 唯一附加字段仍是 `candidate.comparison_evidence`（10 个子字段，不增不减）；
  `validator_revision` 仍为 `o05/1`（字段与状态取值未变，R2 只收紧判定、计数与提交语义）。
- 新增消费的真实字段：O04 `coverage.complete`、`missing[]`、`capacity_limited`、
  `detector_inputs[]{detector,status,examined_rows,admitted_rows,omitted}`；
  U02 `normal_control_scopes{eligible,examined,not_examined}`；
  来源描述符 `comparison_scope{workload,thermal_state,product,platform,collection_signature}`。
  均为既有生产者已写出的字段，不新造人口、不在 Python 补判断。

## 3. R01–R07 的实际修复与真实调用

复现基线：把独审探针只读复制到 `audit-inputs/`（`extended_probe.cpp` SHA
`a8eac084…`、`memory_probe.cpp` SHA `d7717f8f…`、`probe.cpp` SHA `36ac0d9f…`、
`external_hooks.cpp` SHA `d3155462…`），未改一行探针，只用 R2 模块替换 include/链接对象。
独审 `native-run-004/` 的原收据保留在 `audit-inputs/` 作为 before 证据。

| 项 | 修复位置（R2） | 真实调用 | 结果 |
|---|---|---|---|
| R01 | `Commit` 暂存 + `apply_commits`；已有注解补全与新注解同批准入 | `reduce_opportunity_validation` ×2（额度耗尽 / 充足）；作者例 `r01_global_completion_is_atomic` | 耗尽时文档逐字节不变、`annotated=0`/`resolved=0`；充足时只单向补 `interpretation_changed` 与 `comparison_ref`，`status/coverage/missing` 不重判 |
| R02 | `read_scan_proof`、`candidate_scan_complete`、`take_control_counts`、判定链与 `coverage.complete` | 独审 `unclassified_normal_work_is_not_exclusion`、`unexamined_controls_cannot_be_complete`；作者例 `r02_unclassified_and_partial_controls_abstain` | 两项由失败转通过；缺逐条件证明 → `needs_evidence` + 精确缺口，`complete=false` |
| R03 | `Owners`（有界多归属 4）+ `add_owner` + `find_occurrence` | 独审 `overlapping_control_scope_order_stable`；作者例 `r03_overlapping_control_scope_order` | 两种 scope 顺序都 `refuted`，注解按 `candidate_id` 逐字节一致；超出归属上限改为 abstain |
| R04 | `dimension_evidence`、`comparability`、判定前置门、`population_identities_match` | 独审 `execution_identity_does_not_prove_thermal_equality`、`different_fingerprint_not_complete`；作者例 `r04_population_identity_mismatch`、`declared_scope_supports_absence` | 两项由失败转通过；无声明维度 → `partial`/`unknown` 并停在 `needs_evidence`；声明完整 `comparison_scope` → `complete` + `supported_pattern`；fingerprint 不一致 → `not_comparable`，不 `refuted` |
| R05 | `index_charge`（分配前预付）+ 报表与候选表预付 + `stage_annotation` | 独审 `memory_probe`（4 scope / 1024 call / 16 384 B 额度）；作者例 `r05_index_is_charged_before_allocation` | peak 123 424 B → **13 880 B**（≤16 384），own 7 896 B → **16 384 B derived / 1 024 B strings**（≥peak），`within_derived_allowance=false → true`；索引拒绝发生在分配前 |
| R06 | 两个消费补丁 + `patch-manifest.json` | `-fsyntax-only -Werror` ×2；独立严格 applier 往返；R2 自测与独审 27 项 | 见 §4 |
| R07 | `staged/design-r2.md` | 与头文件、两处定义、两个调用点逐项比对 | 实际签名一致，无多余参数 |

独审 27 项结果：**before 21 通过 / 6 失败 → after 27 通过 / 0 失败**（同一份探针，未改期望）。
作者原生自测 **21 组全通过**（R1 15 组按 R2 语义更新 + 6 组 R2 专项）。
ASAN 复跑（`-O1 -g -fsanitize=address`，运行时 DLL 通过 PATH 提供）21 组全过、无报告。

## 4. R06 兼容投影（只落在既有字段）

R2 补丁把审计投影到 **已存在** 的 `cross-frame-opportunities/1` 字段，不新增字段、不改 ABI：

| 位置 | 投影 |
|---|---|
| 单元文档 | `coverage.normal_comparison` ← 审计 `status`；`capacity_limited` ← 审计同名 bool；`missing[]` 去重追加审计 `missing` |
| 单元候选 | `coverage.normal_comparison` ← 该候选 `comparison_evidence.status`；`missing[]` 去重追加该候选的比较缺口 |
| 全局文档 | `capacity_limited` ← 审计同名 bool；每个保留的 unit summary 的 `missing[]` 去重追加；其候选同上 |

效果：整批不注解时，保存结果里仍能看到 `status`/`capacity_limited` 与具体原因，
“没有注解”不再等于“已检查且干净”。unit 与 global 的 `shared_total_*` 衔接同一次
`combine_evidence_reservations`，不重复累计；报告阶段只读已保存字段，Python 不重算。

**新前像（R06 要求的漂移登记）**：
`native/analysis_unit.cpp` 仍为 `67d9a54e…`（与 R1 相同）；
`native/unit_population.cpp` 已从 R1 的 `f61edfe5…` 漂移到 `e6ca08ac…`，
R2 按获准输入的当前前像重新生成补丁并记录前后 SHA。
`patch-manifest.json` 同时保留 `r1_preimages` 与 `preimage_changed_since_r1`，
不模糊套旧前像、不覆盖其他 owner 改动。

## 5. 有意语义变化与旧期望差异（不隐藏、不重写旧样例）

| 旧样例/期望 | R2 新结果 | 原因 |
|---|---|---|
| 作者例 1：`comparability=complete` 且 workload/thermal/version=`equal` | `partial` 且三者 `unknown`，`fact_capability=equal`；判定仍 `refuted` | R04：同执行身份不是负载/冷热/版本证据 |
| 作者例 2：`not_comparable` + `workload=different` | `partial` + `workload=unknown` + 理由 `work_comparison_not_bound_to_candidate`，判定仍 `needs_evidence` | R04：无逐候选 join 的全局 M03 不得广播 |
| 作者例 6：`supported_pattern` | `needs_evidence` + `comparability_dimensions_not_recorded`；新增“声明完整 comparison_scope”正例达到 `supported_pattern` | R02/R04：absence 需要可比性证明 |
| 作者例 10：own `0/0` | own `1024/0`（剩余 1 KiB 被报表底价占用） | R05：返回的审计本身是真实新增分配 |

旧测试与旧期望文件按原样保留在 `inputs/author-r1-native-test.cpp`（SHA `8fe3ac33…`），
未改写、未删除。独审 27 项与分配探针的旧期望原封不动，全部转为通过；没有任何一项靠改期望凑绿。

## 6. 状态分类

- **passed**：R2 模块 `-O3 -Wall -Wextra -Werror` 编译；作者 21 组原生自测；独审 27 项；
  分配探针；ASAN 复跑；两个 patched 集成单元 `-fsyntax-only -Werror`；补丁独立往返 6/6；
  两个消费点语法与投影逐项核对。
- **failed（保留，不用后次成功覆盖）**：
  1. R2 首个草稿把非 control scope 从工作索引里排除，导致问题帧成员解析不出执行域；
     作者自测立刻暴露（`examined` 归 0），改为“所有权索引含全部已准入 scope、对照记账仍只算 control”。
  2. R2 中途 `comparability` 的 status 曾从临时 `Value` 借出 `string_view`，判定门读悬垂文本；
     作者自测发现 R04 用例与打印出的 comparability 对象矛盾，改为先持有 `Value` 再借用。
  3. R06 首版 reduce 补丁误用 `operation_analysis::get` 的返回值（返回指针）与不存在的
     `operation_analysis::at`，`-fsyntax-only -Werror` exit 1（4 个错误）；改为指针解引用 +
     `std::get_if<facts::Array>` 后通过。
  4. `git apply -p1` 在本仓库内按仓库根解析路径并输出 `Skipped patch`（R1 已记录，R2 仍在）；
     两侧 SHA 复核未变，仓库文件未被改动；往返证据改由严格 applier 提供。
  以上 1–3 是作者 R2 过程中引入并当场修正的缺陷，明确登记为“作者自测发现、非独审项”。
- **skipped**：无（本轮没有跳过任何 R 项）。
- **prepared_not_run（交 A00/A01/独立复验）**：产品整库构建与真实 CABI
  `perfsage_execute_analysis_unit` / `perfsage_reduce_analysis_units`；真实保存/读回/报告消费；
  恢复与去重；真实 Trace 业务效果；真实规模与收益；运行中取消线程；进程树 USS。

## 7. 供 A00/A01 的兼容投影方案（未核准不宣称完成）

1. **已实施（只落在既有字段）**：见 §4。不需要新的公共 ABI，旧结果缺这些字段即为“未记录”。
2. **待核准（未实施）**：把完整审计树（`control_examination`、`scan_proof`、`index_capacity`、
   `report_reserved_bytes`/`report_unreserved_bytes`）作为可选附加叶
   `payload.opportunity_validation`（`opportunity-validation/1`）保存与读回。
   缺省即 `not_recorded`，不改旧语义、不改 ABI、不新增用户配置。
3. **待核准（未实施）**：逐观测的可比性分类（每个对照观测的逐模式扫描完整性、
   `comparison_scope.thermal_state`/`workload`）。没有它，`supported_pattern` 无法达到
   `complete`，O05 会正确降级为 `needs_evidence` 而**不**编造字段。

## 8. 未完成与仍属他人的前置

- **N02**：整库接线/构建/CABI/保存读回/报告/恢复归 A01；R2 只交精确补丁与语法/投影证据。
  `unit_population.cpp` 前像已漂移，应用前必须按 `patch-manifest.json` 复核 SHA。
- **N03**：真实规模、真实收益、运行中取消线程、USS 均未验证；R2 的 ASAN 只是本地内存检查，
  分配探针只是 C++ 新增存活分配请求，不是 USS、不是吞吐、不是 4000 份验收。
- **N04**：H02/M03 与候选之间仍无可信逐候选 join；只主张人口级 `interpretation_changed`，
  不把人口级变化写成某候选引起的性能退化。
- U02 reduce 层仍不带顶层 `normal_population`/`population_coverage` 与逐工作正常绑定，
  全局入口因此保持 `needs_evidence`（如实降级，未私造人口）。

## 9. 交付与停写

交付物见 `delivery.json`（完整仓库相对路径 → 小写 SHA256 的 `files` 字典，只列本任务输出与本
handoff）。`repair-results.json` 按 R01–R07 逐项记录位置、复现输入、真实调用、结果、
语义变化、证据与剩余 owner。密封 `writer-status.json` 后立即停写，不自派下一任务，
不改产品、原交付、台账或冻结基线。

## 10. 复现命令（全部在本目录内，未构建产品整库、未加载 DLL）

```
# 1) R2 模块严格编译（产品同款）
clang++ -std=c++17 -O3 -Wall -Wextra -Werror -UNDEBUG \
        -I native -I <R2>/staged/native -c <R2>/staged/native/unit_opportunity_validation.cpp
# 2) 作者原生自测（21 组，含 cost 模式）
clang++ -std=c++17 -O2 -Wall -Wextra -Werror -UNDEBUG -I native -I <R2>/staged/native \
        <R2>/staged/tests/native_opportunity_validation_o05_r2.cpp \
        <R2>/staged/native/unit_opportunity_validation.cpp native/unit_json.cpp \
        native/fact_store.cpp <R2>/local-build/external_kernel_hooks.cpp -o <R2>/local-build/o05-r2-native.exe
# 3) 独审探针（未改一行）对 R2 模块
clang++ ... <R2>/audit-inputs/extended_probe.cpp <objs> -o extended_probe.exe
clang++ ... <R2>/audit-inputs/memory_probe.cpp  <objs> -o memory_probe.exe
# 4) patched 集成单元语法检查与补丁往返
clang++ -std=c++17 -fsyntax-only -Wall -Wextra -Werror -I native -I <R2>/staged/native <patched unit>
python <R2>/verify_patches.py
```
一键脚本见 `build_and_run.cmd`。
