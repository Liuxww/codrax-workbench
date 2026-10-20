# A16-P01-SAVED-REVIEW：保存结果报告子集独立审查交接

任务 `G02-P01-SAVED-REVIEW`（ledger 条目 `P01-SAVED-VIEW`，owner `A07-P01-SAVED-VIEW`，
依赖 M03/H01/U02/S02/E01）。审查者不是该子集作者；只审这个固定子集，不做 P01 其他界面、
不重写报告、不等 R14、不重复原生内核验收。
输出只在本目录 `outputs/external-cooperation/G02-P01-SAVED-REVIEW/` 与本文件。

## 结论

- 总体：**revise**（同一子集小改后重交；不是"整项未完成"，也不代表 P01 整体完成）。
- 逐项：①真实保存结构与链路 **revise**（字段全部一致，但两个已保存 cohort 维度被静默丢弃）；
  ②`comparison-measurements/1` 复用/不重算/不改原页 **accepted_staged**；
  ③历史冲突与未知语义 **revise**（4 个缺口）；④candidate/ready 与 accepted/implemented/benefit
  分离 **accepted_staged**（1 条文案建议）；⑤E01 白名单/脱敏/转义 **accepted_staged**；
  ⑥分页/有界载荷/分片/成本 **accepted_staged**（2 条口径建议）；⑦打包/注册/下钻 **revise**。
- 阻断项只有一条但影响面最大：新模板未登记进 `[tool.setuptools.data-files]`，
  安装态渲染直接 `TemplateNotFound`（因为页名对新旧结果都会追加，**所有**报告都会失败）。
- **不批准**默认库/服务发布、不宣称任何研究候选已实施或已产生业务收益；不改冻结输出基线、
  不改 root 台账、不改架构契约/UML。

## 固定输入与实测（真实命令/结果）

- `outputs/external-cooperation/P01-SAVED-VIEW/delivery.json`
  SHA `6f58aac157dd3c49dc9bed2ba5ac20899d16e201685b598fef81bec583f13372`（与任务书一致）。
- 作者独占交接 `A07-P01-SAVED-VIEW-handoff.md` SHA `f5d27eab…1b7e5abcf`（17527 B，未在本任务书固定，
  按 A00 收件凭证绑定）。
- A00 物理收件 `p01-saved-view-physical-intake.json` SHA `465249ba…b964e53b8`；
  其中 `semantic_review=pending_independent_review`、`author_tests_rerun=false`。
- 新模块 staged `76b8a8457cbcbe6cc36f215883f0377c9520df640637abdc0817aaef4085cdf5`（36239 B）、
  新模板 staged `682eafc5a2748a18b2f03ed2a903e986ef94442e38cd428249b2c3316d1cb24b`（3433 B）：均与任务书一致。
- 作者 32 条清单（相对其输出目录）逐条重算 SHA 与字节数：32/32 一致；无未列产物；
  6 个 staged 目标前像/后像/补丁哈希一致；**当前四个产品前像无漂移**
  （`checks/input-verify.json`：15/15 passed）。
- 四个补丁逐一应用到原始前像：`git -c core.autocrlf=false apply` exit 0，结果与后像**逐字节相同**
  （`checks/patch-matrix.json`：`report.js`/`report.py`/`artifacts.py` 的补丁与后像同为 CRLF，
  `report-template.patch` 与模板同为 LF；对 LF 化前像应用会 exit 1，属行尾约定而非补丁缺陷）。
- 独立检查（全部自建，**未复跑作者测试**、未采纳其 51 Python/10 Node 为通过）：
  - `checks/review-checks.json`：54 项，47 passed / 7 gap（6 个独立缺陷，F1 计两次）。
  - `checks/wiring-checks.json`：20 项，19 passed / 1 gap（F6）+ 成本实测。
  - `checks/js-dom-check.json`：14 项，14 passed（**Node DOM shim，非浏览器**）。
  - `checks/input-verify.json` 15/15、`checks/patch-matrix.json` 8 行矩阵、
    `checks/real-shapes.json` 5 个真实保存结果。
  - `node --check staged-snapshot/static/report.js` exit 0（`checks/js-syntax.log`）。
- 真实"已保存结构"证据来自其他会话真实原生运行留下的 `analysis.json`（未重跑原生、未读 Trace）：
  M03 双侧测量（`52dacb6f…`）、H01 空快照（`06a9d811…`）、U02 全局归并（`8ef37492…`）、
  H01 有 cohort 的真实修订（`3af37f7c…`）、无附加块旧结果（`a972a497…`）。
- 未执行：原生构建/DLL 加载/新原生端到端、真实浏览器布局、HTTP 在线报告、4000 份吞吐、
  自动打开报告、任何 ACL 修改、任何产品/作者/公共测试目录写入。
- 本机 `core.autocrlf=true`、venv Python 3.12.14、Node v24.14.0；共享编译机上其他会话并发构建，
  成本数字有噪声（区间而非单点）。

## 实际函数/字段/单位与版本

被审候选（只读，快照在 `staged-snapshot/`）：

- `src/perfsage/vnext/saved_core_evidence_report.py`
  （`project_saved_core_evidence` / `attach_to_report` / `report_page_name` / `_measurements` /
  `_history` / `_responsibility` / `_solutions` / `_gap_collection`），schema `saved-core-evidence/1`，
  页名 `saved-evidence`；`source='saved_result_only'`、`causal_claim=False`、`read_only=True`、
  `trace_access=False`、`recomputed_root_cause/recomputed_difference=False`。
- `src/perfsage/vnext/report.py`：`render_saved_chunks`/`_render_projected` 新增可选
  `gap_collection_status`，并在 `ReportRenderer().chunks(...)` 之前调用 `attach_to_report`。
- `templates/report.html`：受 `"saved-evidence" in pages` 保护的一个页签 + 一个 `include`（+2 行、0 删）。
- `static/report.js`：+286/−1 行（1 行是初始哈希列表），`showPage` 按需渲染、hash 直达、帧下钻。
- `src/perfsage/workbench/artifacts.py`（**A13 边界，本会话不审其桥接**）：只在
  `artifact_response` 内把 `evolution_collection.read_job_status(db, job_id)` 作为可选
  `gap_collection_status` 传入；`_project` 函数逐字节未改（`wiring.online_projector_unmodified`）。

真实生产者字段（C++ 源码 + 真实保存结果双向核对）：

- M03 `comparison_contract.comparison_measurements`：`population.{target,baseline}` 的
  `eligible/observed/partial/unmeasured/normal/anomaly/detection_unknown_frames`、
  `available/unavailable_sources`、`coverage_status`；顶层 `unavailable_sources`、
  `unknown_side_frames`（真实值可为 null，投影保留 null）；`pair_comparisons[].comparability`；
  `completeness`。单位=帧/来源计数，半开区间语义不涉及。
- H01 `comparison_contract.history_comparison_detail`：`snapshot_identity`、`input_status`、
  `selected_runs/revisions`、`cohorts[].dimensions{hardware,refresh_policy,refresh_hz,metric,
  sampling,side,scope{product,platform,scenario},coverage}`、`sample_count/measured_samples/
  normal_samples/unknown_samples/denominator_basis/members{run_id,result_revision,metric_id,value}`、
  `populations{run_id,result_revision,frame_population,coverage}`、`unavailable`、`limitations`、
  `causal_claim=false`（`native/unit_comparison.cpp:109-120`）。
- U02 全局归并 `analysis_depth_summary`：`status∈{recorded,partially_recorded}`、`counts`（未知时
  为 null）、`unit_summaries[].{unit_identity,status,complete,counts,normal_population,summary_ref}`、
  `unrecorded_units`、`unknown_count_units`、`unit_summaries_omitted`、
  `scope_records_location=immutable_unit_receipts`（`native/unit_work_evidence.cpp:624-630`）；
  单元级另有 `scope_records[]`、`omitted_scopes`、`unavailable_sources`、
  `unknown_observation_identity`（同上 `:519-534`）。`work_evidence_summary` 只读
  `schema/storage/projection_status/complete/capacity_limited`，页面未渲染。
- S01/S02 `target.optimization_proposals`（`repair-proposal/1`：`proposal_id/recipe_id/
  root_cause_id/title/status/readiness/research_level/target_research_level/presentation/
  unresolved_gaps/diagnosis_refs/impact_basis{observed_contribution_ns,accounting}/
  expected_effect{validated,estimated_gain_ns}/source_content_verified/code_change_approved`）与
  `native_optimization_portfolio`（`schema=optimization-portfolio/1`、`knowledge_revision`、
  `groups`、`cross_scope_causal_claim=false`）。**没有**任何已核准的"实施/收益"字段。
- E01 `read_job_status` 的 HTTP 子集：`status/coverage/reason/cursor/matched/unrouted/invalid/
  omitted/not_recorded/error`（`workbench/evolution_collection.py`），模块再白名单一次。

## 缺陷（返修项，均给函数/字段/复现输入）

1. **F6 打包（阻断）**：`pyproject.toml` 的 `[tool.setuptools.data-files]."templates/pages"` 是显式
   清单，缺 `templates/pages/core_evidence.html`。安装态模板来自 `sys.prefix/templates`
   （`src/perfsage/reporting.py:34-38`），用"仅登记清单"渲染实测
   `TemplateNotFound: 'pages/core_evidence.html'`；把该文件加入后同一载荷渲染成功（正反控制均在
   `checks/wiring-checks.json`）。源码树运行不暴露此问题。
2. **F1 cohort 维度丢失**：`_history` 只复制 6 个 `dimensions` 键，真实存在的
   `dimensions.metric`（指标定义身份）与 `dimensions.sampling`（采集签名）无提示丢弃；native 用
   整个 `dimensions` 生成 cohort 键，故两群体可能显示成同维度。复现：
   `checks/real-shapes.json` 的真实 cohort `dimension_keys`＝8 个，投影输出 6 个。
3. **F2 冲突 first-wins**：`_history_identity` 只比较 `(snapshot_identity, selected_runs, len(cohorts))`；
   同身份不同内容（成员值 3 vs 999）实测 `recorded` 并采用第一条。违"历史冲突不任选一条"。
4. **F3 native 状态升级**：`_responsibility` 不读 native `status`；`partially_recorded`
   被投影成 `recorded`（`unrecorded_units=2` 仅作附注）。
5. **F4 保留子集当全集**：`_responsibility` 忽略 native `omitted_scopes`，`gap_counts_status`
   仍为 `recorded`，把保留的 1 个 scope 的缺口数当完整计数；与 `contracts.md`
   「截断/长身份只使附加摘要 partial/not_recorded」「不能把保留明细子集称全集」冲突。
6. **F5 引用未校验**：`members[].run_id` 不在 `selected_runs` 内仍被展示（native 会在
   `historical_population` 抛错，故只会出现在旧/外来保存结果上）。

## 建议返修（精确、私有，未改作者/产品）

`suggested-fixes.patch`（SHA256 `ffb58c210422e70689aec278a31bea634c097226c4e93a30f0c017d04b6ff318`）
基准为 staged 后像 + 当前 `pyproject.toml`：`_responsibility` 保留 `native_status`/
`native_scopes_omitted` 并把二者折入 `partial` 与 `gap_counts_status='partial'`；`_history`
增补 `metric_definition`/`sampling`；`_history_identity` 改为容器规范化 JSON SHA256；
选择外成员计入 `rejected_members` 并置 `partial/member_outside_frozen_selection`；
`pyproject.toml` 增一行 data-files。验证（仓库外临时目录，
`git -c core.autocrlf=false apply --ignore-whitespace -p1`，exit 0）后模块与
`suggested-fixes/saved_core_evidence_report.py`（`31833734143d4cf60e279b720bb20f695679305cc8c9b5d8e015ad0ded8d98ef`）
逐字节相同、`pyproject.toml` 内容符合预期，5 个探针全部达到预期状态（`suggested-fixes/fixes.json`）。
`--ignore-whitespace` 仅因工作树 `pyproject.toml` 为 CRLF 而补丁为 LF。

文案建议（不阻断）：`static/report.js` 的 `sceSolutionsView` 在 `s.reason===
'frames_without_saved_advice_audit'` 时不应显示"部分帧未扫描或明细被裁剪"——真实原因是
`legacy_report_adapter.py:993` 只携带非空 `native_optimization_proposals`，即报告载荷没有
"审计过但没有候选"的空列表。计数按已保存行统计、标下界是保守的，建议只改文字/按 reason 分支。

## 异常、边界与残余观察

- `saved-core-evidence/1` 与新页**尚未**登记进 `contracts.md`/`migration.md`/`uml-model.json`
  （grep 无命中），与作者"待 A00 登记"一致；本次不越权改写架构，须由 A00 在集成时补。
- `_generic_counters` 静默丢弃 bool 与嵌套值（无 `*_omitted`），影响
  `history.populations[].coverage|frame_population` 与 `depth.population_ref.reference_table_limited`；
  当前仅 JSON 化展示，影响有限。
- JS 按 IEEE double 显示整数：>2^53 会被解析成近似值且无"近似"标记；真实 M03 计数（帧数）不可能
  达到该量级，属残余风险。
- 在线路径会为投影多读一遍 JsonRows 帧行（4096 帧 ×2 方案实测 list 0.37–0.93 s、
  JsonRows 0.83–1.46 s，共享机并发噪声）。作者成本表只覆盖 list 路径与 Python 分配，
  **不能**当进程 RSS/USS 或 4000 份吞吐。
- 作者每帧 2 条方案被我用于成本对照（8192 行），与作者 200 行不同规模，只作量级参考。
- `responsibility.work` 被投影但页面未渲染；`gap_collection.state` 与 `status` 同值冗余：均为
  卫生问题，不计缺陷。
- 作者交付目录保持只读：本会话未在其目录执行测试、未生成 pycache、未改任何作者文件
  （作者目录中无本会话产生的新文件；`staged-snapshot/` 是复制到本目录的等价副本）。

## passed / failed / skipped / prepared_not_run

- passed：固定输入与 32 条清单 SHA、6 个 staged 目标前像/后像/补丁一致、四个补丁逐字节重放、
  真实 M03/H01/U02/S01/S02 字段保真（除 F1）、旧结果/空数据/在线脱敏投影、
  M03 复用不二次投影、attach 只追加、投影确定性与不可变性、E01 白名单与 11 类脱敏反例、
  控制字符/超长/非对象、身份标记拒绝、载荷不可截断数据脚本、Node shim 14 组渲染与下钻、
  全部上限与 `*_omitted`、JsonRows 重复消费、页注册与模板顺序、`node --check`。
- failed：本会话未制造"命令失败"；**行为 gap** 6 项（F1–F6），其中 F6 为阻断。
  失败/异常如实记录：早期我把 `git apply` 放在工作树子目录执行导致 Git 忽略目录外路径
  （静默 no-op），已改为在仓库外临时目录应用并复核；该过程未写入产品树（四个前像 SHA 事后复核未变）。
- skipped：原生编译/链接/加载/调用、真实 Trace 端到端、HTTP 在线报告、真实浏览器布局、
  4000 份吞吐/USS、部署/重启/默认库替换、ACL 修改、自动打开报告。
- prepared_not_run：`P01-NATIVE-E2E`、`P01-HTTP-REPORT`、`P01-BROWSER-DOM`、`P01-PERF-4000`
  的命令/预期/失败反例沿用作者 `delivery.json.prepared_not_run`，本会话未新增执行。

## 仍未完成（交领航/A00/A07/A13）

按 F6→F4/F3→F2/F5→F1 的顺序返修后重交同一子集；`saved-core-evidence/1` 与 `saved-evidence`
的契约/UML 登记；`artifacts.py` E01 桥接由 A13 独立结论决定是否采用（不采用时 E01 块显示未记录，
其余五块不受影响）；真实原生→保存→报告/在线双路验收、真实浏览器与 4000 份吞吐由集中验收负责。
本轮不部署、不替换默认库、不重启、不打开报告。

## 交接约定

作者与审查分离；本审查不代表原生验收、浏览器验收或领航批准，也不声称已与领航通信或收到批准。
密封后停写，不自行开展下一任务，不改 root 台账。作者目录/产品/公共测试/架构/UML/冻结基线均只读。
