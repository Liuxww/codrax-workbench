"""High load measures CPU Running; elapsed calls may predominantly wait."""
import pytest
from perfsage.analysis import core, rules
from perfsage.analysis.decision_models import StateDecision
from perfsage.analysis.decision_kernel import supports


def call(name, wall_ms, running_ms):
    return dict(id=name, parent_id=None, name=name, start_ns=0,
                end_ns=wall_ms*1_000_000, complete=True,
                scheduler_coverage_complete=True,
                states_ns={'running':running_ms*1_000_000})


@pytest.mark.parametrize('native',[False,True])
def test_long_waiting_call_does_not_beat_actual_running(native,monkeypatch):
    if native and not supports('perfsage_analyze_function_scope'):
        pytest.skip('native function scope unavailable')
    if not native:
        monkeypatch.setattr(core,'analyze_function_scope',lambda *args:None)
        monkeypatch.setattr('perfsage.analysis.decision_kernel.select_function',lambda *args:None)
    else:
        monkeypatch.setattr(rules,'_exclusive_function_load',lambda *args:pytest.fail('native scope used oracle'))
    rows=[call('longWait',1000,1),call('compute',100,80)]
    policy={'function_load_min_duration_ms':5,'function_load_min_running_ratio':0}
    loads=rules._rank_running_functions(rows,[],{},81_000_000,policy)
    decision=rules._select_running_function(loads,{},81_000_000,policy,
        StateDecision('function_load','candidate','initial'))
    assert decision.status=='supported'
    assert decision.selected_function['name']=='compute'
    assert decision.selected_function['running_ns']==80_000_000
    assert decision.selected_function['wall_ns']==100_000_000


@pytest.mark.parametrize('native',[False,True])
@pytest.mark.parametrize('paired',[False,True])
@pytest.mark.parametrize('missing',[False,True])
def test_zero_running_is_not_high_load_even_at_zero_threshold(native,paired,missing,monkeypatch):
    if native and not supports('perfsage_analyze_function_scope'):
        pytest.skip('native function scope unavailable')
    if not native:
        monkeypatch.setattr(core,'analyze_function_scope',lambda *args:None)
        monkeypatch.setattr('perfsage.analysis.decision_kernel.select_function',lambda *args:None)
    else:
        monkeypatch.setattr(rules,'_exclusive_function_load',lambda *args:pytest.fail('native scope used oracle'))
    comparison=({'status':'paired','function_deltas':[
        {'function':'longWait','exclusive_running_delta_ns':0,'call_delta':5}]} if paired else {})
    policy={'function_load_min_duration_ms':0,'function_load_min_running_ratio':0}
    row=call('longWait',1000,0)
    if missing:row.pop('states_ns')
    loads=rules._rank_running_functions([row],[],comparison,1_000_000_000,policy)
    decision=rules._select_running_function(loads,comparison,1_000_000_000,policy,
        StateDecision('function_load','candidate','initial'))
    assert decision.status=='insufficient'
    assert decision.mechanism=='unknown'
    assert decision.selected_function is None


@pytest.mark.parametrize('native',[False,True])
def test_long_wall_with_little_running_remains_insufficient(native,monkeypatch):
    if native and not supports('perfsage_analyze_function_scope'):
        pytest.skip('native function scope unavailable')
    if not native:
        monkeypatch.setattr(core,'analyze_function_scope',lambda *args:None)
        monkeypatch.setattr('perfsage.analysis.decision_kernel.select_function',lambda *args:None)
    else:
        monkeypatch.setattr(rules,'_exclusive_function_load',lambda *args:pytest.fail('native scope used oracle'))
    policy={'function_load_min_duration_ms':5,'function_load_min_running_ratio':0}
    loads=rules._rank_running_functions([call('longWait',1000,1)],[],{},1_000_000_000,policy)
    decision=rules._select_running_function(loads,{},1_000_000_000,policy,
        StateDecision('function_load','candidate','initial'))
    assert decision.status=='insufficient'
    assert decision.selected_function is None
