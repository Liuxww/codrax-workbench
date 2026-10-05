from perfsage.vnext.cross_frame import discover,attach_explanations
from perfsage.vnext.external_frames import resolve
from perfsage.vnext.application_scope import infer,build_resource_lenses
from perfsage.vnext.representative_selection import select as select_representatives
from perfsage.vnext.hypothesis_validation import validate as validate_hypotheses
from perfsage.vnext.impact_attribution import build as build_impact_attribution


def _observation(identity,start,state='running',function='measure',side='target'):
    states={'running':0,'runnable':0,'sleep':0,'d':0,'io':0};states[state]=8_000_000
    return {'observation_id':identity,'source_id':'trace-a','side':side,'metric_kind':'jank',
        'scope':{'application':'reader','operation':'scroll','do_frame_vsync_id':start},
        'start_ns':start,'end_ns':start+10_000_000,
        'result':{'states_ns':states,'functions':[{'id':1,'parent_id':None,'name':function,
                  'states_ns':{'running':4_000_000}}]}}


def test_cross_frame_carries_concrete_cause_across_frames_and_rejects_state_clues():
    rows=[_observation('a',1),_observation('b',20_000_000),_observation('c',40_000_000,'sleep','draw')]
    for row in rows[:2]:
        row['hypotheses']=[{'mechanism':'function_load','status':'supported','function':'measure',
                            'function_detail':{'name':'measure','exclusive_running_ns':4_000_000}}]
    rows[2]['hypotheses']=[]
    patterns=discover(rows)
    assert len(patterns)==1
    pattern=patterns[0]
    assert pattern['kind']=='repeated_root_cause'
    assert pattern['title']=='measure高负载'
    assert pattern['affected_observation_ids']==['a','b']
    assert pattern['explanation']['supported_frames']==2
    assert all('state' not in item['kind'] for item in patterns)


def test_external_frame_number_is_resolved_from_perfsage_trace_facts():
    records=[{'metric_id':'m','side':'target','scope':{},'locations':[
        {'trace_id':'trace-a','frame_id_kind':'vsync_id','frame_id':42}]}]
    raw={'functions':{'10':[{'name':'Choreographer#doFrame 42','start_ns':100,'end_ns':200}]}}
    parsed=[({'source_id':'source-a','path':'C:/traces/trace-a.ftrace','side':'target'},raw,{})]
    audit=resolve(records,parsed)
    location=records[0]['locations'][0]
    assert (location['start'],location['end'],location['thread_id'])==(100,200,10)
    assert audit[0]['status']=='resolved'


def test_unresolved_external_frame_is_non_fatal_and_auditable():
    records=[{'metric_id':'m','side':'target','scope':{},'locations':[
        {'trace_id':'trace-a','frame_id':999}]}]
    raw={'functions':{'10':[{'name':'Choreographer#doFrame 42','start_ns':100,'end_ns':200}]}}
    audit=resolve(records,[({'source_id':'source-a','path':'trace-a.ftrace','side':'target'},raw,{})])
    assert audit[0]['status']=='unresolved'
    assert 'start' not in records[0]['locations'][0]


def test_cross_frame_does_not_publish_duration_or_state_shift_without_root_cause():
    rows=[_observation('a',1),_observation('b',20_000_000)]
    for row in rows:
        row['comparison']={'status':'paired','duration_delta_ns':5_000_000,
                           'state_delta_ns':{'runnable':3_000_000}}
    assert discover(rows,has_baseline=True)==[]


def test_cross_frame_requires_reproduction_in_more_than_one_frame():
    rows=[_observation('a',1),_observation('b',20_000_000)]
    rows[0]['hypotheses']=[{'mechanism':'lock_contention','status':'supported',
                            'wait_detail':{'caller':'mutex_lock+0x10','impact_duration_ns':5_000_000}}]
    rows[1]['hypotheses']=[]
    assert discover(rows)==[]


def test_application_is_discovered_from_frame_thread_and_resources_are_aggregated():
    rows=[_observation('a',1),_observation('b',20_000_000)]
    for row in rows:
        row['scope'].pop('application',None)
        row['result']['thread_name']='com.demo.app'
        row['result']['resource_context']={'top_running_threads':[
            {'thread_id':20,'thread_name':'worker-1','equivalent_running_ns':2_000_000}]}
    infer(rows)
    assert all(row['scope']['application']=='com.demo.app' for row in rows)
    findings=[dict(row,hypotheses=[{'mechanism':'function_load','status':'supported',
        'function':'measure','supply_counterfactual':{'supply_ratio':.8}}]) for row in rows]
    lenses=build_resource_lenses(findings)
    high=next(row for row in lenses if row['lens']=='high_load_threads')
    assert high['scope_key']==['com.demo.app']
    assert high['comparison_rows'][0]['target_value']==4.0
    supply=next(row for row in lenses if row['lens']=='compute_supply')
    assert supply['comparison_rows'][0]['target_value']==.8


def test_representative_selection_is_order_stable_and_selects_typical_and_severe():
    rows=[]
    for identity,start,duration in [('a',1,10_000_000),('b',20_000_000,11_000_000),
                                    ('c',40_000_000,30_000_000)]:
        row=_observation(identity,start);row['end_ns']=start+duration
        row['selection']={'selected':True}
        rows.append(row)
    first=select_representatives(rows);second=select_representatives(list(reversed(rows)))
    assert first==second
    roles={row['role']:row['observation_id'] for row in first['groups'][0]['representatives']}
    assert roles['typical']=='b'
    assert roles['severe']=='c'


def test_iterative_validation_uses_representatives_then_residuals_and_accounts_all_frames():
    rows=[_observation('a',1),_observation('b',20_000_000),_observation('c',40_000_000,'d','lock')]
    for row in rows:row['selection']={'selected':True}
    load={'mechanism':'function_load','status':'supported','function':'measure',
          'function_detail':{'name':'measure','exclusive_running_ns':4_000_000}}
    lock={'mechanism':'lock_contention','status':'supported',
          'wait_detail':{'caller':'mutex_lock+0x10','impact_duration_ns':3_000_000}}
    rows[0]['hypotheses']=[load];rows[1]['hypotheses']=[load];rows[2]['hypotheses']=[lock]
    plan={'representative_observation_ids':['a','c']}
    result=validate_hypotheses(rows,plan,max_rounds=3)
    assert result['explained_target_frames']==3
    assert result['unexplained_target_observation_ids']==[]
    assert {row['title'] for row in result['hypotheses']}=={'measure高负载','mutex_lock锁竞争'}
    assert result['rounds'][-1]['stop_reason']=='all_target_jank_explained'


def test_iterative_validation_keeps_missing_evidence_unexplained():
    rows=[_observation('a',1),_observation('b',20_000_000)]
    for row in rows:row['selection']={'selected':True};row['hypotheses']=[]
    result=validate_hypotheses(rows,{'representative_observation_ids':['a']},max_rounds=2)
    assert result['explained_target_frames']==0
    assert result['unexplained_target_observation_ids']==['a','b']
    assert result['rounds'][-1]['stop_reason']=='no_new_hypothesis_or_coverage'


def test_deep_absence_without_complete_check_remains_insufficient():
    rows=[_observation('a',1),_observation('b',20_000_000)]
    for row in rows:row['selection']={'selected':True};row['hypotheses']=[]
    rows[0]['hypotheses']=[{'mechanism':'function_load','status':'supported','function':'measure',
        'function_detail':{'name':'measure','exclusive_running_ns':4_000_000}}]
    rows[1]['analysis_depth']='deep';rows[1]['result']['unknown_ns']=0
    rows[1]['result']['continuation']={'completed_coverage':{'event_families_complete':True},
                                       'quality_gaps':[]}
    result=validate_hypotheses(rows,{'representative_observation_ids':['a']},max_rounds=1)
    hypothesis=result['hypotheses'][0]
    assert hypothesis['validation_complete'] is False
    assert hypothesis['target_unassessed_observation_ids']==['b']
    assert next(row for row in result['matrix'] if row['observation_id']=='b')['status']=='insufficient'


def test_residual_round_samples_each_unexplained_state_branch_before_stopping():
    rows=[_observation('seed',1),_observation('sleep',20_000_000,'sleep','draw'),
          _observation('lock',40_000_000,'d','lock')]
    for row in rows:row['selection']={'selected':True};row['hypotheses']=[]
    rows[0]['hypotheses']=[{'mechanism':'function_load','status':'supported','function':'measure',
        'function_detail':{'name':'measure','exclusive_running_ns':4_000_000}}]
    rows[2]['hypotheses']=[{'mechanism':'lock_contention','status':'supported',
        'wait_detail':{'caller':'mutex_lock','impact_duration_ns':3_000_000}}]
    result=validate_hypotheses(rows,{'representative_observation_ids':['seed']},max_rounds=3)
    assert set(result['rounds'][1]['seed_observation_ids'])=={'sleep','lock'}
    assert any(row['title']=='mutex_lock锁竞争' for row in result['hypotheses'])


def test_impact_attribution_uses_unions_and_does_not_double_count_overlap():
    findings=[
        {'observation_id':'t1','side':'target','comparison':{'baseline_observation_id':'b1'}},
        {'observation_id':'t2','side':'target','comparison':{'baseline_observation_id':'b2'}},
        {'observation_id':'b1','side':'baseline'}, {'observation_id':'b2','side':'baseline'}]
    for row in findings:
        row.update(metric_kind='jank',selection={'selected':True})
    validation={'target_jank_frames':2,'unexplained_target_observation_ids':[],
        'hypotheses':[{'id':'h1','title':'A','mechanism':'function_load','signature_key':'a'},
                      {'id':'h2','title':'B','mechanism':'io_blocking','signature_key':'b'}],
        'matrix':[
            {'hypothesis_id':'h1','observation_id':'t1','side':'target','status':'supported','impact_duration_ns':10},
            {'hypothesis_id':'h1','observation_id':'t2','side':'target','status':'supported','impact_duration_ns':5},
            {'hypothesis_id':'h1','observation_id':'b1','side':'baseline','status':'supported','impact_duration_ns':3},
            {'hypothesis_id':'h2','observation_id':'t2','side':'target','status':'supported','impact_duration_ns':8},
            {'hypothesis_id':'h2','observation_id':'b2','side':'baseline','status':'refuted','impact_duration_ns':0}]}
    result=build_impact_attribution(findings,validation)
    assert result['explained_union_frames']==2
    assert result['overlap_frames']==1
    assert result['accounting_complete'] is True
    first=next(row for row in result['problems'] if row['hypothesis_id']=='h1')
    assert (first['new_frames'],first['persistent_frames'],first['exclusive_frames'],first['overlap_frames'])==(0,1,1,1)
    assert first['unknown_transition_frames']==1
    assert result['primary_assignment']['t2']=='h2'
