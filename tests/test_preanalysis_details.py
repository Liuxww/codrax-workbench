from copy import deepcopy

from perfsage.vnext.report_conclusions import PreanalysisDetails


def fixture():
    frame=dict(source_id='s',side='target',thread_id=9,start_ns=10,end_ns=20,vsync_id=802)
    answer=dict(comparison_id='cmp',target_frame=frame,baseline_frames=[])
    overview=dict(operation_comparison=dict(rows=[dict(agent_analysis=dict(
        frame_comparisons=[answer],html='<section><h2>辅助统计与快速分析</h2><p>原统计</p></section><section>原 Codrax 结论</section>'))]))
    cause=dict(root_cause='<原始根因>',supply_counterfactual=dict(observed_running_ns=65000000,
        impact_duration_ns=28000000,coverage_ratio=1,compute_scale_basis='heuristic_not_measured',wall_clock_benefit_ns=None),
        blocking_chain=[dict(thread_id=11,relation='lock_wait_dependency',owner_source='wakeup_edge',
            intervals=[dict(start_ns=10,end_ns=20)],result=dict(hypotheses=[dict(id='h',thread_id=11,
                observed_ns=7000000,impact_threshold_ns=9000000,decision_audit=dict(outcome='insufficient',
                    reason='measured_impact_below_frame_threshold',checked_fact_families=['scheduler_states'],
                    coverage=dict(complete=False,unknown_ns=1000000),gaps=['缺少调用']))]))])
    return overview,dict(frame,frame_card=dict(target=dict(analysis_results=[cause])))


def test_saved_native_boundaries_are_visible_without_mutating_answers():
    overview,row=fixture();before=deepcopy(overview)
    collector=PreanalysisDetails(overview);collector.add(row)
    result=collector.project(overview);html=result['operation_comparison']['rows'][0]['agent_analysis']['html']
    assert overview==before
    assert html.index('原统计')<html.index('预分析取证详情')<html.index('原 Codrax 结论')
    for text in ('目标 VSync 802','TID 9','28.000 ms','非实测','墙钟收益','未提供','低于帧准入阈值','不完整','1.000 ms','缺少调用','锁等待依赖'):
        assert text in html
    assert '<原始根因>' not in html and '&lt;原始根因&gt;' in html
    assert '<details data-preanalysis-details open' not in html
    assert 'data-codrax-frame="cmp"' in html
    assert collector.project(result)==result


def test_wrong_source_or_window_cannot_supply_another_frames_evidence():
    overview,row=fixture()
    for wrong in (dict(row,source_id='other'),dict(row,end_ns=21),dict(row,side='baseline'),dict(row,thread_id=10)):
        collector=PreanalysisDetails(overview);collector.add(wrong)
        assert collector.project(overview)==overview


def test_missing_saved_details_do_not_invent_normal_or_successful_results():
    overview,row=fixture();row['frame_card']['target']['analysis_results']=[]
    collector=PreanalysisDetails(overview);collector.add(row)
    assert collector.project(overview)==overview
