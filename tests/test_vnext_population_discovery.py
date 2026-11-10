from perfsage.vnext.task_graph import build as build_task_graph


def _row(identity,duration_ms=10,state='running',leaf='measure',kind='single_side_robust'):
    states={'running':0,'runnable':0,'sleep':0,'d':0,'io':0};states[state]=duration_ms*1_000_000
    return {'observation_id':identity,'source_id':'trace-'+identity,'side':'target','metric_kind':'jank',
        'scope':{'application':'reader'},'start_ns':0,'end_ns':duration_ms*1_000_000,
        'selection':{'selected':True,'kind':kind},
        'result':{'states_ns':states,'functions':[{'id':1,'parent_id':None,'name':leaf,
                   'start_ns':0,'end_ns':duration_ms*1_000_000,
                   'states_ns':{'running':duration_ms*1_000_000}}]}}








def test_task_graph_routes_all_jank_directly_to_deep_investigation():
    discovery={'candidates':[{}],'target_population':3,'investigation_frames':2,
               'deferred_frames':1,'coverage_ratio':.6667}
    deep_plan={'representative_target_ids':['a'],'supported_representative_ids':['a'],
               'validation_target_ids':['a','b'],'deferred_target_ids':['c']}
    graph=build_task_graph([],[],[],[],[],population_discovery=discovery,
                           deep_investigation_plan=deep_plan)
    nodes={row['kind']:row for row in graph['nodes']}
    assert nodes['discover_population_anomalies']['deferred_frames']==1
    edge=next(row for row in graph['edges'] if row['target']==nodes['deep_investigation']['id'])
    assert edge['source']==nodes['discover_population_anomalies']['id']
    assert 'select_representatives' not in nodes
    assert nodes['deep_investigation']['planned_targets']==1
    assert nodes['deep_investigation']['validation_targets']==2
    assert nodes['deep_investigation']['deferred_targets']==1
