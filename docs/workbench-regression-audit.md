# 工作台全仓回归失败核对

环境：2026-10-06，Windows，本机工作台 venv，Python 3.8.3。改造前基线为 Git HEAD `3ac074aa690fbda5a0784a2bf71cdfb2340c4d75`；只归档公开源码、合成测试、模板、静态资产与必要fixture，没有归档 config、私人设置或真实 Trace。

当前全仓回归 XML：2422 tests，2365 passed、38 failed、19 skipped、0 errors，482.600 秒。不是沿用维护记录失败数量。随后仅把本次38个失败nodeID放到改造前源码和测试中，用同venv及相同原生DLL执行，38 failed、0 skipped、0 errors，37.805 秒。38项均在改造前复现，工作台改造新增失败nodeID为0；这不表示既有38项问题已经解决。

37项失败消息逐字相同；window项的pytest字典截断展示顺序不同，独立比较10个完整摘要全部相同。该补充比较显式禁用用户配置装载，只使用包内公开默认配置。没有重新生成或覆盖任何冻结golden。

基线隔离最初出现examples模块和sample_report_data.json遗漏；补入HEAD中的Python合成fixture和公开报告JSON后重新执行，最终XML没有环境收集错误。原生C++源码git diff为空，使用当前DLL的同一SHA-256，记录在baseline-native.json；不是用原生跳过掩盖时钟失败。最终38项没有纯环境错误；19项全仓skip原因由主验收单独记录，本次没有重跑全部跳过项。

逐项分类如下。“待判定”意味着目前只有兼容失败证据，不足以认定旧预期过时或实现正确；应继续独立业务核对，不能更新冻结输出消除失败。

|序号|本次失败nodeID（HEAD亦失败）|类别|证据与后续界限|
|---|---|---|---|
|1|`tests/test_agentic_trust_boundaries.py::test_report_business_change_is_limited_to_unknown_predicted_benefit`|冻结兼容差异待判定|chart/aosp摘要变化，不能仅凭摘要不同把冻结预期认定为过时。|
|2|`tests/test_analysis_causal_safety.py::test_priority_outside_supported_range_is_not_interpreted`|既有实现缺陷|不充分优先级证据仍输出cpu_scheduling_delay，和未检查/证据不足边界冲突。|
|3|`tests/test_analysis_output_compatibility.py::test_complete_analysis_outputs_match_pre_refactor_baseline`|冻结兼容差异待判定|阻塞者优先级110/120完整输出摘要不同；保留兼容失败。|
|4|`tests/test_dependency_allocation_contracts.py::test_complete_dependency_outputs_match_pre_refactor_baseline`|冻结兼容差异待判定|sleep依赖分配完整输出摘要不同；保留兼容失败。|
|5|`tests/test_donghu_root_cause_corpus.py::test_donghu_derived_corpus_reaches_every_expected_root_cause_branch`|既有规则/预期差异待判定|公开合成sleep_priority分支校验失败；根类型相同但嵌套/标题预期不一致，须按证据合同复核。|
|6|`tests/test_fact_query_contracts.py::test_complete_query_results_match_before_refactor`|冻结兼容差异待判定|Python/numpy事实查询摘要相同，但均不同于冻结版本。|
|7|`tests/test_report_adapter_contracts.py::test_complete_report_payloads_match_frozen_baseline`|冻结兼容差异待判定|formal报告适配摘要与冻结输出不同。|
|8|`tests/test_reporting.py::ReportingTest::test_frontend_displays_target_and_baseline_function_name_as_frame_id`|过时界面断言|测试要求旧JS源码字符串function_name充当帧ID；现在模板结构不同，不是执行错误。|
|9|`tests/test_reporting.py::ReportingTest::test_overview_uses_plain_priority_investigation_title`|过时界面断言|旧总览固定标题文字断言与当前页面文字不一致。|
|10|`tests/test_reporting.py::ReportingTest::test_renders_self_contained_report`|过时界面断言|旧crossScopeOverview DOM ID不存在；实际HTML已完成渲染。|
|11|`tests/test_shared_analysis_pipeline.py::test_policy_compatibility_is_explicit_and_does_not_mutate_config`|既有配置兼容差异待判定|startup_wait合并analysis_policy且忽略None阈值，与测试原thresholds整体相等不符；不得默认认为新规则正确。|
|12|`tests/test_startup_harmony.py::test_harmony_observed_stages_and_submission_not_global_rs`|既有实现缺陷|合成鸿蒙启动窗口和ABC加载已观测标记未映射为期望阶段；不是缺外部Trace环境。|
|13|`tests/test_startup_summary.py::test_repeated_regression_is_not_limited_to_top_three_local_causes`|过时证据预期|fixture只有monitor contention函数名，没有conclusion_supported/resolved_title；现在禁止仅凭名称统计为已确认等待根因。|
|14|`tests/test_startup_summary.py::test_missing_facts_are_not_zero_samples`|过时证据预期|缺少明确支持的等待证据，旧fixture仍要求生成单独问题；新边界会保留未知。|
|15|`tests/test_startup_summary.py::test_report_problem_identity_and_counts_come_from_population`|过时证据预期|同上，报告不再把未证明等待累计成已确认群体问题。|
|16|`tests/test_state_decision_contracts.py::test_complete_outputs_match_pre_refactor_rules`|冻结兼容差异待判定|sleep/function_dependency完整摘要不同，需逐字段决定业务变化还是实现缺陷。|
|17|`tests/test_trace_clock_scopes.py::test_real_run_matches_each_trace_using_its_own_clock[trace_event_clock_sync-compact]`|既有实现缺陷|compact/windowed时钟管线未保留所需operation_name；测试用write_text生成两条不同开机时钟Trace，real_run并非私人数据。|
|18|`tests/test_trace_clock_scopes.py::test_real_run_matches_each_trace_using_its_own_clock[trace_event_clock_sync-windowed]`|既有实现缺陷|compact/windowed时钟管线未保留所需operation_name；测试用write_text生成两条不同开机时钟Trace，real_run并非私人数据。|
|19|`tests/test_trace_clock_scopes.py::test_real_run_matches_each_trace_using_its_own_clock[print-compact]`|既有实现缺陷|compact/windowed时钟管线未保留所需operation_name；测试用write_text生成两条不同开机时钟Trace，real_run并非私人数据。|
|20|`tests/test_trace_clock_scopes.py::test_real_run_matches_each_trace_using_its_own_clock[print-windowed]`|既有实现缺陷|compact/windowed时钟管线未保留所需operation_name；测试用write_text生成两条不同开机时钟Trace，real_run并非私人数据。|
|21|`tests/test_trace_clock_scopes.py::test_real_run_matches_each_trace_using_its_own_clock[tracing_mark_write-compact]`|既有实现缺陷|compact/windowed时钟管线未保留所需operation_name；测试用write_text生成两条不同开机时钟Trace，real_run并非私人数据。|
|22|`tests/test_trace_clock_scopes.py::test_real_run_matches_each_trace_using_its_own_clock[tracing_mark_write-windowed]`|既有实现缺陷|compact/windowed时钟管线未保留所需operation_name；测试用write_text生成两条不同开机时钟Trace，real_run并非私人数据。|
|23|`tests/test_trace_clock_scopes.py::test_real_run_matches_each_trace_using_its_own_clock[trace_marker-compact]`|既有实现缺陷|compact/windowed时钟管线未保留所需operation_name；测试用write_text生成两条不同开机时钟Trace，real_run并非私人数据。|
|24|`tests/test_trace_clock_scopes.py::test_real_run_matches_each_trace_using_its_own_clock[trace_marker-windowed]`|既有实现缺陷|compact/windowed时钟管线未保留所需operation_name；测试用write_text生成两条不同开机时钟Trace，real_run并非私人数据。|
|25|`tests/test_vnext_engine.py::test_history_is_explicitly_selected_not_implicitly_all_prior_runs`|过时历史匹配预期|旧测试要求历史同group自动known；当前保守匹配保留insufficient，需补可比机制及覆盖证明。|
|26|`tests/test_vnext_engine.py::test_workspace_history_marks_repeated_group`|过时历史匹配预期|同上，重复运行不构成机制已经被证明的证据。|
|27|`tests/test_vnext_experience_impact.py::test_other_threads_first_draw_does_not_exempt_candidate_frame`|既有实现缺陷|公开函数对缺start_ns的frame直接索引抛KeyError；应明确输入合同或保留未判定，不能转成正常/已排除。|
|28|`tests/test_vnext_experience_impact.py::test_first_post_touch_frame_is_not_automatically_exempt`|既有实现缺陷|公开函数对缺start_ns的frame直接索引抛KeyError；应明确输入合同或保留未判定，不能转成正常/已排除。|
|29|`tests/test_vnext_experience_impact.py::test_prediction_error_only_likely_low_if_isolated`|既有实现缺陷|公开函数对缺start_ns的frame直接索引抛KeyError；应明确输入合同或保留未判定，不能转成正常/已排除。|
|30|`tests/test_vnext_experience_impact.py::test_first_moves_after_action_down_share_one_context_conclusion`|既有实现缺陷|公开函数对缺start_ns的frame直接索引抛KeyError；应明确输入合同或保留未判定，不能转成正常/已排除。|
|31|`tests/test_vnext_fact_model.py::test_binary_converter_can_deliver_normalized_facts_without_text_roundtrip`|既有实现缺陷|显式合成normalized-facts转换器已配置，但coverage.analyzed=0；不依赖真实外部服务。|
|32|`tests/test_vnext_fence_chart_highlights.py::test_chart_marks_only_fences_after_long_completion_gaps[33333334-expected0]`|既有范围兼容差异待判定|图查询范围从10ms扩至0，fixture查询回调断言失败；需分开可见窗口和前序证据范围验证，不应改阈值掩盖。|
|33|`tests/test_vnext_fence_chart_highlights.py::test_chart_marks_only_fences_after_long_completion_gaps[16666666-expected1]`|既有范围兼容差异待判定|图查询范围从10ms扩至0，fixture查询回调断言失败；需分开可见窗口和前序证据范围验证，不应改阈值掩盖。|
|34|`tests/test_vnext_fence_chart_highlights.py::test_chart_marks_only_fences_after_long_completion_gaps[40000000-expected2]`|既有范围兼容差异待判定|图查询范围从10ms扩至0，fixture查询回调断言失败；需分开可见窗口和前序证据范围验证，不应改阈值掩盖。|
|35|`tests/test_vnext_packaging.py::test_installed_verification_runs_complete_workflow`|既有合成验收缺陷|verify生成本机合成输入却ok=false；不是已安装包损坏证据，也不能凭名称称其安装态通过。|
|36|`tests/test_vnext_population_discovery.py::test_population_discovery_expands_repeated_clue_and_defers_mild_singleton`|过时缺字段分组预期|fixture缺platform，各source被unknown-source隔离，旧测试仍要求跨source同名合并。|
|37|`tests/test_vnext_population_discovery.py::test_representatives_follow_population_eligibility`|过时缺字段分组预期|上述候选被保守隔离，代表选择不会把缺平台的不同source凑为同机制。|
|38|`tests/test_window_pipeline.py::test_complete_window_outputs_match_before_refactor`|冻结兼容差异待判定|全部10个window输出摘要在当前/HEAD完全相同；与冻结golden差异仍保留。|

startup_report本次仅增加安装态静态资源fallback：源码static目录存在时，旧代码和新代码都读取相同的三个文件。独立运行旧_render_page函数体与当前函数，在单页/群体、无错误/有错误四种合成输入下HTML逐字相等；startup-render-source-compatibility.json的all_equal=true。该证明限定源码行为，不取代实际安装包和有时序图的业务验收。

复现命令（从仓库根目录运行；归档和测试都写ignored outputs，不改源码）：

```powershell
git archive --format=tar --output=outputs/wb0/baseline.tar HEAD src tests scripts templates static native pyproject.toml MANIFEST.in conftest.py contracts resources
.\outputs\workbench-local\venv\Scripts\python.exe outputs/wb0/run_baseline.py
.\outputs\workbench-local\venv\Scripts\python.exe outputs/wb0/compare_audit.py
.\outputs\workbench-local\venv\Scripts\python.exe outputs/wb0/prove_startup_render.py
```

run_baseline.py从XML抽取完整nodeID（包括ReportingTest类与参数），补入必要HEAD公开fixture，固定cwd为outputs/wb0/head和PYTHONPATH为其src。详细命令/环境在baseline-command.json，38项参数在baseline-nodeids.json。

产物：outputs/workbench-local/{regression.xml,baseline-failures.xml,baseline-failures.log,current-failures.json,regression-failure-comparison.json,baseline-native.json,current-window-digests.json,baseline-window-digests.json,startup-render-source-compatibility.json}；可执行复现脚本在outputs/wb0。完整工作台回归、浏览器、安装态、进程树、备份恢复及规模验收由主验收记录，本文件不把单测请求成功冒充端到端结果。
