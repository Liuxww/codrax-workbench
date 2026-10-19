# A07 呈证交接：P01-SAVED-VIEW（已接收核心结果的报告展示子集）

## 认领、边界与开工核对（2026-10-18）

- 只执行 `docs/agent-tasks/implementation-v2/external-dispatch/P01-SAVED-VIEW.md`，遵守同目录
  `README.md`：只写 `outputs/external-cooperation/P01-SAVED-VIEW/` 与本文；产品变更只交暂存后像 +
  逐文件前像/后像 SHA + unified patch，未写正式 `src/static/templates/pyproject`、未改台账/契约/UML、
  未编译/替换 DLL/重启/部署、未打开报告。
- 已读：根 `AGENTS.md`、`implementation-v2/README.md`、`priority-and-depth.md`、P01 work-item、
  `design-addendum.md`（D01/D03/D04/D12–D18）、`architecture-v1/README.md`、`contracts.md`
  （H01/U02/M03/E01、「历史与报告」、`execution-scope/2`）、`migration.md`（P1–P6 阶段门禁）、
  原 `sprint-20261018/ledger.json`，以及已交 `A03/A04/A05/A07/A09/A10-handoff`。
- 开工 `git status` 已有 162 项条目（native/src/static/templates/tests 均在其他会话在途，收尾时其他
  会话又新增 G02/A05 条目）；本会话只读这些文件。四个拟改文件在构建时记录前像 SHA，收尾再次核对未变（
  `test_production_preimages_are_unchanged`，见 `checks/python-junit.xml`）。
- 既有 `A07-handoff.md`（M03 报告消费两版）原样保留；本文是任务书/README 指定的独占交接文件
  `A07-P01-SAVED-VIEW-handoff.md`，未覆盖任何旧收据。
- `execution-scope/2` 明确 R14/C12/N02/P01 的 response objective、响应 scope、反馈端点暂停；
  本交付只做 jank/startup 报告的已保存字段子集，不消费任何未核准未来字段。

## 先核当前页面能力：复用清单（不生成第二报告系统）

| 已有能力 | 证据 | 本任务处理 |
| --- | --- | --- |
| 双侧基础测量人口/覆盖/可比性 | `paired_frame_report.project_comparison_measurements`（`paired_frame_report.py:182`）+ `overview.html:32`「comparison-work-measurements」 | 直接调用既有投影，只取人口计数/覆盖状态/可比性摘要；逐帧与工作明细仍留在总览页，新页给出指向；`comparison_work_measurements` 已在报告载荷时直接复用，不二次投影 |
| 帧卡片方案细节 | `static/report.js:246 optimizationProposalList` | 方案正文/前置条件/位置/验证仍只在帧卡；新页只展示状态与缺口，并下钻到帧卡 |
| 页签/分页/表格/面板样式 | `static/report.js:23-31`、`frame.html:53`、`core-issue-pager`/`pager-btn`/`pager-status`/`data-table` | 新页复用同一套页签、分页按钮与表格类；**未改** `static/report.css` 与主题 |
| 报告外壳与载荷策略 | `perfsage/reporting.py:73 ReportRenderer.chunks`、`templates/report.html` | 只追加一个 `report_layout.pages` 条目 + 一节 `saved-core-evidence/1`；JSON 仍走同一 `tojson` 策略 |
| E01 脱敏状态 | `workbench/evolution_collection.py:343 read_job_status`（contracts E01：「GET job 在既有授权下附加脱敏状态」） | 在线报告直接复用该函数输出，模块内再做白名单+形状脱敏 |
| 保存结果读取 | `ResultReader`/`project_report`/`legacy_report_adapter` | 不新增读取入口；模块只消费已构建的报告载荷与已保存元数据 |

结论：不新增渲染器、不复制测量表、不复制方案正文；新增的只是一个"状态与证据边界"页。

## 实际实现设计（函数、字段、数据流）

新模块 `src/perfsage/vnext/saved_core_evidence_report.py`（独占候选，36,239 B）职责分离：

- `project_saved_core_evidence(result, *, frame_items=(), gap_collection_status=None, measurement_view=None)`
  → 单一投影入口，返回 `saved-core-evidence/1`；`source='saved_result_only'`、`causal_claim=False`、
  `read_only=True`、`trace_access=False`、`recomputed_root_cause/recomputed_difference=False`。
- `attach_to_report(report_data, result, *, frame_items=(), gap_collection_status=None)`
  → 只追加 `saved_core_evidence` 与 `report_layout.pages` 的 `saved-evidence` 一项（幂等，非 list 时不动）。
- `report_page_name()` → `'saved-evidence'`。
- 五个内部块各一个函数：`_measurements`、`_history`、`_responsibility`、`_solutions`、`_gap_collection`；
  校验/有界读取共用 `_counter/_signed_number/_text/_identity/_token/_saved_text/_public_text/_row/_rows`。
- 每个块有统一形状：`status ∈ {recorded, partial, not_recorded, unavailable}` + `reason` + 显式 `*_omitted`；
  未记录/不可用分支用同一 `*_base` 构造函数，避免同字段两套形状。

数据流（均为只读）：
`已保存结果/报告载荷` → `attach_to_report` → `project_saved_core_evidence`
→ `report_data.saved_core_evidence` → `ReportRenderer.chunks` 序列化为 `REPORT_DATA`
→ `static/report.js::renderSavedCoreEvidence` 渲染分页 DOM。不回读 Trace、不重算。

冻结上限（有界载荷/DOM）：cohort 64/成员 32、population 64、unit 64、scope 64、方案行 200/扫描帧 4096、
引用 16、缺口词 32、文本 512/身份 256/脱敏文本 200、可比性 64、状态类 12。

## 保存字段与状态语义（旧结果缺字段显示未记录）

| 区块 | 读取的已保存字段 | 状态语义与边界 |
| --- | --- | --- |
| 双侧测量覆盖/正常基线/不可比 | `comparison_contract.comparison_measurements`（M03 `comparison-measurements/1`） | 只复制 `population.{target,baseline}` 的 9 个计数 + `coverage_status`、`unavailable_sources`、`unknown_side_frames`、`pair_comparisons[].comparability`、`measurement_status_counts`；`completeness` 原样复制。合同缺失→`not_recorded`，schema/`causal_claim` 非法→`unavailable`；非法 pair 引用不进入可比性结论 |
| 历史冻结修订 | `comparison_contract.history_comparison_detail`（H01 `history-comparison-detail/1`，含 `by_metric_kind`、`case_comparison_contracts`） | 复制 `snapshot_identity/selected_runs/selected_revisions/input_status/cohorts/populations/unavailable/limitations`；cohort 保留 `status=comparable|partial`、`missing`、`normal_samples`、`unknown_samples`、`denominator_basis`、成员（运行/结果修订/指标/数值）。多个容器结构不同→`unavailable: conflicting_frozen_history_detail`（不任选一条）；`causal_claim` 非 false→`unavailable` |
| 责任证据缺口 | `analysis_depth_summary`（U02 `analysis-depth-summary/1`）、`work_evidence_summary` | 复制 `counts/count_lower_bounds/count_unit/population_coverage/normal_population/unit_summaries/summary_ref/unrecorded_units/unknown_count_units/complete/capacity_limited/scope_records_location`；`counts` 有任一未知则整体未知（不补 0）；`scope_records` 缺失时 `gap_counts=null + gap_counts_status=not_recorded`（全局归并只保留 `scope_records_location=immutable_unit_receipts`），存在时才按 `missing_facts/missing_relations/unsupported_rules/budget_limited/conflicting_evidence` 计数 |
| 方案候选/就绪 | 报告帧行 `target.optimization_proposals`（`repair-proposal/1`） | `ready` ⟸ `readiness=ready_for_implementation` 或 `status=proposed`；`candidate` ⟸ `status=candidate` 或 `readiness=conditions_required`；其他→`unrecorded`。复制 `proposal_id/recipe_id/root_cause_id/title/unresolved_gaps/diagnosis_refs/research_level/presentation/expected_effect/impact_basis` 与 `frame_key`（=observation_id，用于下钻） |
| 方案 implemented / benefit_verified | 无已核准保存字段 | **恒为 `null`/`not_recorded`**，`unresolved_state_reason=no_approved_saved_implementation_or_benefit_field`；不从 accepted 研究、`ready`、`source_content_verified` 或 `code_change_approved` 推断；`expected_effect.validated=false`、`estimated_gain_ns=null` 时原样展示 |
| E01 缺口采集 | `gap_collection_status`（来自 `read_job_status` 的已脱敏状状态） | 只保留 `status/coverage/reason/error` 与 6 个计数；原因/错误等文本若含路径、盘符、token/secret/password/credential/workspace 等形状→`redacted`；未知键（`workspace`、`binding_id`、证据位置）直接丢弃；非对象→`unavailable`；缺省→`not_recorded` |

旧结果：五块均为 `not_recorded` + 明确 reason，计数一律 `null`（不是 0）；`attach_to_report`
仍为新旧结果追加页签，所以旧结果在新代码下显示"未记录"而不是空白或 0。

## 正式接线：精确补丁（前像/后像 SHA）

产品文件当前前像未变；补丁用 `git apply` 验证可应用且与暂存后像逐字节一致（关闭 autocrlf）。

| 文件 | 前像 SHA256 | 后像 SHA256 | patch（SHA256） | diff |
| --- | --- | --- | --- | --- |
| `static/report.js` | `d02e7c6619b0…680f41d9` | `c98ff0526e51…51489499` | `patches/report-js.patch`（`74ac2ed6cea7…cbb36b`） | 306 行 |
| `templates/report.html` | `100a2630d9ff…9d7dfe2` | `ab8f9f010823…f5b56263` | `patches/report-template.patch`（`d1f05f1e609f…c1ee80`） | 18 行（+2 行） |
| `src/perfsage/vnext/report.py` | `0a306a62b061…127bf2f1` | `2edc27d42a71…c521f8c94` | `patches/report-render-wiring.patch`（`254f59ff3499…e6acd55c`） | 41 行 |
| `src/perfsage/workbench/artifacts.py` | `381d0d648e0b…fa45a4e20` | `a57f9966da68…61bffd9f` | `patches/online-report-gap-status.patch`（`817cc48fd3f3…e9089508`） | 18 行 |

新文件：
`src/perfsage/vnext/saved_core_evidence_report.py`（`76b8a8457cbc…4085cdf5`，36,239 B）与
`templates/pages/core_evidence.html`（`682eafc5a274…6d1cb24b`，3,433 B），前像不存在。

实际调用点：

1. `run_publication.render_trace_report` → `report.render_saved_chunks` →
   `_render_projected` → `attach_to_report(...)` → `ReportRenderer.chunks`（离线 `report.html`）。
2. `workbench.artifacts.artifact_response` → `render_saved_chunks(source,projection=_project)`；
   补丁在该处把 `evolution_collection.read_job_status(db,row['job_id'])` 作为
   `gap_collection_status` 传入（在线报告）。
3. `templates/report.html`：`{% if "saved-evidence" in pages %}` 新增页签与
   `{% include "pages/core_evidence.html" %}`；页签列表由模块追加，未改 `_report_profile`。
4. `static/report.js`：`showPage` 增加 `renderSavedCoreEvidence()`，初始页列表接受 `saved-evidence`
   （hash 直达），新块插在页导航之前以便 `const/let` 先完成初始化。

注意：
- `artifacts.py` 属 A13 边界且在途脏树，领航可只在核过前像后选择应用；不应用时 E01 区块显示
  "未记录"，其余五块不受影响。
- 本机 `core.autocrlf=true`，`git apply` 会把 LF 模板改写为 CRLF；核对后像时须
  `git -c core.autocrlf=false apply`（README/检查脚本已按此执行）。
- 离线 `report.html` 在发布时早于 workbench 记录 E01 状态，因此归档 HTML 的采集块为"未记录"；
  在线视图按同一授权重渲染时显示真实脱敏状态。这是刻意的未知表达，不是缺陷。

## 页面与证据下钻

- 新页 `page-saved-evidence`「核心证据」：四张测量卡（目标/基线正常帧、未测量）、覆盖表、
  可比性明细；历史冻结修订（快照/选中运行/修订 + 逐 cohort 分页 + 成员明细 + 冻结人口）；
  责任证据缺口（完整度计数、5 类缺口计数、逐单元摘要与 `summary_ref`、逐范围缺口分页）；
  方案四态卡片 + 逐方案状态（候选/就绪/实施未记录/收益未记录，含下钻按钮）；缺口采集状态与计数；
  边界说明。
- 有界 DOM：方案 20/页、历史 8/页、范围 10/页；服务端另有硬上限与 `*_omitted`。
- 转义：所有写入 DOM 的保存文本走 `esc`，表格单元格统一在 `sceTable` 内转义；状态码经
  `sceWord` 映射为中文；身份字段在 Python 侧拒绝 `< > " ' & \`` 形状，避免进入 HTML 属性。
- 证据下钻：`data-sce-frame` 按钮复用现有帧页搜索（`#frSearch` + `renderFrames`），
  不新增查询；单元收据只给 `summary_ref`（`container/unit_identity/fields`），不加载资产。

## 实际检查（本机，2026-10-18）

维护解释器 `runtime/venv/Scripts/python.exe`（3.12.14），Node v24.14.0。

```powershell
$env:PYTHONPATH='src'
runtime/venv/Scripts/python.exe outputs/external-cooperation/P01-SAVED-VIEW/work/build_patches.py
runtime/venv/Scripts/python.exe outputs/external-cooperation/P01-SAVED-VIEW/work/apply_check.py
runtime/venv/Scripts/python.exe -m pytest outputs/external-cooperation/P01-SAVED-VIEW/tests -q -p no:cacheprovider `
  --basetemp=$env:TEMP/p01-final --junitxml=outputs/external-cooperation/P01-SAVED-VIEW/checks/python-junit.xml
node outputs/external-cooperation/P01-SAVED-VIEW/tests/sce_page_render.test.cjs
node --check outputs/external-cooperation/P01-SAVED-VIEW/staged/static/report.js
runtime/venv/Scripts/python.exe outputs/external-cooperation/P01-SAVED-VIEW/work/measure_cost.py
```

- 独占 Python 检查 **51 passed / 0 failed / 0 error / 0 skipped**（`checks/python-junit.xml`，
  SHA256 `7cbd8bfa41ea…3f4233ef`）。覆盖：新结果全字段、旧结果全未知、部分缺失（计数未知/无
  `scope_records`）、正常基线 0 与缺失并存、非法 schema/`causal_claim`/冲突历史容器/非法 pair 引用、
  方案三态与 implemented/benefit 恒不可推断、去重与上限/省略计数、脱敏（路径/token/未知键）、
  不改原对象、只追加页签、复用既有测量块不二次投影、payload 转义、`report.html` 只增两行、
  后像可编译、前像未变、补丁可应用。
- Node 检查 10 组断言通过（`checks/js-run.log`，SHA256 见 delivery.json）：四态卡片、有界 DOM
  与分页翻页、历史分页、责任缺口与 `summary_ref`、采集脱敏、测量 0/未记录、缺失投影不抛错、
  帧下钻回调、页签注册与初始化顺序。
- `node --check` 退出 0（`checks/js-syntax.log` 为空）。
- `apply_check.py`：4/4 patch 应用成功且与 `staged/` 后像**逐字节一致**（`work/apply-check.json`）。
- `git apply --check` 四个补丁退出 0；`test_production_preimages_are_unchanged` 再次确认四文件前像未变。
- 失败如实保留：首轮 projection 测试 3 个断言失败（fixture 把"无方案帧"计入 full 用例、成员省略
  期望算错、900 帧未触达 4096 上限），修正测试后通过；`test_solution_rows_and_frames_are_bounded`
  又暴露我算错 `rows_omitted` 口径（只统计已扫描帧），已按实现修正期望。页面测试首轮因临时 static
  缺 `scope_comparison.css` 与重复 `report_data` 关键字失败；转义测试暴露 `presentation_note` 误用
  E01 严格脱敏（含 `/` 被标红），已拆出 `_saved_text`（正文）与 `_public_text`（仅 E01）两种语义。
  这些均为作者侧缺陷，已修；**没有**为通过而放宽 schema、清零未知或删除断言。
- 本机发现并规避：`%TEMP%` 之外的 pytest/junit 写入需要 workspace 内可写；`runtime/venv` 之外
  的系统 Python 3.8.3 不用于本次检查；共享构建机上其他会话并发编译，成本数字有噪声（取三次重复中位数）。

## 成本（仅 Python 只读投影，不是原生成/端到端/USS）

`work/projection-cost.json`（`checks/cost.log`）：128 帧 / 192 方案行 / 16 cohort / 64 unit →
**~40–56 ms/次**，Python 分配峰值 **~0.45 MiB**，区块载荷 **260,606 B**；
4096 帧 / 200 方案行 / 64 cohort → **~170–227 ms/次**，峰值 **~1.45 MiB**，载荷 **421,783 B**；
既有测量投影本身仅 **~1.0–1.7 ms**。区块构成（4096 帧）：history 207 KB、solutions 156 KB、
responsibility 56 KB、measurements 2.4 KB、gap_collection 245 B。**不**据此声称原生耗时、
进程 RSS/USS、4000 份吞吐或分析提速。

## 未执行（明确不计通过）

- 真实原生候选构建、DLL 替换、安装态验证：本会话未编译（README 禁止，稳定源码由领航统一构建）。
- 真实 Trace 的 `保存结果 → 报告区块` 端到端：`P01-NATIVE-E2E=prepared_not_run`；命令/预期/
  失败反例见 `delivery.json.prepared_not_run`。
- 在线 HTTP 报告：需运行中的 workbench 与真实已发布任务（`P01-HTTP-REPORT=not_run`）。
- 浏览器真实 DOM：`P01-BROWSER-DOM=not_run`（禁止自动打开报告；JS 只在 Node VM + DOM shim 执行）。
- 4000 份吞吐/USS：`P01-PERF-4000=prepared_not_run`，本会话无此证据。

## 交付与后续（本会话到此停写）

- 交付清单 `outputs/external-cooperation/P01-SAVED-VIEW/delivery.json`，
  SHA256 `6f58aac157dd3c49dc9bed2ba5ac20899d16e201685b598fef81bec583f13372`；
  32 个文件逐一 SHA、补丁前后像、调用点、检查命令/日志/状态、成本与剩余项均在清单内
  （清单在本文之前密封，因此不含本文自身摘要；`work/report_js_block.js` 是已进入后像的 JS 片段源）。
- 待领航：核前像后应用四个补丁并复制两个新文件；决定是否采用 A13 边界的在线注入补丁；
  在稳定源码上做真实原生 → 保存 → 报告/在线双路验收；由 A00 把 `saved-core-evidence/1` 与
  `saved-evidence` 页登记进 contracts/UML。
- **本交付不是 P01 整项完成**：助手参数确认、多步计划进度、C12/C13 界面、R14 响应 objective/
  scope/反馈端点均未实现；也不宣称任何研究候选已实施或收益已验证。
