from perfsage.vnext.cross_frame import discover,attach_explanations
from perfsage.vnext.hypothesis_validation import validate as validate_hypotheses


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


