from perfsage.case_scope_scan import scoped_scan
from perfsage.active_diagnosis import ActiveDiagnosisOrchestrator
from perfsage.analysis_state import AnalysisState
from perfsage.analysis_task_graph import AnalysisNode, AnalysisTaskGraph


def prepared():
    rows = [dict(app_name='app', test_scene_name='case', test_scene_trial_id=trial,
                 operation_ordinal=op, function_name=str(i), trace_path_id=trial,
                 kernel_time=i*16000, function_cost=30, is_display=True)
            for trial in ('1','2') for op, i in ((1,1),(1,2),(2,100),(2,101))]
    data = {'scope': {'app_name':'app','test_scene_name':'case'}, 'matches': {}}
    for side in ('target','baseline'):
        current = rows if side == 'target' else []
        data.update({side+'_frames':current,side+'_jank':current[:1],side+'_events':[],side+'_operations':[],
                     side+'_by_key':{r['trace_path_id']+'::'+r['function_name']:r for r in current},
                     side+'_jank_keys':{r['trace_path_id']+'::'+r['function_name'] for r in current[:1]}})
    return data


def test_timeline_isolated_and_normal_frames_not_queried():
    scan = scoped_scan(ActiveDiagnosisOrchestrator(analysis_mode='optimization'), prepared())
    assert len(scan['scopes']) == 4
    assert all(s['target']['max_interval_ms'] == 16 for s in scan['scopes'])
    assert all(set(h['query_frame_keys']) <= {'1::1'} for h in scan['hypotheses'])
    assert len({h['hypothesis_id'] for h in scan['hypotheses']}) == len(scan['hypotheses'])


def test_no_target_jank_scopes_keep_statistics_without_discovery(monkeypatch):
    import perfsage.case_scope_scan as module
    calls=[]
    original=module.scan_directions
    def checked(local,*args):
        assert local['target_jank_keys']
        calls.append(1)
        return original(local,*args)
    monkeypatch.setattr(module,'scan_directions',checked)
    scan=scoped_scan(ActiveDiagnosisOrchestrator(analysis_mode='optimization'),prepared())
    assert len(calls)==1
    skipped=[s for s in scan['scopes'] if s['investigation_status']=='statistics_only_no_target_jank']
    assert len(skipped)==3
    assert all(s['target']['frame_count']==2 and not s['directions'] and not s['interval_findings'] for s in skipped)
    assert all(set(h['impact_candidate_frame_keys']) <= {'1::1'} for h in scan['hypotheses'])


def test_strategy_owns_routing_and_step_cannot_override(tmp_path):
    state = AnalysisState(tmp_path/'s.db','test')
    nodes = [AnalysisNode('a','a',lambda c: {'context':c,'next':'b'}),
             AnalysisNode('b','b',lambda c: {'context':c})]
    graph = AnalysisTaskGraph(nodes,state,routes={'a':('b',)})
    assert graph.run('p','a',{})['stop_reason'] == 'node_failed:ValueError'


def test_static_route_never_calls_selector(tmp_path):
    def forbidden(*args):
        raise AssertionError('explicit next must not call model')
    nodes = [AnalysisNode('a','a',lambda c: {'context':dict(c,a=True)}),
             AnalysisNode('b','b',lambda c: {'context':dict(c,b=True)})]
    graph = AnalysisTaskGraph(nodes,AnalysisState(tmp_path/'s.db','test'),forbidden,routes={'a':('b',)})
    assert graph.run('p','a',{})['context'] == {'a':True,'b':True}


def test_interval_observation_drives_both_tree_routes(monkeypatch):
    import perfsage.case_scope_scan as module
    def intervals(local,scope,mode):
        keys=sorted(local['target_jank_keys'])
        return [dict(problem_id='interval',title='event interval change',
                     impact={'affected_frame_keys':keys})] if keys else []
    monkeypatch.setattr(module,'interval_findings',intervals)
    scan=scoped_scan(ActiveDiagnosisOrchestrator(analysis_mode='optimization'),prepared())
    steps=[h for h in scan['hypotheses'] if h['kind']=='interval_investigation']
    assert {h['evidence_plan']['fact_type'] for h in steps}=={'frame_call_tree','frame_wakeup_tree'}
    assert all(h['query_frame_keys']==['1::1'] for h in steps)
