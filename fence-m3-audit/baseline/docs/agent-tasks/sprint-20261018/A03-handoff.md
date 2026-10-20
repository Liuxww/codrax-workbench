# 对帧（A03）交接：匹配、双侧测量与帧对应

2026-10-18。本文件记录 A03 各子任务的局部实施设计、实际改动、接口/版本、真实调用、
检查结果与剩余项。唯一进度权威仍是 [A00 台账](ledger.json)，本文件不复制进度表。

---

## M01：映射匹配字段与缺口

### 认领、前置与边界

- 本轮只执行 M01：核对匹配字段的完整生产接线与丢失位置，补本任务的实际函数/字段/
  异常/版本映射与匹配测试；**不重写算法**，不改 `unit_frame_matching.h/.cpp`、
  `unit_comparison.cpp`、`sequence_matching.cpp` 的产品行为。
- 已完整阅读根 `AGENTS.md`、[V2 README](../implementation-v2/README.md)、
  [priority-and-depth](../implementation-v2/priority-and-depth.md)，精读 work-items M01、
  design-addendum D03/D13 与 design-inventory 的 A03 行。
- 前置核对：G00 已交付（[A00-handoff G00 节](A00-handoff.md#G00五条核心主线核准)、
  [g00-design-map](g00-design-map.md)、台账 `ready_tasks` 含 M01），本轮不是以任务书
  设计当既有实现。
- 台账现状：A03 `state=design`、`claim=awaiting_handoff`，三个子任务 handoff 均指向
  本文；`file_reservations` 中 `unit_frame_matching.cpp`、`sequence_matching.cpp` 归
  A03，`unit_frame_matching.h` 归 A01（改动须先交接）；RS2 文件、`build_native.py`、
  公共头本轮只读。
- 本轮实际写入：本文 + `tests/test_frame_matching_field_audit.py`（新增匹配测试）+
  `a03-m01-build/`（隔离构建与验证产物，不是产品依赖）。**未修改任何产品源码。**

### 局部实施设计：实际函数、字段与数据流

| 层 | 实际入口（文件:行） | 输入 | 输出/字段 | 异常/取消 |
| --- | --- | --- | --- | --- |
| 运行装配 | `vnext/engine.py:86` `run_trace` → `native_execution.py::run_trace` | manifest、冻结 sources、`local_scopes`/`comparison_context` | `native-analysis-unit-request/1`、检查点、`analysis.json` | 取消沿 `run_control`；失败不发布 |
| 单元调度 | `native/analysis_unit.cpp:471` `plan_comparisons`；`:477` `complete_frame_comparisons` | `SourceSet`、`ScopePlan`、`EvidenceSet`、`range_input`、`config`、`budget` | `ComparisonPlan{contract,items,operation_inventory,evidence_requests,…}` | `check_cancelled` 抛 `runtime_error`，不转成未知 |
| 比较规划 | `native/unit_comparison.cpp:386` `plan_comparisons` | 同上 | `contract.frame_matching`、`contract.frame_matches`（`:411`/`:415`） | 预算非法→`invalid_argument` |
| 操作目录 | `unit_operations.cpp::build_operation_inventory`（由 `:409` 调用） | sources、scopes、evidence、`local_scopes` | `operation_frame_observations`、`operation_frame_inventory/1`、`frame_operation_keys` | 同名/歧义保留未匹配 |
| 帧对应规划 | `unit_frame_matching.cpp:277` `plan_frame_matches` | 上述 + `comparison_basis`（含 metric matched pairs、frame marker history） | `FrameMatchPlan{document,references,by_target_scope}` | 无 target jank→早退（`:287`）；每个被选目标/每个线程组匹配前 `check_cancelled`（`:178`/`:212`），无独立轮次预算 |
| 数值匹配 | `unit_frame_matching.cpp:169` `match_frame_population` | 紧凑 enriched frames（`_behavior_profile`、`_behavior_anchors`、`_event_anchors`、`_interaction_v2`、`_lifecycle_anchor`、`_animation_context`、`_semantic_events`） | `matches`、`candidates`、`unmatched_evidence`、`target_frame_count`、`baseline_frame_count`、`algorithm{dual_route_frame_correspondence/2,time_sigma_us,time_decay_us,minimum_similarity,population_model}` | 非数组 population→`invalid_argument`；`perfsage_ordered_pairs` 非 0→`runtime_error` |
| 保序配对 | `sequence_matching.cpp:70` `perfsage_ordered_pairs`（另 `:55` `perfsage_weighted_lcs`、`:9` `perfsage_operation_marker_weights`） | 逐目标分数矩阵、次要键、`minimum` | `(target_index, baseline_index)` 单调、一一对应 | 分配失败→`4`（调用方转 `runtime_error`） |
| 完成比较 | `unit_comparison.cpp:694` `complete_frame_comparisons` | `ComparisonPlan` + 实测 `EvidenceSet.additional(purpose=baseline_frame_reference)` | `finding.comparison.{frame_match,status,basis,paired_frames,measurement_status,baseline_observation_ids,state_delta_ns,function_deltas,resource_delta*,…}` | 缺实测→`measurement_status` 保持 unavailable/partial，不填 0 |
| 消费者 | `legacy_report_adapter.py:1454`（只取 unmatched 的 reason）、`frame_explanation_assets.py:88`（同上）、`history_snapshots.py:23`（marker_profiles）、`unit_population.cpp:1910→973`（多单元归并） | `comparison_contract.frame_matching`、findings | 报告字段、marker 历史、case 级文档 | 归并冲突→`runtime_error`/`invalid_argument` |

当前 `perfsage-vnext-frame-matching/1` 文档键（实测，10 个）：`schema`、`algorithm`、
`rows`、`counts`、`target_jank_frames`、`aligned_groups`、`all_target_janks_attempted`、
`limitations`、`baseline_references`、`marker_profiles`。

匹配行键（实测）：已配对 10 个 `{target_observation_id, baseline_observation_id,
status, score, quality, reasons, reason_summary, pair_difference, match_basis,
equivalent_baseline_frame_keys}`；未匹配仅 3 个 `{target_observation_id, status, reason}`。

`baseline_references` 身份/实测请求字段（实测 24 项）：`observation_id`、`metric_id`、
`metric_definition_id`、`metric_kind`(`jank_reference`)、`purpose`(`baseline_frame_reference`)、
`count`（目标丢帧帧数为 1，正常基线为 0）、`is_anomalous`、`analysis_depth`(`shallow`)、
`match_status`、`sample_id`、`frame_identity`、`start_ns`/`end_ns`、`thread_id`、
`source_id`、`side`、`top_function`、`operation_alignment{status,reason}`（无操作目录时
`unmatched/operation_catalog_empty`）、`scope{application,detector,platform,refresh_hz,
threshold_ms,do_frame_vsync_id,equivalent_refresh_periods,missed_refresh_opportunities}`。
检测阈值（`refresh_hz`/`threshold_ms`）在参考 scope 里而不在匹配文档；匹配自身的
`minimum_similarity`/`time_sigma_us`/`time_decay_us` 仍未发布。

版本：本文与测试未改变任何 schema/算法/指纹；`exact-operation-population/3`、
`dual_route_frame_correspondence/2`、`operation-frame-inventory/1`、
`baseline-frame-reference` 身份算法保持现状。

### 七类核对：现况、期望、真实缺陷与字段丢失位置

实测样本全部来自真实生产链（`create_run`→`analyze_run`→原生单元→`analysis.json`），
逐条对应 `tests/test_frame_matching_field_audit.py` 的用例。

| 类别 | 实际函数 | 当前结果（实测） | 期望（D03/D13） | 真实缺陷 | 字段丢失位置 |
| --- | --- | --- | --- | --- | --- |
| 事件锚点 | `enrich`（`_event_anchors`/`_behavior_anchors`/`_behavior_anchor_evidence`）→`paired_roots`→`segments`；`match_frame_population` | 有共同锚点：1 条 `baseline_normal`，`match_basis=behavior`，`reasons` 含“双侧局部共有点位：BusinessPaint”，`reason_summary=基于共同…点位`；无共同锚点：`unmatched` + `frame_matcher_no_reliable_pair` | 锚点参与配对并保留可核对引用 | 锚点只在**中文 reason 文本**里；`event_segment`（事件时间片序号）、`position_evidence`、`_behavior_anchor_evidence{name,start_ns,end_ns,relation}` 均未发布；`segments()` 的边界（名称/身份/双侧偏移/basis）整体不落盘 | `plan_frame_matches` 行白名单 `unit_frame_matching.cpp:357`（只拷 6 字段）、文档组装 `:360` |
| 操作 | `build_operation_inventory`、`operations.frame_operation_keys`、`groups[{app,identity}]`（`:308`）、`operation_alignment` | 同操作两侧：`operation_count=2`、`assigned_frames=2`、`unscoped=0`、`aligned_groups=1`，配对成功并带 1 条 baseline 引用；操作名不同（open vs close）：`aligned_groups=0`、`unmatched=1`、reason 仍是 `frame_matcher_no_reliable_pair` | 只有精确操作身份才跨 Trace 对应；不同操作不得强配 | 不同操作身份与“行为不可比”共用同一 reason，无法从结果区分“没有同操作基线”与“身份不足”；操作类型冲突原因（`ambiguous_operation` 等）只在 `operation_frame_observations`，不进入匹配行 | `unit_frame_matching.cpp:359`（未匹配行只写粗粒度 reason）；`unit_comparison.cpp:494-496` 的细原因未回写匹配文档 |
| 行为序列 | `prepare()`（`:76`）构造 `sequence`/`event_sequence`/`prior_frames`/`truncated`/`coverage`；`event_sequences`（`:141`）；相似度 `sequence_similarity`（`:52`） | 序列相似度参与 `score` 融合（reason 文本“时间及事件链融合”），但逐行 `similarity_components` 为空（未发布）；`marker_profiles` 只发布 `names` | 序列证据可核对、可拒绝 | 每个候选的 `components{main,render,sequence,event_sequence,position,time,…}`、`identity_score` 与截断/覆盖诊断全部丢弃；`marker_profiles` 丢 `_behavior_anchor_evidence` 与序列 token | `unit_frame_matching.cpp:357`（`similarity_components` 未拷）；`:343-346`（profile 只写 names）；`native_execution.py`/`history_snapshots.py` 只消费 names |
| 跨 Trace 同操作 | `groups` 分组 + `populate`（`:339`）的时钟归一（`aligned_clocks`、`wall_origin`、`offset_ns`） | 两份采集、同操作身份：`aligned_groups=1`、引用来自 baseline source；`clock_status=wall_clock_anchor_missing` 时按操作起点归一（trace 相对域） | 同操作跨 Trace 对应、不制造跨采集物理时间轴 | wall-clock 对齐分支（`offset_ns` 可用）本轮**未构造样本**：只有代码路径，无行为用例；跨来源同秒级物理配对无证据也不该有 | 无字段丢失；缺独立样本（归 G02） |
| 插入与缺帧 | `perfsage_ordered_pairs`、`indices` 选择、`positions()`（`:152`）位置路径 | 目标插入一个正常短帧：仍 1 条配对，`score` 0.8455 < 无插入 1.0，`unmatched=0`；目标 2 条丢帧、基线 1 条：1 配对 + 1 `unmatched`，基线引用不重复 | 插入短帧不改变正式配对；缺帧保留未匹配 | 插入帧本身不进入任何 field（既非 matched 也非 unmatched），无法从结果区分“插入”与“目标少帧”；未匹配行不带候选列表，无法判断是候选全被拒还是排序冲突 | `unit_frame_matching.cpp:189`（候选已算出）→`:359`（发布时丢弃）；`:360` 无 `unmatched_evidence` |
| 正常基线 | `detection_state`→`status=baseline_normal/baseline_jank`；`baseline_references` 身份（`count`、`is_anomalous`、`analysis_depth`）；`unit_comparison.cpp:502` `matching_baseline_scopes`；`:694` 完成后按 `frame_correspondence` 覆盖 cohort | 正常基线：`count=0`、`is_anomalous=false`、`analysis_depth=shallow`，目标 finding `paired/measured`，`state_delta_ns` 与 `function_deltas`（3 行）齐备；**目标无丢帧**（目标正常、基线 80 ms 丢帧）时：`target_jank_frames=0`、`rows=[]`、`baseline_references=[]`、`aligned_groups=0`，但 `operation_frame_inventory` 仍给出 `normal_frames`/`anomaly_frames` | H-A/C：正常样本计入分母；目标完全改善仍可展示 | 目标无丢帧时匹配文档为空且无原因字段，改善结论无法从匹配产物得出；`all_target_janks_attempted=true` 在“根本没有目标丢帧”时也恒真，语义偏宽；正常基线自己的 finding 无 `comparison` 对象（只作为 reference 身份） | `unit_frame_matching.cpp:287-293`（早退分支不写原因/基线引用）；`:357`（reference 只写身份，不写比较）；`unit_comparison.cpp:694-741`（只对 target item 写比较） |
| 歧义 | `ambiguous`（`:181`，要求两次 top 分与时间完全相等且目标非 render）；`alternatives`（`:185`，仅 `render||platform=="harmony"`）；`position_conflict`（`:185`） | 基线放两条**同行为**的正常帧：仍只报 1 条唯一配对，`equivalent_baseline_frame_keys=[]`、`quality=medium`、无“近似候选”reason | M-E：歧义必须保留并降低可信度，不能声称唯一对应 | AOSP 主线程重复基线不会进入 `equivalent_baseline_frame_keys`；`quality` 也不降为 `low` → 歧义被静默当成唯一对应 | `unit_frame_matching.cpp:181`（`ambiguous` 条件过严：仅完全相等 + 非 render）、`:185`（`alternatives` 仅 render/harmony） |

### 匹配算法缺口与“测量未接”的区分

**属于匹配/字段缺口（M02 范围）**

1. 未匹配行丢掉候选与细分原因：`match_frame_population` 已产出 `candidates[≤5]` 与
   `{baseline_population_empty,no_compatible_candidates,order_or_candidate_ambiguity,
   insufficient_identity_or_position_evidence}`，`plan_frame_matches` 只发布粗粒度 reason。
2. 每行丢失 `similarity_components`、`event_segment`、`position_evidence`、
   `position_conflict_baseline_frame_key`、`target_frame_key`/`baseline_frame_key`。
3. 文档级丢失 `algorithm{time_sigma_us,time_decay_us,minimum_similarity,population_model}`
   （含 `training_basis`、`supervised_pair_count`、`threshold_basis`），无法从结果判断
   阈值来源。
4. 歧义只覆盖 render/harmony；主线程重复候选不标注、不降 quality。
5. 目标无丢帧时早退不写原因、不写基线引用；`all_target_janks_attempted` 语义过宽。
6. 不同操作身份与行为不可比共用同一 reason，操作冲突原因只留在操作观测。

**属于测量/接线缺口（不是匹配算法，M03 或消费者负责）**

- 已配对的 `state_delta_ns`、`function_deltas`、`resource_delta*`、
  `measurement_status/coverage`、`target_states_ns`、`unknown_ns` 已由
  `complete_frame_comparisons` 实测写入（本轮实测确认，非缺口）。
- `pair_difference` 只是 marker 级 `presence/count/duration_ms/delta_ms`（main/render），
  **没有** Running/Runnable/等待/工作次数/单位成本；D13、M03 要在既有 `comparison`
  上补工作分解，不能把它当成已完成。
- 正常基线自身的 finding 不带 `comparison`，其测量只在 `baseline_references` 身份里；
  需要按观测逐项展示工作量时由 M03/H01 决定呈现位置。
- `merge_frame_contracts`（`vnext/frame_comparison_scope.py:19`）只被单元测试调用，
  **生产未接线**；生产多单元归并走 C++ `unit_population.cpp:973`
  `merge_unit_frame_contracts`，该函数只从**第一份** unit 的 `frame_matching` 对象取
  文档级字段，仅比较 `schema`/`algorithm` 是否一致，然后覆盖 rows/counts/
  `target_jank_frames`/`all_target_janks_attempted`/`aligned_groups`/`limitations`/
  `baseline_references`/`marker_profiles`。任何 M02 新增的文档级字段都不会被归并或冲突
  检测到（属 A03 的 M02 与 A01/A02 的归并边界，须单列）。
- 报告当前只用 `rows[status=="unmatched"].reason`（`legacy_report_adapter.py:1454`、
  `frame_explanation_assets.py:88`）；匹配的 basis/quality/reasons/score/pair_difference
  未进入报告，属 A07（P01）。

### 正反例（`tests/test_frame_matching_field_audit.py`，13 项）

| 用例 | 类别 | 性质 |
| --- | --- | --- |
| `test_shared_event_anchor_matches_and_publishes_the_reviewable_fields` | 事件锚点/正常基线 | 正例：配对、basis、quality、reason、reference `count=0/is_anomalous=false/shallow`、finding `paired/measured` |
| `test_absent_shared_anchor_yields_unmatched_without_fabricated_pairing` | 事件锚点 | 反例：无共同锚点→`unmatched`+`frame_matcher_no_reliable_pair`，不产生 `frame_matches` 与引用 |
| `test_inserted_target_frame_keeps_pairing_and_lowers_identity_score` | 插入 | 正例：插入正常短帧仍配对，score 下降；`target_jank_frames` 仍为 1 |
| `test_extra_target_jank_that_cannot_be_paired_stays_unmatched` | 缺帧 | 正例：2 目标 1 基线→1 配对 + 1 未匹配，基线不重复 |
| `test_pairing_cardinality_never_exceeds_the_baseline_population` | 保序基数 | 正例：配对 ≤ min(目标丢帧, 基线帧) 且基线身份唯一 |
| `test_same_operation_across_two_captures_pairs_by_business_identity` | 跨 Trace 同操作 | 正例：`operation_count=2`、`unscoped=0`、`aligned_groups=1`、引用来自 baseline source |
| `test_different_operation_identity_never_pairs_across_captures` | 跨 Trace 同操作 | 反例：操作名不同→`aligned_groups=0`、`unmatched`、无引用 |
| `test_normal_target_has_no_correspondence_rows_even_with_a_jank_baseline` | 正常基线/改善 | 现状记录：目标无丢帧→空文档，但操作人口仍记录 normal/anomaly |
| `test_ambiguous_duplicate_baseline_frames_are_not_flagged_today` | 歧义 | 反例（现状缺陷）：主线程重复基线未被标注、quality 仍 medium |
| `test_score_is_a_similarity_not_an_accuracy_claim` | score 语义 | `score` 不在文档级、reason 明示“非准确率”、无 accuracy/precision 键 |
| `test_current_document_drops_computed_matching_fields` | 字段丢失清单 | 文档 10 键、行 10 键、profile 4 键的显式清单；6 个文档级/6 个行级字段缺失断言 |
| `test_unmatched_rows_drop_the_candidate_evidence` | 字段丢失清单 | 未匹配行仅 3 键，候选列表未持久化 |
| `test_ordered_pair_kernel_is_one_to_one_monotone_and_gated` | 保序配对内核 | 正反例：对角配对、交叉矩阵只得 1 条、3→1 不复用、`minimum` 门禁、`-inf` 不可用、次要键决胜 |

独立标注的匹配样例仍归验真（G02/A16），本文件的样本只是开发用例，不冒充独立验收，
也不以“只优化开发例”代替真实样本。

### M02 实施列表（按此顺序，逐条可独立验证）

1. **补未匹配证据（不加配对）**：在匹配文档追加 `unmatched_evidence`（有界 ≤5 候选，
   含 `baseline_frame_key`/`score`/`components`/`sub_reason`），保留现有
   `rows[].reason` 与配对基数不变；细原因用稳定枚举（`baseline_population_empty`、
   `no_compatible_candidates`、`order_or_candidate_ambiguity`、
   `insufficient_identity_or_position_evidence`、`target_frame_not_located`、
   `baseline_capture_not_covered`、`no_same_operation_baseline`）。
2. **补每行证据**：已配对行追加 `target_frame_key`、`baseline_frame_key`、
   `similarity_components`、`event_segment`、`segment_basis`、`position_evidence`、
   `position_conflict_baseline_frame_key`（全部为追加字段，不改旧键语义）。
3. **补算法来源**：文档追加 `algorithm_detail{name,time_sigma_us,time_decay_us,
   minimum_similarity,population_model}`，值直接取 `match_frame_population` 返回值，
   不新增计算。
4. **歧义闭合**：把 `alternatives` 从 render/harmony 扩到全部有效近似候选（同分或
   |Δscore|≤.03），命中时 `quality=low` 并保留现有 reason 语义；不得因歧义新增配对。
5. **改善可见**：`!has_target_jank` 早退时写入 `empty_correspondence_reason`
   （如 `no_target_jank_frames`）与可选 `baseline_population`（帧计数，不含引用查询），
   `all_target_janks_attempted` 只在确有目标丢帧时为 true（语义修正须在契约中说明）。
6. **归并一致**：`merge_unit_frame_contracts` 对新文档级字段做“每 unit 一致或冲突报错”
   （或明确声明 first-unit-wins 并记录），`baseline_references` 去重保持现有
   `observation_id` 语义；`unit_frame_matching.h` 变更（若需）先向 A01 提精确补丁。
7. **测试更新**：把 `test_current_document_drops_computed_matching_fields`、
   `test_unmatched_rows_drop_the_candidate_evidence`、
   `test_ambiguous_duplicate_baseline_frames_are_not_flagged_today`、
   `test_normal_target_has_no_correspondence_rows_even_with_a_jank_baseline`
   从“现状记录”改为“新契约正反例”；新增交叉矩阵/操作冲突 reason 的独立样例。
8. **不变量**：正式保序配对基数、`perfsage_ordered_pairs` 一一单调、`score` 非准确率、
   跨采集不制造物理时间轴、缺少基线不填 0、`causal_claim=false` 全部保持；改变配对
   基数或语义须单列业务修订并另做对照。

### 实际检查与收据（2026-10-18，本机）

构建（隔离候选，不替换默认库；正式入口 `scripts/build_vnext_native.py`）：

```powershell
python scripts/build_vnext_native.py --incremental `
  --output a03-m01-build\perfsage-m01.dll --cache-dir a03-m01-build\native-objects --jobs 8
```

- `-std=c++17 -O3 -Wall -Wextra -Werror -shared`，67 个生产 TU + 全部 native 头由
  `source_snapshot` 冻结；本次 `cache_hits=67, compiled=0`，用时 79.4 s。
- 产物 `a03-m01-build/perfsage-m01.dll`，SHA256
  `99aac6a7711a79e8874a8b07d8a730211aa985eaf881f5352e66275f6c6b3678`，131 项源/头摘要
  记录在 `perfsage-m01.dll.build.json`；构建后重算 `changed=[]`（该库与当前工作树一致）。
- `a03-m01-build/` 其余内容均为验证用、不进产品链：`native-objects/`（对象缓存，便于
  M02/G01 增量复用，约 53 MB）、`explore.py`/`probe_comparison.py`（八场景与比较信封
  复现脚本）、`observed.json`（八场景实测文档，含完整 rows/reasons/findings）、
  `diag_link.py`/`patch_diag.py`（对象级二分与诊断拷贝脚本，诊断 DLL 已删除以免与
  候选库混淆）。另有少数由受限权限创建的临时子目录（`pytest-temp/`、`tmp-probe/`、
  `scratch/` 残片，共 <1 MB）本进程无删除权限，需由用户或 A01 清理。

行为检查（同一候选库，`PERFSAGE_NATIVE_LIBRARY` 指向该 DLL）：

```powershell
$env:PYTHONPATH='<repo>\rs2-agent2-build\psutil-local;<repo>\src;<repo>\tests'
$env:PERFSAGE_NATIVE_LIBRARY='<repo>\a03-m01-build\perfsage-m01.dll'
$env:PERFSAGE_FRAME_MARKER_STATS='<repo>\a03-m01-build\scratch\marker-stats.sqlite'
$env:PYTHONDONTWRITEBYTECODE='1'
python -m pytest tests/test_frame_matching_field_audit.py -q -p no:cacheprovider
```

- 新增 `tests/test_frame_matching_field_audit.py`（SHA256
  `348994946407ac0955a54aefeacb599927b6e149ebb1b538cb422fcc369e0fdb`）：**13 passed**，
  两次独立运行（41.4 s / 34.4 s）结果一致；`observed.json`（八场景实测文档，SHA256
  `d7e60a201fed2249cc12280327fadd98c77ff95f05b672eba95be86b478fc2e3`）保存原始 rows/
  reasons/findings。
- 既有匹配相关用例：`tests/test_native_frame_matching_parity.py`（5 passed）、
  `tests/test_native_operation_binding.py`（13 passed）、
  `tests/test_operation_frame_matching.py`（3 passed），合计 **21 passed**。
  同批次 **1 failed**：`test_operation_frame_matching.py::test_engine_uses_native_matching_for_a_scoped_operation`
  在本机因 `jinja2 2.11` 无 `pass_eval_context`（`reporting.py:108`）在报告渲染阶段失败，
  与本轮改动无关；匹配计算在该失败点之前已完成。
- 环境说明（都是本机限制，不是产品修改）：
  - 全局 `python 3.8 + pytest 5.4.3` 跑 pytest（`runtime/venv` 的 pytest 9 会用 0700
    权限建临时目录，本工作区沙箱写不进去）；
  - `create_run` 需要 `psutil`，本机 Anaconda `psutil` 混装损坏，沿用既有隔离安装
    `rs2-agent2-build/psutil-local`（6.1.1），未改全局环境；
  - `tests/__pycache__` 与 `outputs/`、`build/` 对本进程只读，故 `PYTHONDONTWRITEBYTECODE=1`
    并把构建/验证产物放 `a03-m01-build/`；
  - `record_marker_profiles` 需可写 marker 统计库，用 `PERFSAGE_FRAME_MARKER_STATS`
    指向隔离文件，保证每个用例从空历史开始（也与生产“无历史”路径一致）。
- 开工时的中间态：03:5x 的 `native/unit_sources.cpp` 中间版本使**所有**文本来
  `bad variant access`（`sources[].error`），经对象级二分确认只由该文件中间版本触发；
  新版重建后消失，未在最终候选上复现。此事只作为“构建必须绑定稳定源码代次”的
  证据交 A01，不是本轮引入的缺陷，也未修改该文件。

### 剩余项 / 等待项

- **G01（A01）** 仍需给出正式构建基线与 smoke；本轮候选是本机隔离验证库，不替代
  集中构建。
- **M02** 的 8 条实施列表需在 G01 之后开展；`unit_frame_matching.h` 归 A01，任何头
  文件签名变化先提补丁。
- **G02（A16）** 独立匹配样例（含 wall-clock 对齐的跨 Trace、render/harmony 歧义候选、
  `baseline_capture_not_covered` 捕获缺口）尚未提供；本轮样本只是开发用例。
- 本轮**未跑**真实 Trace、未验证用户业务效果、未打开报告、未发布、未修改业务应用、
  未替换默认 DLL；本轮未改动任何产品源码（`unit_frame_matching.*`、
  `unit_comparison.*`、`sequence_matching.cpp` 均为只读核对）。
- 与 M03 的边界：`pair_difference` 的 marker 级差异不等于工作分解；`state_delta_ns`/
  `function_deltas`/`resource_delta*` 已实测可用，但工作次数/单位成本/Running–等待结构
  仍由 M03 在既有 `comparison` 上补。

### M01 修订 1：RG8 返修 RP31.P04 / RP32.F02（2026-10-18）

来源：[RG8 审查](../../agent-tasks/implementation-v2/research-reviews/RG8.md) 与
[RG8.json](../../agent-tasks/implementation-v2/research-reviews/RG8.json)。两项均为
`decision=revise`、`owner=A03`、`accepted_scope=null`：**尚未准入新归属/触发规则**。
本轮只改 A03 自己的边界说明与匹配测试，不加算法、不加头文件/注册、不改
`unit_frame_matching.*`、`unit_comparison.*`、`aosp_markers.h` 的产品行为，不恢复暂停的
R14，也不让既有匹配/丢帧/启动能力等待响应链研究。未重录任何冻结基线。

#### 当前实现事实（工作树核对，含已在途的 M02 审计字段）

| 主题 | 实际位置 | 现状 |
| --- | --- | --- |
| 生命周期事件提取 | `unit_frame_matching.cpp::annotate_events`（`^Activity(Start\|Resume\|Pause\|Pasue\|Stop)$`、`bindApplication`、`ACTION_*`、`publishMotionEvent` 子串） | 事件只带 `kind/timestamp/meaning`，**没有 Activity/window 实例 token**；`Stop` 不触发任何排除 |
| 生命周期作为特征 | `phase_compatible`（仅要求两侧 `_lifecycle_anchor` 首元素相等）、`similarity()` 的 `lifecycle` 加权、`segments()` 仅把 `resume` 当语义边界 | 名称只参与兼容与权重；不改变操作窗口、人口或授权范围 |
| 同点歧义 | `annotate_events` 的 `lifecycle_duplicates` / `input_duplicates` → 只在时间戳唯一时建立 `_lifecycle_anchor`/`_interaction_v2` | 重复时间戳→无锚点（不任选实例）；但**无实例身份**，多窗口下只能保持未知 |
| 输入锚点 | `_interaction_v2 = {anchor:{kind,ordinal}, offset_us, frame_gap}`，取帧前最后一个输入（`t<stamp`，无最大距离）；`interaction_compatible` 以 anchor 相等为**硬门**（gesture 例外） | ordinal 是"该 kind 在本 Trace 的采集序号"；采集缺一条输入即移动序号，可能导致误拒 |
| 输入三源 | ① 同步 `ACTION_*`/marker；② InputDispatcher `publishMotionEvent(...inputChannel 含应用名)`（弱子串）；③ provider `event_start_time_us` | 三源被合成为同一 `kind/ordinal` 流；**同步 deliver 边界、异步 `finishInputEvent`、显式 operation trigger 未分别表示** |
| 时钟域 | `annotate_events` 用 `event_start_time_us - origin`（origin 为 trace µs）；无 uptime→trace 映射 | provider 事件被当作 trace 域使用；越界值因 `t<stamp` fail-closed，但**没有域校验/换算**，`eventTimeNanos`(uptime) 不能直接减 |
| 授权边界 | `unit_operations.cpp::build_operation_inventory` + `plan_comparisons` 的 operation 分组；`local_scopes` 显式窗口 | 帧是否进入匹配由 plan scopes/操作身份决定；生命周期名不是授权条件 |

#### RP31.P04 结论（不接受"Stop 之后一律排除"）

- 固定原文 ActivityThread.java:5962–6078 只是对**指定 `ActivityClientRecord`** stop，并单独
  `updateVisibility`；之后仍执行 `QueuedWork.waitToFinish`。因此"一个 Activity Stop"不能
  证明同进程其他窗口、转场在途帧、已提交 Buffer 呈现或必要清理工作不属于已授权操作。
- 准入边界：**授权范围只来自显式操作 scope/目录**；生命周期名只能作为既有匹配特征
  （`phase_compatible`/`lifecycle` 权重/`resume` 段边界），不得据此重写窗口或排除人口。
  `Pause` 不等于不可见；缺可见性/窗口事实时保持**未知**，不排除也不强行归属。
- 反例与实测（`tests/test_frame_matching_rg8_boundary.py`）：
  `test_activity_stop_does_not_exclude_later_authorized_frames`（Stop 前后两条丢帧都仍是候选、
  均配对、无 `excluded` 状态）、`test_activity_pause_alone_does_not_make_frames_ineligible`、
  `test_duplicate_lifecycle_timestamp_keeps_frames_without_a_unique_anchor`（同毫秒双 Resume
  →无锚点但帧仍可匹配）、`test_stopped_activity_does_not_rewrite_the_operation_window`
  （操作窗口覆盖 Stop 后帧；文档不出现 `activity_instance`/`window_token` 等臆造身份）。
- 仍缺事实（交 R00/A10/A11，不在本轮补）：Activity/window/target 实例身份、可见性
  （`updateVisibility` 类）与 consumer/目标；`matching_audit` 目前亦不发布这些维度。

#### RP32.F02 结论（唯一同步 mark 不证明触发）

- 可复用：`aosp_markers.h::input_delivery` 的名字合法性；同步 dispatch 的 trace 边界与
  `eventTimeNanos` 的独立时钟域必须分开投影。
- 不准入：不用时间唯一性、应用名子串、同进程或 `id` 单独证明 `operation trigger` 或
  `input→frame`；不把同步 span 结束当异步输入完成或可见。当前实现两处仍按"锚点相等"
  硬性判定（兼容门与相似度门），这是**特征复用**，不是触发结论；`_interaction_v2` 只
  出现在匹配评分/兼容中，**不产出 trigger/input_event_id/observed 触发字段**。
- 反例与实测：`test_single_sync_input_mark_does_not_become_a_trigger_claim`（有共同
  同步 mark → 仅"交互"相似度与"非准确率"文本，无 trigger 字段）、
  `test_missing_input_capture_does_not_reject_or_invent_a_trigger`（一侧无输入→不拒也不造）、
  `test_input_after_the_frame_is_never_attached`（帧后 mark 不挂锚点）、
  `test_input_ordinal_mismatch_rejects_an_otherwise_identical_frame_today` 与
  `test_two_inputs_before_one_frame_keep_only_the_last`（**记录现状缺陷**：采集少一条输入
  会移动 ordinal 并误拒；一帧只吸收最后一个输入，多输入合帧未表示）、
  `test_provider_event_time_is_used_only_in_the_trace_domain`（uptime 量级值不参与、
  无隐式换算；无域校验仍为缺口）。
- 更正作者对 InputEventAssigner.java:31–42 的误读（研究结论，不在本包改算法）：
  DOWN→VSYNC1→MOVE1→MOVE2→VSYNC2 中 **VSYNC2 归 MOVE2**；只有第二序列（首 vsync 之前的
  MOVE1/MOVE2）不归任何帧。`ViewRootImpl` 同步 deliver 与异步 `finishInputEvent` 是不同
  完成边界，须分别记录（同步 span 结束 ≠ 异步输入完成 ≠ 可见反馈）。
- 仍缺事实：输入→operation→target 真实关系与**捕获覆盖**、`FrameInfo INPUT_EVENT_ID`
  实际导出、MONOTONIC→trace 可信映射；未提供时不换算、不声明触发。

#### 与 A11 的对齐请求（RP32.F01，U-RESPONSE）

- 需要 A11 给出 canonical scope revision：引用必须绑定**已授权操作目录/测量修订**与
  manifest/source 摘要、恢复绑定；`source_id+operation_id` 同字符串在目录修订后仍相同，
  仅凭它查当前 inventory 可能静默换窗（例如同 source 内 operation key 相同、目录把
  20–40 修订为 60–100）。
- A03 侧消费点：`plan_comparisons`→`build_operation_inventory`→matching 的 operation
  分组；对齐前保持现状（trace 相对域 + 显式 `local_scopes`），**不新增字段、不改默认
  指纹**；`operation_id` 不得被当作 scope revision。实现归属：A11 主合同，A13 准入、
  A02 保存、A07 报告、A01 公共头。

#### 实际检查（同一候选库，真实合成输入→正式原生路径）

- 构建（当前工作树，含 M02 审计字段）：`scripts/build_vnext_native.py --incremental
  --output a03-m01-build\perfsage-rg8.dll`，`-std=c++17 -O3 -Wall -Wextra -Werror -shared`，
  32 缓存命中/37 编译，555.6 s；产物 SHA256
  `118c95188ba37a7f7a49d4d187b0e23ebb5710aa17325afc8add15850ceb4b33`，构建后重算
  `changed=[]`（库与当前树一致）。
- 新增 `tests/test_frame_matching_rg8_boundary.py`（12 项，SHA256 前缀
  `cbf4d6e48583f552`）：**12 passed**；与 M02 会话的
  `tests/test_frame_matching_field_audit.py`（13 项）同批运行 **25 passed**。
- 历史观察（供 A01 参考，不是缺陷）：先用 M01 时期的旧库跑 M02 新增的 5 个审计用例时因
  旧库不含 `matching_audit` 而失败；按当前树重建后全部通过。验证必须绑定当前构建，
  旧库不得用于结论。
- 环境（同 M01）：全局 python 3.8 + pytest 5.4.3；`psutil` 用隔离安装；marker 统计库用
  `PERFSAGE_FRAME_MARKER_STATS` 指到隔离文件；`PYTHONDONTWRITEBYTECODE=1`；HTML 渲染被
  jinja2 2.11 阻塞故跳过（匹配在其之前完成）。
- **预算/取消**：`test_parser_budget_exhaustion_never_fabricates_correspondence`
  （`max_events_per_trace=3`→source `budget_exhausted`、无 rows/references）与
  `test_cancelled_request_produces_no_partial_matching_document`
  （`native_unit.execute(cancelled=True)`→`NativeUnitCancelled`、不产生分析文档）均通过。

#### 剩余项（明确不做，等待新事实或契约）

- 不实现：Stop 排除规则、trigger/触发归属规则、输入实例身份与捕获覆盖、
  Activity/window 实例与可见性、uptime↔trace 映射、FrameInfo INPUT_EVENT_ID 消费、
  同步/异步完成边界三分。它们需要新 producer 或 U-RESPONSE 契约修订，交 R00/A11/M02。
- 未跑真实 Trace、未验证业务效果、未打开报告/发布、未替换默认 DLL、未改冻结基线；
  产品 C++ 本轮零改动（`unit_frame_matching.cpp` 等仅只读核对）。


## M02 — final staged implementation / source freeze handoff (2026-10-18)

状态：**ready_for_A01_apply=true，production_applied=false，native_full_path_accepted=false**。
本节更新前述“M02 待开始”的历史状态；M01 原 13-pass/22-subset 观察与 observed.json 保留。
只做 M02，不接 M03，不修改生产 C++、公共头、A04 文件或旧测试；公共改动均为待领航核准的精确暂存补丁。

### 唯一应用包与设计

- `outputs/sprint-20261018-a03/m02/final/manifest.json`，SHA256
  `bf0a5f1f682fc4144a049dfa7e946b0308fb5165025ddf882a532abdbdebf88a`。
  精确生产 preimage（含原始字节及 LF 规范化值）、应用文件/补丁 SHA、组合次序、依赖与等待项均在此。
- 局部设计：`outputs/sprint-20261018-a03/m02/design.json`（v2）；
  预算：同目录 `capacity-design.json`；实际复制树：`final/live-copies.md`。
- 仅应用 manifest.files 枚举的六个文件：A03 私有 `native/unit_frame_matching.cpp`；
  A01 合入的 `unit_frame_matching.h`、`analysis_unit_contract.h`、`analysis_unit.cpp`、
  `unit_population.cpp`；A04 所有权保留的 `unit_comparison.cpp` 一行 reservation 传播。
  `final/native` 中其他头仅为语法检查依赖影子，**不得整目录覆盖生产**。
- `final/native/analysis_unit_contract.h` 已组合 A10 的公共类型、WorkIdentityView 与 reduce 默认参数，
  再加 A03 ComparisonPlan 字段；`unit_population.cpp` 已组合 A10 空 U02 摘要清除补丁。
  不得再次重复应用 A10 同一公共补丁。A10 私有 consumer 仍按其独立 final manifest 应用，
  SHA `7200bfdd13e44f7c39f4516a903fe570ae089e8e221a1180f34f1fcf61982702`。
- `staged/`、`adapter/` 的首版逻辑 JSON 计量方案已否决；`staged-v2/`、`adapter-v2/` 等是重建中间资料。
  **最终只选 final manifest，不混用旧 attempt**。历史失败日志保留，未伪装成通过。

### 实现与输出边界

1. 既有单调一一配对、score、阈值、原始 coarse reason、操作/序列准入和 reference query 预算不变；
   `sequence_matching.cpp` 没有已定位数值缺陷，因此未复制算法或改其数值规则。
2. 复用已有 prepared/profile/anchor/segment/query 结果，补齐实际逐 group `algorithm_detail`、
   原 source+side/tid/source_call/int64 ns 引用、真实 method/sequence coverage/position evidence。
   没有新增逐帧全源查询或全量两两评分。
3. unmatched 留旧 reason；附加细分拒绝与实际候选<=5、全数/省略数/截断，不将候选变成多对多正式配对。
   锚点<=8；分组、来源和拒绝各<=1024，字节额度优先；省略保留 unknown，未伪造完整验证。
4. 保留原 render/OH alternatives loop 的**完整旧列表与原 reason**（final 检查原 loop 字节片段相同）。
   新的 admitted 近候选列表用独立 `near_candidate_frame_keys`，只在单元权威审计中，<=5 并给 omissions。
   唯一有意业务纠错为完整 admitted 扫描发现多近候选后 `quality=low`；与 audit 是否准入无关，
   不追加主线程业务 reason，不改 formal pair/score/count。
5. 库存来自实际平台/故障识别准入后的 `frame_inventory.source_counts`，未知/无事实不填 normal=0。
   不读取两入口含义模糊的 operation_frame_observations.mode 作为平台准入依据。
   零目标异常明确 no_target_jank_frames，旧 all_target_janks_attempted 空集语义保留；
   mechanism_check_complete/capture_complete/mechanism_examined 仍 unknown。
6. 完整新增 audit 只在单元 `comparison_contract.frame_matching.rows/matching_audit` 权威保存；
   by_target_scope、ComparisonItem、finding/frame_matches 保留旧业务行，按 target_observation_id 查详情。
   group/source 引用限定在实际 request.unit_identity 命名空间；group 省略时引用 null，不造空可解析标识。
7. global collector 借用验证后的输入与原始资产引用，先预计费再分配；替换两处既有 business/contract clone，
   排除新增完整 audit。global 只保留真实 unit asset path/SHA/unit + section，inline/无持久引用记 unavailable。
   不继承 first-unit audit，不复制各 unit 全量 audit，不读取/合计用户或 saved JSON 自报 reservation。
8. `EvidenceMemoryReservation{derived_bytes,string_bytes}` 从 FrameMatchPlan→ComparisonPlan→WorkIdentityView；
   global `matching_audit.prepaid` 在 `reduce_work_evidence` 前传入。M02 <=512KiB/64KiB **扣自**共同
   8MiB/256KiB，并非叠加。新字段分配前借用计量：私有小字段4份、权威文档保守6份、global小引用4份；
   字符串和转义 wire 临时容量一并预付，最终没有16倍分支。旧事实/数值矩阵/正式业务行/旧 loader输入驻留
   仍属原有职责，此额度不冒称总RSS上限。

### 真实调用位置 / 持久引用 / 版本

`native_unit.execute -> execute_unit -> plan_scopes -> plan_comparisons -> plan_frame_matches ->
match_frame_population_impl -> perfsage_ordered_pairs`。公共 adapter 接线精确到上述函数及
`execute_unit` 的 work_identities.prior_reservation。

持久资产生产方是 `src/perfsage/vnext/native_checkpoints.py::_save_outcome`：保存全 outcome
到 unit_identity.json，返回 native-analysis-unit-reference/1 的真实 path/SHA/unit；
`reduce_receipts` 在既有重复冲突校验后借用该引用。实际 section 为
`/analysis/comparison_contract/frame_matching`。receipt.payload 没有伪造 analysis 副本。
请求/result/receipt/ABI/解析缓存版本不变；新增审计 revision 为 frame-matching-audit/1，
候选实现 SHA 绑定新行为，旧资产不虚假回填。

### 已实际检查（不是完整原生验收）

- `runtime/venv/Scripts/python.exe outputs/sprint-20261018-a03/m02/check_final.py`：
  4 个最终 TU 以 C++17/O3/Wall/Wextra/Werror 实际严格语法检查通过；生产 preimages unchanged。
  详细命令/源码 SHA/日志在 `final/checks/syntax.json`。没有生成或替换产品 DLL。
- `check_prepaid_budget.py`：提取当前实际预计费 C++，独立编译并执行 **6组**断言通过：
  多副本、长字符串拒绝、溢出、字符串/内存独立耗尽、4000来源注释截断，unknown不变normal。
  4000元数据探针保留8，省略3992；derived154144/string16400，normal与mechanism均null。
- `check_global_budget.py`：提取当前真实 collector C++，独立编译执行 **6组**断言通过：
  legacy零值、inline无资产、身份不符、超长路径、真实引用、4000次容量探针。
  保留31、省略3969，derived517856/string37580；探针loop1541us，**不是端到端或4000Trace实测**。
  首次测试表达式因 Value variant 无全类型operator==编译失败，修正测试比较方式后通过，原日志留存。
- 新独占 `tests/test_native_frame_matching_m02.py` **17项 collect-only 通过，尚未执行**；
  所有行为测试使用 raw ftrace→native unit，显式新候选及构建侧车源码SHA校验，禁止旧库冒充。
  覆盖插入/缺失、歧义/拒绝、正常反例、错误操作、跨Trace同操作、预算、双manifest形态、
  保存与删raw后reduce恢复、host预取消（不声称由此验证了运行中原生取消）。
- 旧 M01 已知缺口断言的窄适配只暂存在 `m01-test-adapter.patch`，不直接修改旧测试。
  通过真实持久资产引用检查完整新字段，原 global业务row keys、pair/score/order/threshold断言保留；
  四类缺口状态改为新实际契约/quality检查，原 observed.json 与历史13-pass收据不变。

### 未完成 / 等待与责任

- **领航**核准 final manifest / 源码解除冻结；**A01** CAS 统一应用 producer+consumer，
  不重复公共头/空摘要补丁，集中构建新候选。
- **A03/A01** 在新候选真实执行作者17项及M01窄适配，核对旧pair/score/count/阈值、
  完整旧 render/OH 列表和 reason，以及相关匹配端到端耗时/内存；当前 strict syntax/小exe 不能代替这些。
- **A16** 独立核验实际原生路径与未知/正常/歧义边界；真实业务效果由用户验证。
- 不构建新库、不写生产、不部署、不重启、不碰 H01/RS2/P5/P6 在途内容。


### M02 首次真实原生失败复核与窄返工（2026-10-18）

- 正式新候选：`outputs/sprint-20261018-a01/m02-budget-integration/candidate/perfsage-m02-budget.dll`，
  SHA `6c1ab84ff915f1c3957cbb69c57e6f32d85f03256f6614b80aa390fd37f7f6c9`。
  集中首轮 XML 实际为 **132 tests /10 failed /122 passed /0 errors /0 skipped**，本任务只认领
  其中 M02/M01 的9项；V01另一项不接管。
- 首轮 log/XML/JSON 原件与SHA完整留在 `outputs/sprint-20261018-a03/m02/first-native-failures/`。
  `classification.md/json` 逐项登记实际raw request/outcome/matching与修订依据。
  **未发现本轮需要修改数值C++的证据**，不以放宽阈值、修改模板权重或更新冻结结果修测试。
- 九项分类：8项为夹具/断言前提错误（valid不等于admitted、0.4秒外无compatible候选、1.5秒远候选
  并非near、9个远公共模板不建立pair、数字后缀归并、人口>=8共同模板IDF归零，以及对应2项M01重复
  前提）；1项为测试把扁平 `native_unit.reduce` 返回体误当带analysis的execute outcome。
  原相似度、准入、配对及拒绝规则均保持。
- 原坏夹具保留为明确负例，没有删掉覆盖项；补实际raw正例：
  - distinct normal控制+微小真实时长差：2或9个admitted near，low、1正式pair，9候选只发5/省略4；
  - 7个相同业务baseline各配正常控制：14个valid候选，top7真实同score/time，拒绝pair，发5/省略9；
  - 20个语义不同点位：eligible20/refs8/omitted12；原数字后缀夹具仍只2模板；
  - 同操作2目标/1基线：1pair+1unmatched，后者确有admitted候选，reason为order_or_candidate_ambiguity；
  - 原M01 1.5秒夹具仍medium/1near，另加实际近候选engine正例；原pair/score/order/threshold函数未改。
- **独占staged两测试文件实际通过36 passed /0 failed /0 errors /0 skipped，42.79秒**。
  日志/XML/命令/候选SHA见 `staged-check-1.log/xml/json`；新author fixture在执行前后实际校验候选
  及全部侧车源码SHA。包括保存两个unit、真实全局资产引用、删除自建raw后reduce重放。
  这是开发者局部验证，不替代A01集中回归与A16独立验收。
- 最终返工包：`outputs/sprint-20261018-a03/m02/first-native-failures/final-manifest.json`，SHA
  `7328dded985279117f23e5cd50f0802edf85d1f9931c29c6a21809b93419e9fb`。
  只含两个测试文件的精确CAS前像/后像/补丁；**没有原生源码补丁，本轮不需重建DLL**。
  `final-guard.json` 核实生产native、生产测试、首轮集中原件在本子任务期间均未改；其余测试函数AST不变。
- 生产tests尚未直接写；由领航核准后A01统一应用这两个staged文件并集中复验（包含另属A02的V01），
  随后A16独立验收。没有改A16测试、V01或台账，没有更新原冻结输出/历史observed.json，未重启服务。

## M03：匹配驱动双侧基础测量与工作差异（2026-10-18，暂存交付）

- **交付状态**：计算实现已写完并暂存，`ready_for_A01_apply=true`；没有直接写生产源码、生产测试、默认库或服务，**不表示 M03 原生端到端已验收**。
  根目录 AGENTS、D03/D13、M02/N01 实际产物及原台账已核；不重复实现匹配，不恢复旧 Python 求解或在线 LLM 根因路径。
- **唯一最终清单**：`outputs/sprint-20261018-a03/m03/final/manifest.json`，SHA
  `b23474c888b998d57ea03395d16f96157ade516fef10f9a9e31a066cd1d78600`。
  其中包含精确原像/后像、实际补丁、测试与检查收据。前面的 design/probe 尝试不应混合应用。
- **计算文件与实际入口**：`native/unit_comparison.cpp` 的既有全部函数字节前缀保持，仅增加
  `unit_investigation.h` include，并追加 `operation_analysis::measure_comparison_population`、有界辅助测量/投影以及
  `reduce_comparison_measurements`。生产原像 `1fce74c715bf160db3692c6cab8dbef71ab88260b0156929aeca91e44eb0ca3d`，
  暂存后像 `59cd136c05b9717783220a76494a4fd359c3ef2334bd8ceaad300650aedb7387`。
  未修改 `unit_frame_matching.cpp` 算法、正式保序一一基数、旧 score/reason/quality/阈值、首根因或已有计数。
- **共享最小增量**：领航核准内部 `FrameDirectoryRow` 尾部 `uint8_t frame_platform`（0未知/1AOSP/2鸿蒙），
  `unit_scopes.cpp::collect_frames` 仅在原 push 保留已算出的 kind，无新 regex 或第二套识别规则。
  生产原像 `8e5994ca1ceff95371b124f0320410a8876ae5409fc29e2c10933a01b2d12607`，
  单点暂存后像 `3421937672776b6cc9fb7b3b0f18b3a33044f7fc4d20943e9208e29be53fbcf9`。
  由 **A01 唯一 CAS** 公共头/该 producer；内部目录布局 64→72B/行，额外 8B/帧明确列账，非事实持久化/缓存/ABI 变更。
  真实 kind 优先，旧0仅接受已有明确 `source.frame_platform`；all/auto 保持主线程事实且标平台关联未知，非法值拒绝。
- **接线/保存**：A01 在 `complete_frame_comparisons` 后、根因调查前调用新的单次基础测量入口，
  使用原 `SourceSet/ScopePlan/EvidenceSet/ScopeQueryPort`，`comparison_basic` 复用现有数值核与 source 索引。
  A01 的 `ComparisonFrameWork`/单源32MiB有界索引和窄 wrapper 委托原 postAndWait 工作交接计算；
  计算层不复制 Store/Trace 或旧 all-profile 大 metadata。新事实不追加成根因 finding。
  结果落现有 `analysis.comparison_contract.comparison_measurements`，由原 outcome 保存/恢复与全局归并消费。
  本任务没有新建另一套存储或发布入口。
- **输出合同**：`comparison-measurements/1` 的单位权威含人口、可选帧测量、独立线程事实和
  `pair_comparisons[]`（`work-measurement-comparison/1`）；原业务 comparison 仅追加小 ref/status。
  每条引用绑定单位/analysis fingerprint/configuration/measurement revision、source 与精确 source-call/ns；
  全局保存真实单位资产 section refs、逐单位摘要及有界小 pair 差异，A07 从相同原生字段投影，Python 不算差值。
  `source_refs`、`observation_refs` 与 `comparison_ref` 用于唯一关联；跨单位同 source+target observation 歧义不 first-unit-wins。
- **人口/语义**：单侧未请求基线直接返回，0新增查询；基线失败保持 null/unknown。
  双侧取全部已准入、已授权、去重帧（含正常/完全改善），检测 normal/anomaly/unknown 与 CPU 测量
  observed/partial/unmeasured 分开。窗口只测已授权连续交集，裁边为 partial；不连续授权孔洞不拿 bounding 扩取证。
  正式 pair 从 M02 权威 rows/baseline_references 借坐标，不因旧 reference 预算为0而误认为没有匹配；最多保留前4 pair 的明细坐标，非新增匹配。
- **次数与成本**：次数按原始 source-call 去重；完整调用次数独立于调度覆盖，128身份上限明确 lower bound/truncated。
  单次 CPU 成本只用既有 `function_loads[3]` 的 exclusive Running 与完整调用数；墙钟另外保留，
  没有用父节点 wall 替代 CPU，也没有平均 P95。次数差与单次 CPU 差分别给状态，未知硬件/负载/时钟拒绝 CPU 差的可比判断，
  已观测次数差仍可描述。所有新增 `causal_claim=false`。
  主+RT只在原 disjoint responsibility path 合并；cumulative 重叠场景 combined states=null，main/render各自线程状态与工作事实仍保留。
- **预算/内存**：D13 新基础额度由原生本次可信已授权去重人口派生至多3N owner-query，每帧也最多3次；exact复用不耗新增slot。
  与旧 deep/reference 额度和 ledger 隔离，恢复不读取 client/saved JSON 自授额度。
  M02 `audit_reservation` 原义不动，新 M03 `measurement_reservation` 后由公共 composer 合入同一个8MiB/256KiB，U02只用余额。
  M03子上限512KiB/64KiB，包含新值、副本、全局调用者 view/order/keep 程序预缴与序列化；实际分配前收费
  `derived += b*c+12*s+256; strings += s*c`，本轮 c=4 的真实最大局部合同副本树和两个最坏6倍转义序列化缓冲。
  单源 render 查询索引32MiB另有独立授权上限、逐源释放；原输入/事实/已存完整 unit receipts 沿旧 loader/V05，不冒称被512KiB覆盖。
  帧明细两侧各最多128KiB/16KiB，source摘要最多32KiB/4KiB，4个工作种类、2个独立线程均显式省略计数；旧业务行不裁。
- **全局一致性**：复用已有严格同unit receipt去重与 `source_unit_owner` 冲突拒绝。
  仅公共归并全验证后传 `ComparisonPopulationProof::source_disjoint_units_verified`，原生对固定人口标量 checked sum，
  全正常/完全改善总量可以显示；未验证默认不汇总，legacy/缺侧/缺数为 partial/null。来源互斥不等于硬件/负载/因果可比。
- **真实局部检查**：最终完整 staged comparison TU 经 clang++ C++17 syntax 检查通过。
  `local/probe.cpp` 实际编译并运行 **44项类型原生生产函数检查×3，均通过**：来源失败/0人口/缺调度/缺函数、正常完全改善、
  exact复用、3N、共享预算、取消重试、次数与成本分离、baseline独有工作、128身份截断、joint/nonadditive、源平台正反例、
  非法平台、真实小pair权威到全局、1000B合法资产路径、来源互斥proof，以及4000合成Source的完整计数与预算截断。
  这是 **synthetic query/joint port 的 C++ 行为检查，不是完整 raw Trace/C ABI 验收**。
  编译9.80s；三次进程0.684/0.628/0.592s，4000源派发/聚合片段118.841/117.912/114.933ms，
  仅局部算法/预算成本，不是4000份真实 Trace 吞吐或峰值内存证明。
  命令、stdout、逐字段真实结果在 `local/checks-receipt.json`、`local/probe-result.json`。
- **作者独占 raw 测试**：新增暂存 `tests/test_native_comparison_measurements_m03.py`，当前 **18 tests collected**、尚未执行。
  包含插入/缺帧/近候选/多source/完全改善/失败源/次数与CPU成本/时钟负载不可比/缺调度/取消恢复/
  旧预算0但基础额度独立/真实保存后删除自建Trace再global归并/全局帧卡small diff/三平台与两种真实RT交接。
  必须 A01 合入新候选后执行，不能拿旧6c DLL作 M03完成证据，不改冻结基线。
- **报告冻结输入**：`local/report-fixture-final.json` SHA
  `4370778fc210b1afaf8b7e56e82bdab54c227e13c8c6c36899a62428f6bc3b98`，是已结束 C++ probe 的稳定副本，供 A07只读兼容检查，
  明确不是新候选C ABI产物。
- **仍需**：领航审准；A01统一 CAS 公共合同/平台单点/计算体，构建 fresh candidate，执行18 raw与旧回归；
  A07按最终字段保存报告并在新候选实际输出复验；A16独立验收；真实业务效果由用户验证。
  不自动开展M03之外任务，不修改台账/公共源码或其他 Agent 测试。


## M03：双侧global引用成本专项诊断（bounded partial，停止无根据返工）

本次仅接A00指定诊断，不接下一任务。已核现AGENTS、架构/迁移、D13及原台账、A01/A16
真实r2验收边界。没有改生产CPP、Python、公共头、注册、冻结基线、cap或原A/B结论。

- 实际生产/消费：`global_comparison_measurements -> reduce_comparison_measurements`，
  `project_comparison_measurements -> overview`；4live+2最坏转义缓冲保守预缴保持。
- 真实A的2repeat × cold/fact/checkpoint共6保存global返回，按现公式逐步重放reservation
  完全一致。cold例78202/8192 -> pair202562/27808 -> ref268314/38288 ->
  pair394794/57904。若额外ref与已存ref长度相同需460546/68384，字符串超65536达2848。
  这是同长度反事实，不假装已捕获原reduce请求。Value40/map_value72/pointer8/vector24
  是代码与保存值推算，**未编译/测量ABI**；A00明确不再授权小探针，未运行任何原生调用。
- 当前2pair全部保留、人口完整，但eligible units2/ref1/omitted1；正确有界partial。
  减少字符串固定bill没有证据：现保留ref逐字符串2n+32为3110B，高于原公式2620B。
  无全体live/allocator/SSO证明，不以“只是短字符串”降低账来过A。
- 已验证实际global `receipt_index`2行是旧unit receipts（unit/config/budget/source/cropped
  payload），没有asset_ref/path/sha，也没有payload M03authority；不能回填第二真实asset。
- 现benchmark未落原reduce request，不能事后拼装其完整真实input-ref清单。A00已将
  有界实际请求旁录/补充证明设计交A02；须校验成功真实C ABI input全部refs、身份/SHA、
  完整analysis与完整global pairs，不把当前省略ref/原unknown改成完整。
- 复现命令：`runtime/venv/Scripts/python.exe -X utf8 outputs/sprint-20261018-a03/m03-global-cost/diagnose.py`。
  仅保存值/公式诊断，不是C ABI新能力、进程USS/RSS或4000Trace验收。
- 交付`outputs/sprint-20261018-a03/m03-global-cost/manifest.json`与review.md、diagnosis.json。
  该范围没有可证安全源补丁，停止写入并交还槽位；V01双侧metadata完整证明尚未通过。
