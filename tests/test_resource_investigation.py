from perfsage.resource_investigation import resource_hypotheses, inspect_unpaired_targets


def fixture():
    scope = dict(app_name='app', test_scene_name='case', test_scene_trial_id='1', operation_ordinal=1)
    data = dict(target_jank_keys={'t'}, target_by_key={'t':scope}, matches={'t':{'baseline_frame_key':'b'}})
    observations = [dict(side=side, frame_key=key, available=['io','caller','load','priority'],
        values=[dict(kind='io',name='cache.db',value=count),
                dict(kind='priority',name='worker',value=priority)])
        for side,key,count,priority in [('target','t',8,60),('baseline','b',2,80)]]
    return observations,data


def test_resource_changes_route_existing_trees_only():
    observations,data=fixture()
    steps,audit=resource_hypotheses(observations,data)
    assert len(steps)==3
    assert {s['evidence_plan']['fact_type'] for s in steps}=={'frame_call_tree','frame_wakeup_tree'}
    assert all(s['query_frame_keys']==['t'] for s in steps)
    assert all(s['kind']=='resource_change' for s in steps)
    assert len([r for r in audit if r['status']=='observed'])==2


def test_missing_baseline_resource_is_unknown_not_zero():
    observations,data=fixture()
    observations[1]['available']=[]
    steps,audit=resource_hypotheses(observations,data)
    assert not steps
    assert all(r['status']=='unknown' for r in audit)
    observations[1]['available']=['io']
    observations[1]['values']=[]
    steps,_=resource_hypotheses(observations,data)
    assert len(steps)==2
    assert steps[0]['resource_evidence'][0]['baseline']==0


def test_missing_thread_priority_does_not_mean_normal():
    observations,data=fixture()
    observations[1]['values']=[v for v in observations[1]['values'] if v['kind']!='priority']
    steps,audit=resource_hypotheses(observations,data)
    assert not any(s['resource_evidence'][0]['metric']=='priority' for s in steps)
    assert all(r['status']=='unknown' for r in audit if r['metric']=='priority')


def test_unmatched_never_compared_with_arbitrary_baseline():
    observations,data=fixture()
    data['matches']={}
    steps,audit=resource_hypotheses(observations,data)
    assert not steps
    assert all(r['reason']=='reliable_baseline_missing' for r in audit)
    class Reader:
        _events=[]
        def __init__(self): self.queries=[]
        def _trace(self,*args,**kwargs): pass
        def _query(self,side,key,kind,data):
            self.queries.append((side,key,kind))
            return {'status':'available','complete':True}
        def _features(self,record): return {('work',):(1200,2)}
    reader=Reader()
    result=inspect_unpaired_targets(reader,data)
    assert len(reader.queries)==2
    assert all(q[0]=='target' for q in reader.queries)
    assert result[0]['basis']=='target_only' and not result[0]['causal_claim']
    assert result[0]['facts'][0]['features'][0]['duration_us']==1200
