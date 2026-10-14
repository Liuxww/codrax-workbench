from copy import deepcopy

from perfsage.vnext.engine import _attach_pair_comparison as attach_measurements
from perfsage.analysis.paired import investigate_pair, attach_pair_investigations
from perfsage.vnext.paired_frame_report import project_causes, conclusion_mode


def _attach_pair_comparison(target,baseline,**kwargs):
    attach_measurements(target,baseline)
    attach_pair_investigations([target,baseline],**kwargs)


def finding(identity, duration, running, name='work'):
    return dict(observation_id=identity, metric_kind='jank' if identity=='t' else 'jank_reference',
        thread_id=7, start_ns=0, end_ns=duration, scope={'platform':'aosp'}, result=dict(
            unknown_ns=0, states_ns=dict(running=running, sleep=duration-running),
            functions=[dict(id=identity, parent_id=None, name=name, start_ns=0, end_ns=duration,
                            complete=True, scheduler_coverage_complete=True,
                            states_ns=dict(running=running, sleep=duration-running))],
            resource_context=dict(target_running_intervals=[dict(start_ns=0,end_ns=running)])))


def test_pair_investigates_raw_cpu_delta_without_consuming_existing_conclusions():
    target=finding('t',100_000_000,100_000_000)
    baseline=finding('b',5_000_000,5_000_000)
    target['hypotheses']=[dict(mechanism='unknown')]
    baseline['hypotheses']=[dict(mechanism='unknown')]
    original=deepcopy(target['hypotheses'])
    _attach_pair_comparison(target,baseline)
    investigation=target['comparison']['investigation']
    assert investigation['status']=='explained'
    assert investigation['causes'][0]['impact_duration_ms']==95
    assert investigation['causes'][0]['root_cause']=='work执行增加'
    assert target['hypotheses']==original
    assert conclusion_mode(project_causes(target,{}))=='difference'


def test_pair_recomputes_raw_deltas_when_comparison_is_absent_or_stale():
    target=finding('t',100_000_000,100_000_000)
    baseline=finding('b',5_000_000,5_000_000)
    for comparison in ({},{'status':'paired','state_delta_ns':{'running':-1},
                          'function_deltas':[]}):
        target['comparison']=comparison
        original=deepcopy(target)
        outcome=investigate_pair(target,baseline)
        assert outcome['causes'][0]['root_cause']=='work执行增加'
        assert outcome['explained_ns']==95_000_000
        assert outcome['investigation_order']==['running']
        assert outcome['state_comparison'][0]['delta_ns']==95_000_000
        assert target==original


def test_pair_raw_measurements_and_root_investigation_share_only_fact_columns(monkeypatch):
    from perfsage.analysis import core
    from perfsage.analysis.decision_kernel import supports
    import pytest
    if not supports('perfsage_measure_analysis_scopes'):pytest.skip('native measurement unavailable')
    target=finding('t',100_000_000,100_000_000);baseline=finding('b',5_000_000,5_000_000)
    before=deepcopy((target,baseline));packets=[];original=core._function_buffers
    def tracked(packet):packets.append(packet);return original(packet)
    monkeypatch.setattr(core,'_function_buffers',tracked)
    result=investigate_pair(target,baseline)
    assert result['status']=='explained' and result['explained_ns']==95_000_000
    assert (target,baseline)==before and type(target['result']['functions']) is list
    from perfsage.analysis import paired_frame_kernel
    if paired_frame_kernel.available():
        # Measurements have not returned while root inputs are prepared. The
        # C++ entry binds their eligible groups internally; Python still borrows
        # the exact same immutable call and scheduler columns, not a repack.
        assert len(packets)==3
        assert packets[2].calls is packets[0].calls
        assert packets[2].scheduler is packets[0].scheduler
    else:
        measured=[packet for packet in packets if packet.measured_loads is None]
        investigated=[packet for packet in packets if packet.measured_loads is not None]
        assert len(measured)==2 and investigated
        assert any(packet.calls is measured[0].calls and packet.measured_loads is not None for packet in investigated)


def test_pair_investigates_largest_state_delta_first_not_fixed_state_order(monkeypatch):
    import perfsage.analysis.paired as paired
    target=finding('t',100_000_000,30_000_000)
    baseline=finding('b',10_000_000,10_000_000)
    visited=[]
    original=paired.analyze_observation
    def analyze(*args,**kwargs):
        visited.append(kwargs['selected_state'])
        return original(*args,**kwargs)
    monkeypatch.setattr(paired,'analyze_observation',analyze)
    project=paired._project_pair_observation
    def project_root(observation,facts,constraints,policy,selected_state):
        if observation.get('_pair_candidate_threshold') is not None:visited.append(selected_state)
        return project(observation,facts,constraints,policy,selected_state)
    monkeypatch.setattr(paired,'_project_pair_observation',project_root)
    outcome=paired.investigate_pair(target,baseline)
    assert visited==['sleep','running']
    assert outcome['investigation_order']==visited


def test_root_candidate_does_not_hide_concrete_running_difference():
    target=finding('t',100_000_000,100_000_000,'Choreographer#doFrame 101')
    baseline=finding('b',5_000_000,5_000_000,'Choreographer#doFrame 201')
    target['result']['functions'].append(dict(id='leaf',parent_id='t',name='newWork',
        start_ns=60_000_000,end_ns=100_000_000,states_ns={'running':40_000_000},
        complete=True,scheduler_coverage_complete=True))
    # Root exclusive work is 60 ms (the largest candidate); the concrete child
    # still explains 40 ms of this raw Running increase.
    outcome=investigate_pair(target,baseline)
    assert outcome['causes'][0]['root_cause']=='newWork执行增加'
    assert outcome['causes'][0]['impact_duration_ms']==40


def test_supply_delta_compares_measured_baseline_supply_not_all_running(monkeypatch):
    import perfsage.analysis.paired as paired
    from perfsage.analysis import rules
    target=finding('t',100_000_000,100_000_000)
    baseline=finding('b',50_000_000,50_000_000)
    projection=lambda *args,**kwargs:([
        dict(mechanism='cpu_supply',status='supported',state='running',
             supply_counterfactual={'impact_duration_ns':30_000_000})],[],None)
    monkeypatch.setattr(paired,'analyze_observation',projection)
    monkeypatch.setattr(rules,'_project_observation',projection)
    monkeypatch.setattr(paired,'_observe_running_supply',lambda *args,**kwargs:
        dict(coverage_ratio=1,impact_duration_ns=2_000_000))
    cause=paired.investigate_pair(target,baseline)['causes'][0]
    assert cause['impact_duration_ms']==28
    # Incomplete baseline frequency evidence must still use the conservative
    # state bound, not silently treat absent frequencies as no supply delay.
    monkeypatch.setattr(paired,'_observe_running_supply',lambda *args,**kwargs:
        dict(coverage_ratio=.2,impact_duration_ns=0))
    assert paired.investigate_pair(target,baseline)['causes']==[]


def test_gc_requires_scheduler_intersection_and_uses_baseline_upper_bound():
    target=finding('t',200_000_000,10_000_000,'GC: Wait For Completion Alloc')
    baseline=finding('b',5_000_000,3_000_000)
    target['result']['functions'][0]['state_intervals_ns']={'sleep':[(10_000_000,200_000_000)]}
    _attach_pair_comparison(target,baseline)
    cause=target['comparison']['investigation']['causes'][0]
    assert cause['root_cause']=='GC完成等待增加'
    assert cause['impact_duration_ms']==188
    assert target['comparison']['investigation']['status']=='partial'
    assert target['comparison']['investigation']['unexplained_ns']==7_000_000
    target['result']['functions'][0].pop('state_intervals_ns')
    _attach_pair_comparison(target,baseline)
    assert target['comparison']['investigation']['causes']==[]


def test_missing_scheduler_cannot_promote_a_wall_time_difference():
    target=finding('t',100_000_000,100_000_000)
    baseline=finding('b',5_000_000,5_000_000)
    baseline['result']['unknown_ns']=5_000_000
    _attach_pair_comparison(target,baseline)
    assert target['comparison']['investigation']['status']=='unexplained'


def test_nested_calls_are_exclusive_and_cannot_double_count_regression():
    target=finding('t',100_000_000,100_000_000,'wrapper')
    baseline=finding('b',5_000_000,5_000_000,'wrapper')
    for row in (target,baseline):
        f=dict(row['result']['functions'][0],id='leaf',parent_id=row['observation_id'],name='leaf')
        row['result']['functions'].append(f)
    _attach_pair_comparison(target,baseline)
    outcome=target['comparison']['investigation']
    assert len(outcome['causes'])==1
    assert outcome['causes'][0]['root_cause']=='leaf执行增加'
    assert outcome['explained_ns']==95_000_000


def test_small_or_non_regression_pair_falls_back():
    for duration in (4_000_000,5_200_000):
        target=finding('t',duration,duration)
        baseline=finding('b',5_000_000,5_000_000)
        _attach_pair_comparison(target,baseline)
        assert conclusion_mode(target['comparison']['investigation']['causes'])=='target'


def test_custom_policy_and_constraints_are_respected():
    target=finding('t',100_000_000,100_000_000)
    baseline=finding('b',5_000_000,5_000_000)
    _attach_pair_comparison(target,baseline, constraints={'exclude_mechanisms':['function_load']})
    assert target['comparison']['investigation']['causes']==[]
    assert investigate_pair(target,baseline,policy={'mechanism_min_impact_ms':150})['causes']==[]


def test_marker_projection_is_thread_and_interval_specific():
    target=finding('t',100_000_000,100_000_000)
    baseline=finding('b',5_000_000,5_000_000)
    _attach_pair_comparison(target,baseline)
    charts={'target':dict(start_ns=0,tracks=[
        dict(kind='slice',thread_key='7',events=[dict(id='real',name='work',start_ms=0,end_ms=100)]),
        dict(kind='slice',thread_key='8',events=[dict(id='unrelated',name='work',start_ms=0,end_ms=100)])])}
    project_causes(target,charts)
    assert [m['id'] for m in charts['target']['evidence_events']]==['real']


def test_frame_root_alone_and_incomplete_markers_are_not_causes():
    for name in ('Choreographer#doFrame 101','work'):
        target=finding('t',100_000_000,100_000_000,name)
        baseline=finding('b',5_000_000,5_000_000,name)
        if name=='work':target['result']['functions'][0]['marker_complete']=False
        _attach_pair_comparison(target,baseline)
        assert target['comparison']['investigation']['causes']==[]


def test_unselected_pair_is_not_promoted_and_cancellation_propagates():
    import pytest
    target=finding('t',100_000_000,100_000_000)
    baseline=finding('b',5_000_000,5_000_000)
    target['selection']={'selected':False}
    _attach_pair_comparison(target,baseline)
    assert target['comparison']['investigation']['status']=='not_investigated'
    def cancel():raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError,match='cancelled'):
        attach_pair_investigations([target,baseline],check_cancel=cancel)


def test_production_engine_joint_investigation_reaches_report(tmp_path,monkeypatch):
    from perfsage.vnext.engine import create_run,analyze_run
    from perfsage.vnext.legacy_report_adapter import adapt
    from perfsage.vnext import legacy_frame_matching
    monkeypatch.setenv('PERFSAGE_DISABLE_NATIVE','1')
    def match(self,target,baseline,selected,*events):
        return [dict(alignment=dict(matches=[dict(
            target_frame_key=target[0]['trace_path_id']+'::'+target[0]['function_name'],
            baseline_frame_key=baseline[0]['trace_path_id']+'::'+baseline[0]['function_name'],score=.9,quality='high')]))]
    monkeypatch.setattr(legacy_frame_matching.InteractionFrameMatcher,'match_target_frames',match)
    def trace(path,duration,frame):
        path.write_text('test.app-10 ( 10) [000] .... 1.000000: sched_switch: prev_pid=0 prev_state=R ==> next_pid=10\n'
            'test.app-10 ( 10) [000] .... 1.010000: print: B|10|Choreographer#doFrame %d\n' % frame+
            'test.app-10 ( 10) [000] .... 1.011000: print: B|10|RV OnLayout\n'+
            'test.app-10 ( 10) [000] .... %.6f: print: E\n' % (1.01+duration-.001)+
            'test.app-10 ( 10) [000] .... %.6f: print: E\n' % (1.01+duration)+
            'test.app-10 ( 10) [000] .... %.6f: sched_switch: prev_pid=10 prev_state=S ==> next_pid=0\n' % (1.011+duration),encoding='utf-8')
    target=tmp_path/'target.ftrace';baseline=tmp_path/'baseline.ftrace'
    trace(target,.05,101);trace(baseline,.01,201)
    run=create_run([target],tmp_path/'workspace',baseline=[baseline],jank_mode='frame_duration',
                   workers=1,backend='python',tool_dir=tmp_path/'missing-tools')
    result=analyze_run(run,workers=1)
    frame=adapt(result)['frame']['items'][0]
    assert frame['conclusion_mode']=='difference'
    assert frame['difference_results'][0]['root_cause']=='RV OnLayout执行增加'
    assert frame['difference_results'][0]['impact_duration_ms']==40
    assert frame['baseline']['frame_display_name']=='doFrame 201'
