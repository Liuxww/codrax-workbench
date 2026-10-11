"""Continuation validates current facts, never stale saved patterns."""
from copy import deepcopy
from types import SimpleNamespace
from perfsage.vnext import engine


def test_continuation_aggregation_rediscovers_patterns_from_current_facts(tmp_path,monkeypatch):
    findings=[dict(observation_id='updated',result={'new_fact':True})]
    result=dict(run_id='run',findings=findings,decisions=[],optimizations=[],codrax={},llm={},
        analysis_mode='single_dataset',cross_frame_patterns=[dict(id='stale')])
    prior=deepcopy(findings)
    class Catalog:
        def __init__(self,*args):pass
        def annotate_history(self,*args,**kwargs):pass
    monkeypatch.setattr(engine,'Catalog',Catalog)
    for name in ('attach_counterexamples','invalidate_optimizations_from_group_validation'):
        monkeypatch.setattr(engine,name,lambda *args:None)
    for name in ('group_findings','build_scope_views','build_resource_lenses'):
        monkeypatch.setattr(engine,name,lambda *args:[])
    monkeypatch.setattr(engine,'select_representatives',lambda *args:{})
    monkeypatch.setattr(engine,'build_task_graph',lambda *args,**kwargs:{})
    monkeypatch.setattr(engine,'mechanism_ledger',lambda *args:({},{}))
    calls=[]
    def validate(current,plan,config,has_baseline,cross_frame_patterns=None):
        assert current is findings and not has_baseline
        assert cross_frame_patterns is None  # Recompute from changed evidence.
        calls.append(current)
        return SimpleNamespace(hypothesis_validation={},impact_attribution={},
            cross_frame_patterns=[dict(id='current')],pattern_impact_attribution={})
    monkeypatch.setattr(engine,'_validate_population_findings',validate)
    engine._rebuild_continuation_aggregates(tmp_path/'run',result,{},findings)
    assert len(calls)==1
    assert result['cross_frame_patterns']==[dict(id='current')]
    assert findings==prior
