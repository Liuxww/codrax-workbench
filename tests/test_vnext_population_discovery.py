from perfsage.vnext.population_discovery import discover
from perfsage.vnext.representative_selection import select as select_representatives
from perfsage.vnext.task_graph import build as build_task_graph


def _row(identity,duration_ms=10,state='running',leaf='measure',kind='single_side_robust'):
    states={'running':0,'runnable':0,'sleep':0,'d':0,'io':0};states[state]=duration_ms*1_000_000
    return {'observation_id':identity,'source_id':'trace-'+identity,'side':'target','metric_kind':'jank',
        'scope':{'application':'reader'},'start_ns':0,'end_ns':duration_ms*1_000_000,
        'selection':{'selected':True,'kind':kind},
        'result':{'states_ns':states,'functions':[{'id':1,'parent_id':None,'name':leaf,
                   'start_ns':0,'end_ns':duration_ms*1_000_000,
                   'states_ns':{'running':duration_ms*1_000_000}}]}}


def test_population_discovery_expands_repeated_clue_and_defers_mild_singleton():
    rows=[_row('a',10),_row('b',11),_row('c',10,'sleep','draw')]
    result=discover(rows)
    assert result['target_population']==3
    assert result['investigate_observation_ids']==['a','b']
    assert result['deferred_observation_ids']==['c']
    repeated=next(row for row in result['candidates'] if row['affected_frames']==2)
    assert repeated['reasons']==['repeated_population_clue']


def test_population_discovery_never_prunes_explicit_target_jank():
    rows=[_row('a',10,kind='external_metric'),_row('b',11,'sleep','draw',kind='external_metric')]
    result=discover(rows)
    assert result['investigate_observation_ids']==['a','b']
    assert result['deferred_frames']==0


def test_representatives_follow_population_eligibility():
    rows=[_row('a',10),_row('b',11),_row('c',10,'sleep','draw')]
    discovery=discover(rows)
    plan=select_representatives(rows,eligible_observation_ids=discovery['investigate_observation_ids'])
    assert plan['selected_target_frames']==2
    assert all('c' not in group['member_observation_ids'] for group in plan['groups'])


def test_task_graph_exposes_population_discovery_before_representatives():
    discovery={'candidates':[{}],'target_population':3,'investigation_frames':2,
               'deferred_frames':1,'coverage_ratio':.6667}
    deep_plan={'representative_target_ids':['a'],'supported_representative_ids':['a'],
               'validation_target_ids':['a','b'],'deferred_target_ids':['c']}
    graph=build_task_graph([],[],[],[],[],population_discovery=discovery,
                           deep_investigation_plan=deep_plan)
    nodes={row['kind']:row for row in graph['nodes']}
    assert nodes['discover_population_anomalies']['deferred_frames']==1
    edge=next(row for row in graph['edges'] if row['target']==nodes['select_representatives']['id'])
    assert edge['source']==nodes['discover_population_anomalies']['id']
    assert nodes['deep_investigation']['representative_targets']==1
    assert nodes['deep_investigation']['validation_targets']==2
    assert nodes['deep_investigation']['deferred_targets']==1
