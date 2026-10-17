"""Formal coverage, lossless grouping and run-completeness projection contracts."""
from copy import deepcopy

import pytest

from perfsage.vnext import engine
from perfsage.vnext.cross_frame import hypothesis_signature
from perfsage.synthetic_trace import write_trace


def finding(identity, *, side='target', kind='jank', selected=True, count=1, duration=10):
    return dict(observation_id=identity, side=side, metric_kind=kind,
                selection={'selected': selected}, count=count, start_ns=0, end_ns=duration,
                hypotheses=[], validation_hypotheses=[])












def test_limitations_preserve_order_and_distinguish_converter_diagnostics():
    rows = [dict(thread_selection={'truncated': True}, result={'wakeup_source_graph': {'status': 'budget_exhausted'}})]
    from perfsage.vnext.publication_metadata import analysis_limitations
    result = analysis_limitations(
        {'present_fence': {'adapter': {'event_names': ['present']}}}, {'mode': 'external'},
        [{'status': 'partial'}], {'status': 'budget_exhausted'}, rows,
        {'enabled': True, 'requested': 0, 'status': 'failed'})
    assert result[-5:] == ['io_file_identity_conversion_failed', 'present_fence_trace_adapter_partial',
        'unlabelled_fragment_materialization_budget_exhausted', 'metric_thread_investigation_budget_truncated',
        'wakeup_graph_budget_exhausted_frontier_saved']


@pytest.mark.parametrize('helper', ['reduce', 'trace_result', '_publish_trace'])
def test_validation_failure_is_durable_and_resume_retries_before_publication(tmp_path, monkeypatch, helper):
    trace = tmp_path / 'target.trace'
    write_trace(trace, 2, 'running', 'target')
    run = engine.create_run([trace], tmp_path / 'workspace', workers=1)
    from perfsage import native_unit
    from perfsage.vnext import native_result_projection,native_execution
    owner={'reduce':native_unit,'trace_result':native_result_projection,'_publish_trace':native_execution}[helper]
    original = getattr(owner, helper)

    def fail(*args,**kwargs):
        raise RuntimeError('validation boundary failure: ' + helper)

    monkeypatch.setattr(owner, helper, fail)
    with pytest.raises(RuntimeError, match='validation boundary failure'):
        engine.analyze_run(run, workers=1)
    assert not (run / 'analysis.json').exists()
    terminal = [row for row in engine.run_status(run)['stages'] if row['stage'] == 'analyze'][-1]
    assert terminal['status'] == 'failed' and helper in terminal['error']
    monkeypatch.setattr(owner, helper, original)
    assert engine.analyze_run(run, workers=1, resume=True)['status'] == 'succeeded'
    assert (run / 'report.html').is_file()
