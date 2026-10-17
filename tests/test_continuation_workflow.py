"""Continuation publication and recovery boundaries, independent of report UI."""
from copy import deepcopy

import pytest

from perfsage.synthetic_trace import write_trace
from perfsage.vnext import engine






@pytest.mark.parametrize('budget', [True, False, 0, -1])
def test_invalid_budget_does_not_parse_or_publish(tmp_path, monkeypatch, budget):
    run = tmp_path / 'run'
    engine.write_json(run / 'import.json', {'run_id': 'r'})
    engine.write_json(run / 'analysis.json', {'run_id': 'r', 'findings': []})
    before = (run / 'analysis.json').read_bytes()
    monkeypatch.setattr(engine, '_parse_cache_hit', lambda *args: pytest.fail('must not parse'))
    with pytest.raises(ValueError, match='positive integer'):
        engine._continue_investigation(run, additional_nodes=budget)
    assert (run / 'analysis.json').read_bytes() == before
    assert not (run.parent / 'fact-query-cache.sqlite').exists()
