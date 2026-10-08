import pytest
from perfsage.analysis.state_mix import analyze_state_mix


@pytest.mark.parametrize('running,sleep,unknown,selected', [
    (61,39,0,['running']),
    (60,40,0,['running','sleep']),
    (40,60,0,['sleep','running']),
    (39,61,0,['sleep']),
    (40,10,50,['running','sleep']),
])
def test_strict_sixty_percent_selection_keeps_all_facts(monkeypatch,running,sleep,unknown,selected):
    calls=[]
    facts=dict(states_ns=dict(running=running,sleep=sleep),unknown_ns=unknown)
    def analyze(observation,result,policy=None,selected_state=None):
        assert result is facts
        assert observation['start_ns']==0 and observation['end_ns']==100
        calls.append(selected_state)
        return [dict(state=selected_state)],[],{}
    monkeypatch.setattr('perfsage.analysis.pipeline.analyze_observation',analyze)
    roots,selection=analyze_state_mix(dict(start_ns=0,end_ns=100),facts)
    assert calls==selected
    assert [r['state'] for r in roots]==selected
    assert selection['duration_ns']==100
