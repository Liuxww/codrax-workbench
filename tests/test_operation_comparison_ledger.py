from types import SimpleNamespace

from perfsage.vnext.operation_agent_summary import select
from perfsage.vnext.operation_conclusion_policy import merge_verified_findings
from perfsage.vnext.operation_ledger import comparison_ledger, render_sections, revise_native_stage_observations, step_evidence


def test_resource_scheduler_only_completes_the_same_worker_window():
    from perfsage.vnext.operation_ledger import attach_dependency_resources

    wake = dict(waker_tid=11,start_ns=10,end_ns=20,
                render_work=dict(waiting_point='postAndWait',scheduler_ns={'covered_ns':8}))
    ledger = dict(findings=[dict(mechanism='exclusive-work:in_frame:sleep_ns:postAndWait',
        records=[dict(target_frame='target',comparison={'wait_wakeups':[wake]})])])
    scheduler = dict(running_ns=6,runnable_ns=1,sleep_ns=1,blocked_ns=1,io_wait_ns=1,covered_ns=10)
    sample = dict(thread_id=22,start_ns=10,end_ns=20,scheduler_coverage='complete',evidence={'scheduler':scheduler})
    targeted = dict(resource_assessments=[dict(scope='dependency-worker:in_frame:render:postAndWait',
        observation_id='target',query_ids=['sample'])],samples={'sample':sample})
    attach_dependency_resources(ledger,targeted)
    assert wake['render_work']['scheduler_ns']=={'covered_ns':8}
    sample['thread_id']=11
    attach_dependency_resources(ledger,targeted)
    assert wake['render_work']['scheduler_ns']['covered_ns']==10
    assert wake['render_work']['scheduler_ns']['io_ns']==1


def test_count_reconciliation_deduplicates_physical_frames_and_preserves_unknowns():
    rows = {
        'target': dict(source_id='t', side='target', thread_id=11, start_ns=10, end_ns=30, metric_kind='jank'),
        'alias': dict(source_id='t', side='target', thread_id=11, start_ns=10, end_ns=30, metric_kind='jank'),
        'normal': dict(source_id='b', side='baseline', thread_id=20, start_ns=20, end_ns=40, frame_status='normal'),
        'unknown': dict(source_id='b', side='baseline', thread_id=20, start_ns=44, end_ns=64),
        'target-unverified': dict(source_id='t', side='target', thread_id=11, start_ns=40, end_ns=65, metric_kind='jank'),
    }
    change = dict(kind='performance',mechanism='run',title='绘制',direction='target',attributed=True,
                  baseline_count_known=True, baseline_frame='normal')
    findings = [dict(change,target_frame='target',intervals=[(12,20)]),
                dict(change,target_frame='alias',intervals=[(16,22)]),
                dict(change,target_frame='target-unverified',baseline_frame='unknown',delta_ns=5)]
    ledger = comparison_ledger(dict(target_count=3,baseline_count=1),rows,
        [('target','normal'),('alias','normal'),('target-unverified','unknown')],findings)
    assert ledger['raw']=={'target':3,'baseline':1}
    assert ledger['comparable']=={'target':2,'baseline':0}
    assert ledger['transitions']['target_only_jank']==[['target','normal']]
    assert ledger['attributed_target_frames']==['target']
    assert ledger['gaps']['no_unique_pair']==['target-unverified']
    assert ledger['findings'][0]['delta_ns']==15
    conflict = comparison_ledger({},rows,[('target','normal'),('target-unverified','normal')])
    assert conflict['transitions']['target_only_jank']==[]


def test_sort_counts_verified_jank_before_measured_time_and_leaves_baseline_reference():
    def change(name,frame,delta,**attrs):
        return dict(kind='performance',direction='target',mechanism=name,title=name,
                    target_frame=frame,delta_ns=delta) | attrs
    facts = [change('large',str(i),500) for i in range(5)] + [
        change('common', 'a', 1000, attributed=True,baseline_count_known=True,baseline_frame='b',baseline_affected=True),
        change('new-short','c',150,attributed=True,baseline_count_known=True),
        change('new-long','d',200,attributed=True,baseline_count_known=True),
    ]
    assert [row['title'] for row in merge_verified_findings(facts)]==['new-long','new-short','common','large']


def test_equal_net_delta_enters_normal_budget_only_after_target_evidence():
    zero = dict(app_name='app',test_scene_name='case',atom_scene_operation='equal',target_count=13,
                baseline_count=13,frame_count_delta=0)
    positives = [dict(zero,atom_scene_operation=str(i),target_count=15,frame_count_delta=2) for i in range(5)]
    overview = dict(operation_comparison=dict(status='available',rows=[zero]))
    assert select(overview)==[]
    zero['operation_evidence'] = dict(comparison_ledger=dict(findings=[dict(direction='baseline',kind='performance')]))
    assert select(overview)==[]
    zero['operation_evidence']['comparison_ledger']['findings'][0]['direction']='target'
    assert select(overview)[0]['atom_scene_operation']=='equal'
    overview['operation_comparison']['rows']+=positives
    assert len(select(overview,intensity='medium'))==5
    assert len(select(overview,intensity='high'))==6


def test_step4_measurement_and_step5_evidence_are_joined_without_promoting_jank():
    target = dict(source_id='t',side='target',thread_id=1,start_ns=10,end_ns=50,metric_kind='jank')
    candidate = dict(source_id='b',side='baseline',thread_id=2,start_ns=20,end_ns=60,
                     state=0,work={},observation_id='control',frame_id=42)
    change = dict(name='traversal',state='running_ns',kind='longer',delta_ns=7_000_000,
                  focal_ns=9_000_000,mean_ns=2_000_000,max_ns=2_000_000)
    work = dict(rows=[dict(focal=target, candidates=[candidate], side='target', decision='retain',
                           observation_id='frame',execution_id='paired',stage_index=1,
                           comparison=dict(in_frame=dict(status='measured',work=[change])))])
    targeted = dict(pairs=[dict(observation_id='frame',focal=dict(intervals=[dict(query_id='q',
        evidence_refs=dict(phase='in_frame',name='traversal',state='running_ns'))]),candidates=[])],
        samples={'q':dict(status='observed',layer='native')})
    plan = SimpleNamespace(rows={'frame':target}, reviews={})
    pairs, findings = step_evidence(plan,work=work,targeted=targeted)
    operation = dict(target_count=13,baseline_count=13,count_comparison_available=True)
    evidence = comparison_ledger(operation,plan.rows,pairs,findings)
    assert evidence['raw']=={'target':13,'baseline':13}
    assert evidence['transitions']['target_only_jank']==[['frame','control']]
    assert evidence['attributed_target_frames']==[]
    assert findings[0]['targeted_resource_refs']==['q']
    html,details=render_sections(operation=operation,ranked_evidence=evidence)
    assert '与基线相同（13 比 13）' in html
    assert '视图树遍历（<code>traversal</code>）在 1 帧累计多占用 7.000 ms CPU' in html
    assert '9.000 比 2.000 ms' in details
    assert '1 对由基线正常变为目标丢帧' in html
    assert '仍缺少确认丢帧触发原因的证据' in html
    assert '已核实归因 0 帧' in details


def test_milestones_keep_other_valid_comparisons_and_deduplicate_aliases():
    target = dict(source_id='t', side='target', thread_id=1, start_ns=10, end_ns=50,
                  metric_kind='jank', vsync_id=41)
    control = dict(source_id='b', side='baseline', thread_id=2, start_ns=20, end_ns=60,
                   frame_status='normal', vsync_id=42)
    milestone = dict(id='layout_to_draw', status='measured', window='SplashActivity',
        focal=dict(start_point='layout',end_point='draw-VRI[SplashActivity]'),
        duration={'delta_ns':9_000_000},scheduler={
            'running_ns':{'delta_ns':8_000_000},'runnable_ns':{'delta_ns':0},
            'sleep_ns':{'delta_ns':1_000_000},'blocked_ns':{'delta_ns':0}})
    shared_target=dict(target,start_ns=130,end_ns=170,vsync_id=45)
    shared_control=dict(control,start_ns=140,end_ns=180,metric_kind='jank',frame_status='jank',vsync_id=46)
    work = dict(rows=[dict(observation_id=identity,side='target',decision=decision,
        candidates=[dict(item,frame_id=item['vsync_id'],observation_id=None) for item in controls],
        execution_id='exec',stage_index=0,
        comparison={'milestones':[milestone]})
        for identity,decision,controls in [('target','retain',[control]),('alias','retain',[control]),
                                           ('group','comparable_group',[control,shared_control]),
                                           ('shared','retain',[shared_control])]])
    rows = {'target':target,'alias':dict(target),'control':control,
            'group':dict(target,start_ns=80,end_ns=120,vsync_id=44),
            'shared':shared_target,'shared-control':shared_control}
    operation = dict(target_count=3,baseline_count=1,count_comparison_available=True)
    ledger = comparison_ledger(operation,rows,[('target','control'),('alias','control'),
        ('shared','shared-control')],work=work)
    assert {g['scope']:len(g['rows']) for g in ledger['frame_milestones']}=={
        'target_only_jank':1,'shared_jank':1,'candidate_group':1}
    assert ledger['transitions']['target_only_jank']==[['target','control']]
    assert ledger['attributed_target_frames']==[]
    summary, details = render_sections(operation=operation,ranked_evidence=ledger)
    interval = '布局完成（<code>layout</code>）到开始绘制（<code>draw-VRI[SplashActivity]</code>）'
    assert interval+'期间' in summary and '两版均丢帧的样本中，1/1 对' in summary
    assert '基线候选组均值的样本中，1/1 个' in summary
    assert interval in details
    assert '主线程多执行 <strong>8.000 ms</strong>' in summary
    assert '代表目标帧 41 对基线帧 42' in summary
    assert summary.index('目标丢帧 3 帧，基线丢帧 1 帧')<summary.index('应用绘帧变慢')
    assert '<td>41</td><td>42</td>' in details


def test_ipc_summary_includes_opposite_deltas_and_excludes_unpaired_calls():
    from perfsage.vnext.operation_ledger import _paired_ipc_highlights

    transitions=[['t1','b1'],['t2','b2'],['t3','b3'],['t4','b4']]
    waits=[]
    for i,client,service in [(1,3_000_000,2_500_000),(2,2_000_000,1_500_000),
                             (3,-500_000,-450_000),(4,20_000_000,18_000_000)]:
        control='wrong' if i==4 else f'b{i}'
        waits.append(dict(side='target',crossing_pair=[f't{i}',control],frame_id=i,
            comparisons=[dict(family='ipc',status='measured',phase='in_frame',
                identity='transact[android.view.IWindowSession:5]',candidates=[{}],
                metrics=dict(client_wait_ns={'delta_ns':client},service_ns={'delta_ns':service}))]))
    highlights=_paired_ipc_highlights(dict(transitions={'target_only_jank':transitions},dependency_waits=waits))
    item,=highlights
    assert item.target_count==2
    assert '累计多 5.000 ms' in item.html and '合计少等 0.500 ms' in item.html
    assert '服务端从接收请求到发出回复多 2.500 ms' in item.html
    assert '20.000' not in item.html


def test_ipc_summary_retains_a_measured_candidate_group_without_a_transition():
    from perfsage.vnext.operation_ledger import _paired_ipc_highlights

    call=dict(family='ipc',status='measured',phase='in_frame',identity='transact[example:5]',
              candidates=[{},{}],metrics=dict(client_wait_ns={'delta_ns':3_000_000},
                                               service_ns={'delta_ns':2_500_000}))
    item, = _paired_ipc_highlights(dict(transitions={'target_only_jank':[]},dependency_waits=[
        dict(side='target',observation_id='frame',frame_id=17,comparisons=[call])]))
    assert item.frames=={'frame'} and item.verified_delta is None
    assert '时长差按候选上界' in item.html and '3.000 ms' in item.html


def test_ipc_summary_keeps_observed_downstream_wait_within_the_service_window():
    from perfsage.vnext.operation_ledger import _paired_ipc_highlights

    comparison = dict(service='render_service', points={}, blocked=[],
        states={'sleep_ns':[2_000_000,100_000]},
        target_nested_ipc=dict(observed_wait_ns=1_500_000,episodes=[dict(service='display_service')]),
        baseline_nested_ipc=None)
    call = dict(family='ipc',status='measured',phase='in_frame',identity='transact[example:5]',
        candidates=[{}], metrics=dict(client_wait_ns={'delta_ns':2_000_000},
        service_ns={'delta_ns':1_900_000}),server_comparison=comparison)
    item, = _paired_ipc_highlights(dict(transitions={'target_only_jank':[]},dependency_waits=[
        dict(side='target',observation_id='observation',frame_id=17,comparisons=[call])]))
    assert '服务线程在回复前休眠时间增加' in item.html
    assert '1.500 ms 阻塞对应到下游 Binder 回复' in item.html
    assert '<code>display_service</code>' in item.html
    assert '基线的下游等待未核实' in item.html
    assert item.delta_ns==2_000_000


def test_cpu_work_table_accounts_for_observed_time_and_capture_gaps():
    from perfsage.vnext.operation_ledger import _milestone_cpu_work

    def side(points, *, missing=0, loss=False, unmarked=0):
        return dict(start_ns=0,end_ns=10_000_000,operation_scheduler=dict(covered_ns=10_000_000-missing),
            trace_integrity=dict(status='loss_observed' if loss else 'not_reported'),
            cpu_work=dict(points=points,unmarked_running_ns=unmarked))

    traversal=dict(name='traversal',category='traversal',running_ns=4_000_000,closed_count=0)
    app_class=dict(name='Lcom/example/Foo;',category='class_definition',running_ns=2_000_000,closed_count=3)
    target=side([traversal,app_class],unmarked=1_000_000)
    baseline=side([dict(traversal,running_ns=3_000_000)],missing=1_000_000)
    text, table, _ = _milestone_cpu_work([dict(focal=target,candidates=[baseline]),
        dict(focal=target,candidates=[side([],loss=True)]), dict(focal=target,candidates=[baseline,baseline])])
    assert '其中 1 对帧可拆分 CPU 执行' in text
    assert '3 次、CPU 2.000 ms' in text and '基线对应区间未观测到' in text
    assert '<th>7.000 ms</th>' in table
    assert '+4.000 ms' in table and '调度覆盖缺口' in table
    assert 'Lcom/example/Foo;' in table and '无同步点位' in table


def test_all_frame_cpu_preserves_group_mean_and_shared_point_coverage():
    from perfsage.vnext.operation_ledger import frame_cpu_evidence, _render_frame_cpu

    def frame(n, covered=10_000_000):
        window = dict(start_ns=0,end_ns=10_000_000,operation_scheduler=dict(covered_ns=covered))
        return dict(source_id=str(n),thread_id=n,start_ns=0,end_ns=10_000_000,frame_id=n,
                    work={'in_frame':window})

    def item(n, decision, candidates):
        return dict(side='target',execution_id='1.2.3.4',observation_id=str(n),frame_id=n,
                    decision=decision,focal=frame(n),candidates=candidates)

    metric = dict(focal_ns=7_000_000,mean_ns=3_000_000,delta_ns=4_000_000,sample_count=2)
    group = dict(item(1,'comparable_group',[frame(2),frame(3)]),
                 comparison={'in_frame':dict(status='measured',scheduler={'running_ns':metric})})
    incomplete = dict(item(4,'comparable_group',[frame(5),frame(6,7_000_000)]),
                      comparison={'in_frame':dict(status='partial_scheduler',scheduler={'running_ns':metric})})
    reference = dict(item(7,'reference_only',[]),point_comparisons=[dict(frame_id=8)])
    windows = [dict(query_id=q,start_ns=0,end_ns=3_000_000) for q in ('a','b')]
    targeted = dict(shared_cpu={'7':[dict(frame_id=8,point='Record View#draw()',windows=windows)]},
        samples={q:dict(scheduler_coverage='complete',evidence={'scheduler':dict(covered_ns=3_000_000,running_ns=elapsed)})
                 for q,elapsed in [('a',2_000_000),('b',1_000_000)]})
    rows = frame_cpu_evidence(dict(rows=[group,incomplete,reference]),targeted=targeted)
    note, table = _render_frame_cpu(rows)
    assert '一对多 2 帧、仅共有点位 1 帧' in note
    assert table.count('均值 3.000（2 帧）')==2
    assert table.count('+4.000')==1
    assert '调度覆盖缺口' in table and 'Record View#draw()' in table and '+1.000' in table


def test_frame_cpu_prioritizes_measured_candidate_groups_and_replicated_shared_points():
    from perfsage.vnext.operation_ledger import _frame_cpu_highlights

    group = dict(basis='comparable_group',identity='group',frame_id=10,candidates=[2,3],
                 uncovered_ns=[0,0,0],running=dict(delta_ns=2_000_000,focal_ns=5_000_000,mean_ns=3_000_000))

    def reference(identity, target_ns):
        return dict(basis='shared_points',identity=identity,frame_id=11,points=[
            dict(point='Record View#draw()',windows=[dict(start_ns=0,end_ns=10_000_000)],
                 values=[dict(running_ns=target_ns,uncovered_ns=0),dict(running_ns=base,uncovered_ns=0)])
            for base in (1_000_000,2_000_000)])

    checks = _frame_cpu_highlights([group,dict(group,uncovered_ns=[0,1,0]),
        reference('ref1',4_000_000),reference('ref2',3_000_000),reference('mixed',1_500_000)])
    candidate, shared = checks
    assert candidate.target_count==1 and '2 个基线候选均值 3.000 ms' in candidate.html
    assert shared.target_count==2 and '3 个仅核对共有点位的目标丢帧中，2 个' in shared.html
    assert '合计多 3.000 ms' in shared.html
    assert all(item.verified_delta is None for item in checks)


def test_baseline_jank_note_counts_target_samples_and_keeps_mixed_groups_separate():
    from perfsage.vnext.operation_ledger import baseline_jank_note

    evidence = [dict(basis=basis,baseline_states=states) for basis,states in (
        ('retain',[1]), ('retain',[0]), ('comparable_group',[0,0,0]),
        ('comparable_group',[1,0]), ('shared_points',[]), ('single_control',[None]))]
    note = baseline_jank_note(evidence)
    assert '按 6 个目标丢帧样本计' in note
    assert '基线也丢帧 1 帧，基线未丢帧 2 帧（其中 1 帧的基线候选均正常）' in note
    assert '1 帧的基线候选有正常帧也有丢帧' in note
    assert '1 帧能比较部分调用，整帧对应关系待核实' in note and '1 帧的基线帧判定待核实' in note
    assert not baseline_jank_note([dict(basis='retain')])


def test_shared_point_reference_reaches_details_without_counting_a_frame_pair():
    target=dict(source_id='t',side='target',thread_id=1,start_ns=10,end_ns=50,metric_kind='jank')
    work=dict(rows=[dict(observation_id='target',side='target',frame_id=41,
        decision='reference_only',execution_id='exec',stage_index=0,candidates=[],
        status='shared_points_only',gaps=['whole_frame_identity_unverified'],
        point_comparisons=[dict(frame_id=42,points=[
            dict(point='Record View#draw()',focal_ns=2_000_000,control_ns=500_000,delta_ns=1_500_000)])])])
    operation=dict(target_count=1,baseline_count=0,count_comparison_available=True)
    ledger=comparison_ledger(operation,{'target':target},work=work)
    assert ledger['transitions']['target_only_jank']==[]
    assert ledger['gaps']['no_unique_pair']==['target']
    summary,details=render_sections(operation=operation,ranked_evidence=ledger)
    assert 'Record View#draw()' not in summary
    assert '共有点位的耗时' in details and 'Record View#draw()' in details and '+1.500 ms' in details


def test_saved_sleep_root_requires_same_blocker_and_wait():
    from perfsage.vnext.operation_ledger import attach_saved_sleep_root

    root=dict(blocker_tid=7,observed_wait_ns=85)
    conclusions=[dict(saved_sleep_root=root)]
    wake=dict(start_ns=10,end_ns=95,waker_tid=7)
    attach_saved_sleep_root(wake,conclusions)
    assert wake['saved_sleep_root']==root
    for other in (dict(start_ns=10,end_ns=96,waker_tid=7),dict(start_ns=10,end_ns=95,waker_tid=8)):
        attach_saved_sleep_root(other,conclusions)
        assert 'saved_sleep_root' not in other


def test_revised_comparison_replaces_first_summary_without_exposing_transport_field():
    from perfsage.vnext.operation_agent_summary import _attach
    from perfsage.vnext.contracts import stable_id

    identity=stable_id('operation',('App','Case','Op'))
    row=dict(app_name='App',test_scene_name='Case',atom_scene_operation='Op',
             operation_evidence=dict(summary_html='first',resources={'stage':1},
                                     frame_work_path='old-work.json',comparison_ledger_path='old-ledger.json',
                                     targeted_resources_path='old-targeted.json'))
    result=dict(overview=dict(operation_comparison=dict(rows=[row])))
    selected=[dict(operation_id=identity,rank=1)]
    revision=dict(summary_html='revised',comparison_ledger={'raw':{'target':1,'baseline':0}})
    analysis=dict(status='succeeded',operation_evidence_revision=revision)
    new=_attach(result,selected,{identity:analysis},revise=True)['overview']['operation_comparison']['rows'][0]
    assert new['operation_evidence']==dict(revision,resources={'stage':1})
    assert 'operation_evidence_revision' not in new['agent_analysis']
    assert row['operation_evidence']['summary_html']=='first'


def test_initial_measurement_runs_work_and_resources_in_execution_order(tmp_path, monkeypatch):
    from perfsage.vnext import (operation_agent_summary, operation_frame_work, operation_ledger,
                               operation_radar_work, operation_resources)

    stages=[dict(execution_id=execution,index=0,windows={execution:(10,20)}) for execution in ('a','b')]
    flow=dict(stages=stages)
    reviews=[dict(execution_id=execution,observation_id=execution) for execution in ('a','b')]
    plan=SimpleNamespace(source_inputs=SimpleNamespace(shared_store=True),directory=tmp_path,rows={})
    calls=[]

    def frame_work(plan,check,*,frame_reviews):
        execution,=(row['execution_id'] for row in frame_reviews)
        calls.append(('work',execution))
        return dict(schema='operation-frame-work-comparison/1',
                    rows=[dict(frame_reviews[0],candidates=[execution])],
                    focus_windows=[dict(execution_id=execution,stage_index=0)] if execution=='a' else [],
                    source_windows={execution:(10,20)})

    def measure(inputs,plan,local_flow,work,check,*,background,on_demand,background_stages=()):
        assert on_demand
        execution,=(stage['execution_id'] for stage in local_flow['stages'])
        assert work['rows'][0]['execution_id']==execution
        calls.append(('resource',execution))
        assert list(background_stages)==(stages[:1] if execution=='a' else [])
        scan={execution:{(execution,0):('receipt',{})}} if background_stages else {}
        return dict(pairs=[execution],samples={},shared_cpu={},stage_scan=scan)

    def compare(inputs,plan,work,measured,check):
        assert [row['execution_id'] for row in work['rows']]==['a','b']
        assert measured['pairs']==['a','b']
        calls.append(('compare',None))
        return dict(pairs=[],samples={})

    monkeypatch.setattr(operation_frame_work,'build_frame_work_comparison',frame_work)
    monkeypatch.setattr(operation_resources,'measure_targeted',measure)
    monkeypatch.setattr(operation_resources,'compare_targeted',compare)
    for renderer in ('render_file_io','render_runnable','render_resource_assessments'):
        monkeypatch.setattr(operation_resources,renderer,lambda *args: '')
    monkeypatch.setattr(operation_ledger,'frame_step_evidence',lambda *args: ([],[]))
    monkeypatch.setattr(operation_ledger,'comparison_ledger',lambda *args,**kwargs: {})
    monkeypatch.setattr(operation_ledger,'supplement_render_waits',lambda *args: None)
    monkeypatch.setattr(operation_ledger,'handoff_dependency_resources',lambda *args: None)
    monkeypatch.setattr(operation_ledger,'step_evidence',lambda *args,**kwargs: ([],[]))
    monkeypatch.setattr(operation_ledger,'attach_dependency_resources',lambda *args: None)
    monkeypatch.setattr(operation_radar_work,'collect',lambda *args,**kwargs: [])

    def background(scoped_flow, *, stage_scan):
        assert scoped_flow['stages']==stages[:1]
        assert stage_scan=={'a':{('a',0):('receipt',{})}}
        calls.append(('background','a'))
    operation_agent_summary._measure_operation_comparison(tmp_path,plan,{},flow,None,
        dict(rows=reviews),lambda:None,collect_background=background,batch_background=True)
    assert calls==[('work','a'),('resource','a'),('work','b'),('resource','b'),('compare',None),('background','a')]


def test_formal_statistics_route_runs_steps_in_order_for_an_equal_net_delta(tmp_path, monkeypatch):
    from perfsage.vnext import (operation_agent_summary, operation_evidence, operation_execution_flow, operation_ledger,
                               operation_frame_review, operation_frame_work, operation_radar, operation_radar_work,
                               operation_resources)
    from perfsage.vnext.contracts import stable_id
    import json

    operation = dict(app_name='app',test_scene_name='case',atom_scene_operation='op',target_count=13,
                     baseline_count=13,frame_count_delta=0,count_comparison_available=True)
    identity = stable_id('operation',('app','case','op'))
    facts = tmp_path/'input.jsonl'
    records = [dict(observation_id=side,source_id=side,side=side,metric_kind='jank',count=1,
                    thread_id=1,start_ns=10,end_ns=50,conclusions=[
                        dict(root_cause_id=kind,root_cause=title,impact_duration_ns=30)])
               for side,kind,title in (('target','io_blocking','主线程 I/O 阻塞'),
                                       ('baseline','cpu_supply','供给不足'))]
    facts.write_text(''.join(json.dumps(row)+'\n' for row in records),encoding='utf8')
    sources = [dict(source_id=side,side=side,test_case_name='case',test_case_execution_id='e')
               for side in ('target','baseline')]
    flow = dict(executions=[],windows={side:[(0,100)] for side in ('target','baseline')},stages=[
        dict(execution_id='e',index=0,windows={side:(0,100) for side in ('target','baseline')})])
    calls=[]
    monkeypatch.setattr(operation_execution_flow,'review_execution_flow',lambda *a,**k:flow)
    # The synthetic flow has no Trace for the separate startup-frame scan.
    monkeypatch.setattr(operation_radar,'collect_operation_captures',lambda *a,**k:[])
    monkeypatch.setattr(operation_evidence,'compare',lambda *a,**k:None)
    def background(inputs,plan,local_flow,check,*,include_frame_evidence):
        assert not include_frame_evidence
        assert local_flow['stages']==flow['stages']
        calls.append('background')
    monkeypatch.setattr(operation_resources,'collect',background)
    def review(plan,settings,check):
        assert settings is None and plan.admitted_stages==flow['stages']
        calls.append('matches')
        return [dict(observation_id='target')]
    def measure(plan,check,*,frame_reviews):
        assert frame_reviews == [dict(observation_id='target')]
        calls.append('work')
        control = dict(source_id='baseline',side='baseline',thread_id=1,start_ns=60,end_ns=80,
                       frame_id=5,state=0,observation_id=None,work={})
        return dict(schema='operation-frame-work-comparison/1',
            focus_windows=[dict(execution_id='e',stage_index=0)],rows=[
            dict(observation_id='target',side='target',decision='retain',execution_id='e',stage_index=0,
                 frame_id=4,focal=dict(plan.rows['target'],frame_id=4),candidates=[control],comparison={})])
    def resource(inputs,plan,admitted,work,check,*,background,on_demand):
        assert on_demand and background is None
        assert admitted is flow and work['rows'][0]['candidates'][0]['frame_id']==5
        calls.append('targeted')
        return dict(schema='operation-targeted-resources/1',pairs=[],samples={})
    monkeypatch.setattr(operation_frame_review,'review_operation_frames',review)
    monkeypatch.setattr(operation_frame_work,'build_frame_work_comparison',measure)
    monkeypatch.setattr(operation_ledger,'supplement_render_waits',lambda *a:calls.append('render_wait'))
    monkeypatch.setattr(operation_radar_work,'collect',lambda *a,**k:calls.append('radar_wait') or [])
    monkeypatch.setattr(operation_resources,'collect_targeted',resource)
    context=SimpleNamespace(run=tmp_path,manifest=dict(sources=sources,config={}))
    result=dict(overview=dict(operation_comparison=dict(status='available',rows=[operation])))
    def publish_first(snapshot):
        [row]=snapshot['overview']['operation_comparison']['rows']
        assert row['operation_statistics']['retained_statistics']
        assert '13 比 13' in row['operation_evidence']['summary_html']
        assert 'comparison_ledger' not in row['operation_evidence']
        calls.append('first_report')
    output=operation_agent_summary._attach_statistics(context,result,[dict(operation,operation_id=identity)],
        {identity:(facts,2)},lambda:None,investigate=True,allow_trace=False,publish_first=publish_first)
    assert calls==['first_report','matches','work','render_wait','radar_wait','targeted','background']
    evidence=output['overview']['operation_comparison']['rows'][0]['operation_evidence']
    assert evidence['comparison_ledger']['raw']=={'target':13,'baseline':13}
    assert evidence['comparison_ledger']['transitions']['target_only_jank']
    assert '13 比 13' in evidence['summary_html'] and '丢帧对账' in evidence['details_html']
    assert '主线程 I/O 阻塞' not in evidence['summary_html']
    assert '供给不足</strong>' not in evidence['summary_html']
    assert any(group['statistics']['baseline_comparison']['frame_delta']==1
               for group in evidence['preanalysis_statistics'])
    assert select(output['overview'])[0]['operation_id']==identity


def test_investigation_adds_only_native_observations_in_exact_admitted_ranges():
    stage = dict(execution_id='e', index=2, windows={'t':(10,20), 'b':(100,120)})
    ledger = comparison_ledger(dict(target_count=13,baseline_count=13),{})
    evidence = dict(execution_flow=dict(stages=[stage]),comparison_ledger=ledger,details_html='')
    target = dict(side='target',source_id='t',start_ns=10,end_ns=20,incomplete=False,counts={'jank':2})
    baseline = dict(side='baseline',source_id='b',start_ns=100,end_ns=120,incomplete=False,counts={'jank':1})
    partial = dict(comparable_stage=True,sides=[target,dict(baseline,incomplete=True)])
    wrong = dict(comparable_stage=True,sides=[target,dict(baseline,start_ns=110)])
    assert revise_native_stage_observations(evidence,{'partial':partial,'wrong':wrong}) is evidence
    revised = revise_native_stage_observations(evidence,{'ok':dict(comparable_stage=True,sides=[target,baseline])})
    assert revised['summary_revision']==2 and revised['comparison_ledger']['raw']==ledger['raw']
    assert revised['comparison_ledger']['attributed_target_frames']==[]
    assert '丢帧记录为目标 2、基线 1' in revised['details_html']


def test_partial_scheduler_uses_native_conservative_lower_bound_only_for_unique_pairs(monkeypatch):
    from perfsage.vnext import operation_ledger
    def frame(identity,source,side,state):
        observation = dict(start_ns=10,end_ns=30,operation_scheduler={'covered_ns':18},operation_state_slices=[])
        return dict(observation_id=identity,source_id=source,side=side,thread_id=1,start_ns=10,end_ns=30,
                    frame_id=99,state=state,work=dict(in_frame=observation))
    target = frame('target','t','target',1)
    baseline = frame('baseline','b','baseline',1)
    plan = SimpleNamespace(rows={'target':target,'baseline':baseline},reviews={},
                           sources={'t':{'platform':'guest'},'b':{'platform':'guest'}})
    row = dict(observation_id='target',focal=target,side='target',candidates=[baseline],decision='retain',
               execution_id='e',stage_index=1,comparison=dict(in_frame=dict(status='partial_scheduler')))
    def compare(left,right,**kwargs):
        assert left['unmeasured_ns']==right['unmeasured_ns']==2
        return dict(state={'metric':'running_ns'},increases=[dict(name='traversal',target={'running_ns':15},
            baseline={'running_ns':5},min_delta_ns=8)])
    monkeypatch.setattr(operation_ledger,'compare_windows',compare)
    _, evidence = step_evidence(plan,work=dict(rows=[row]))
    assert evidence[0]['delta_ns']==8 and evidence[0]['comparison']['conservative']
    _, evidence = step_evidence(plan,work=dict(rows=[dict(row,decision='comparable_group')]))
    assert evidence==[]
