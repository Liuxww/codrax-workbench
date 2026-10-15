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


def test_long_waiting_call_does_not_beat_actual_running():
    if not supports('perfsage_analyze_function_scope'):pytest.skip('native scope unavailable')
    rows=[call('longWait',1000,1),call('compute',100,80)]
    policy={'function_load_min_duration_ms':5,'function_load_min_running_ratio':0}
    loads=core.analyze_function_scope(rows,[],{},81_000_000,policy)
    selected=loads.leaves[int(loads.native_selection[0])] if loads.native_selection[0]>=0 else None
    assert loads.native_selection[1]==1
    assert selected['name']=='compute'
    assert selected['running_ns']==80_000_000
    assert selected['wall_ns']==100_000_000


@pytest.mark.parametrize('paired',[False,True])
@pytest.mark.parametrize('missing',[False,True])
def test_zero_running_is_not_high_load_even_at_zero_threshold(paired,missing):
    if not supports('perfsage_analyze_function_scope'):pytest.skip('native scope unavailable')
    comparison=({'status':'paired','function_deltas':[
        {'function':'longWait','exclusive_running_delta_ns':0,'call_delta':5}]} if paired else {})
    policy={'function_load_min_duration_ms':0,'function_load_min_running_ratio':0}
    row=call('longWait',1000,0)
    if missing:row.pop('states_ns')
    loads=core.analyze_function_scope([row],[],comparison,1_000_000_000,policy)
    selected=loads.leaves[int(loads.native_selection[0])] if loads.native_selection[0]>=0 else None
    assert loads.native_selection[1]==0
    assert selected is None or selected['running_ns']==0


def test_long_wall_with_little_running_remains_insufficient():
    if not supports('perfsage_analyze_function_scope'):pytest.skip('native scope unavailable')
    policy={'function_load_min_duration_ms':5,'function_load_min_running_ratio':0}
    loads=core.analyze_function_scope([call('longWait',1000,1)],[],{},1_000_000_000,policy)
    selected=loads.leaves[int(loads.native_selection[0])] if loads.native_selection[0]>=0 else None
    assert loads.native_selection[1]==0
    assert selected is None or selected['running_ns']<5_000_000
