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


def test_legacy_baseline_reference_without_vsync_keeps_saved_evidence():
    overview,row=fixture()
    answer=overview['operation_comparison']['rows'][0]['agent_analysis']['frame_comparisons'][0]
    ref=dict(source_id='b',side='baseline',thread_id=17,start_ns=100,end_ns=200)
    answer['baseline_frames']=[ref]
    before=deepcopy(overview)
    collector=PreanalysisDetails(overview)
    collector.add(row)
    collector.add(dict(ref,frame_card=row['frame_card']))
    html=collector.project(overview)['operation_comparison']['rows'][0]['agent_analysis']['html']
    assert '目标 VSync 802' in html and '基线 VSync 未提供 · TID 17' in html
    assert overview==before


def test_wrong_source_or_window_cannot_supply_another_frames_evidence():
    overview,row=fixture()
    for wrong in (dict(row,source_id='other'),dict(row,end_ns=21),dict(row,side='baseline'),dict(row,thread_id=10)):
        collector=PreanalysisDetails(overview);collector.add(wrong)
        assert collector.project(overview)==overview


def test_missing_saved_details_do_not_invent_normal_or_successful_results():
    overview,row=fixture();row['frame_card']['target']['analysis_results']=[]
    collector=PreanalysisDetails(overview);collector.add(row)
    assert collector.project(overview)==overview


def test_operation_conclusion_adds_only_evidence_from_its_saved_cause():
    overview,row=fixture()
    operation=overview['operation_comparison']['rows'][0]
    name='主线程 I/O 阻塞'
    finding=dict(claim='mechanism',text='目标侧 1 帧记录到 I/O 阻塞，影响时长 22.038 ms。',refs=['F1'])
    operation['operation_evidence']={'operation_summary':{'items':[finding]}}
    statistics=dict(root_cause_id='io_blocking',title=name,statistics=dict(target_frames=1,target_ns=22038000))
    operation['operation_statistics']={'retained_statistics':[statistics]}
    cause=dict(root_cause_id='io_blocking',root_cause=name,status='supported',impact_duration_ns=22038000)
    row['frame_card']['target']['analysis_results']=[cause]
    collector=PreanalysisDetails(overview);collector.add(row)
    result=collector.project(overview)
    saved=result['operation_comparison']['rows'][0]['operation_evidence']['operation_summary']['items'][0]
    assert saved['evidence_detail']=='目标侧的帧内 I/O 阻塞出现在 VSync 802（22.038 ms）。'
    assert saved['text']==finding['text'] and saved['refs']==finding['refs']
    assert 'evidence_detail' not in finding
    cause['impact_duration_ns']=20000000
    collector=PreanalysisDetails(overview);collector.add(row)
    wrong=collector.project(overview)
    assert 'evidence_detail' not in wrong['operation_comparison']['rows'][0]['operation_evidence']['operation_summary']['items'][0]


def test_supply_conclusion_uses_estimates_while_table_uses_running_cpu_and_frequency():
    from perfsage.vnext.report_conclusions import _summary_sample_evidence

    samples=[]
    for vsync in (101,102,103):
        frame=dict(vsync_id=vsync,start_ns=10000000,end_ns=20000000)
        cause=dict(impact_duration_ns=1000000,supply_counterfactual=dict(participant_thread_ids=[9]))
        context=dict(scene='窗口焦点变化回调后',participants=[
            dict(thread_id=9,thread_role='main',frequency_supply={'intervals':[
                dict(cpu=4,frequency=2189000,start_ns=10000000,end_ns=13000000),
                dict(cpu=7,frequency=2285000,start_ns=13000000,end_ns=20000000),
                dict(cpu=6,frequency=1000000,start_ns=20000000,end_ns=28000000)]}),
            dict(thread_id=10,thread_role='render',frequency_supply={'intervals':[
                dict(cpu=0,frequency=1500000,start_ns=10000000,end_ns=20000000)]})])
        samples.append((frame,cause,context))
    evidence=_summary_sample_evidence('cpu_supply',samples,dict(target_frames=3,target_ns=3000000,
        baseline_comparison=dict(target_frames=1,target_ns=1100000)))
    assert evidence['text'].startswith('窗口焦点变化回调后')
    assert '影响时长合计估算为 3.000 ms' in evidence['text']
    assert '基线侧 1 帧合计估算为 1.100 ms' in evidence['text']
    table=evidence['evidence_table']
    assert table['columns']==['目标 VSync','范围','线程','CPU','MHz','运行时长（ms）']
    assert table['rows']==[[vsync,'整帧','主线程',7,'2285','7.000'] for vsync in (101,102,103)]

    frame,cause,context=samples[0]
    context['baseline']=dict(vsync_id=201,reference_only=True,
        frame=dict(frame,vsync_id=201,thread_id=19),participants=[dict(thread_id=19,thread_role='main',
            frequency_supply={'intervals':[dict(cpu=7,frequency=2285000,start_ns=16000000,end_ns=17000000)]})])
    table=_summary_sample_evidence('cpu_supply',[samples[0]],dict(target_frames=1))['evidence_table']
    assert table['columns'][-2:]==['目标（ms）','基线（ms）']
    assert table['rows']==[['101 / 201（参考）','整帧','主线程',7,'2285','7.000','1.000']]
    assert 'unit_note' not in table

    intervals=context['baseline']['participants'][0]['frequency_supply']['intervals']
    intervals.extend([dict(cpu=7,frequency=2285000,start_ns=10000000,end_ns=11000000),
                      dict(cpu=7,frequency=2400000,start_ns=11000000,end_ns=14000000)])
    frame['thread_id']=9
    evidence=_summary_sample_evidence('cpu_supply',samples[:2],dict(target_frames=2,target_ns=2000000))
    assert evidence['evidence_table']['rows']==[['101 / 201（参考）','帧前半段','主线程',7,'2285','2.000','1.000']]
    assert 'VSync 101 的帧前半段' in evidence['text']
    assert '2285 MHz 运行了 2.000 ms，参考基线 201 同段为 1.000 ms' in evidence['text']
    intervals[-1].update(start_ns=17000000,end_ns=19000000)
    evidence=_summary_sample_evidence('cpu_supply',[samples[0]],dict(target_frames=1,target_ns=1000000))
    assert evidence['evidence_table']['rows']==[['101 / 201（参考）','帧后半段','主线程',7,'2285','5.000','1.000']]
    assert 'VSync 101 的帧后半段' in evidence['text']


def test_priority_reversal_explains_the_comparison_in_context():
    from perfsage.vnext.report_conclusions import _summary_sample_evidence

    relation=dict(applied=True,blocker_lower_priority=True,same_semantics=True,waiting_priority=53,blocker_priority=10)
    cause=dict(impact_duration_ns=85735000,sleep_detail=dict(blocker_thread_name='Account-ApiDisp',
        root_cause=dict(priority_relation=relation)))
    evidence=_summary_sample_evidence('sleep_dependency',[(dict(vsync_id=1689),cause,
        dict(scene='Activity 恢复后的首帧'))],dict(target_frames=1))
    assert evidence['evidence_detail']==('这次反转发生在 Activity 恢复后的首帧（VSync 1689），'
        '当时 Account-ApiDisp 的优先级（10）低于等它的线程（53）。')
