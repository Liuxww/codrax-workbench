"""Formal coverage, lossless grouping and run-completeness projection contracts."""
from copy import deepcopy

import pytest

from perfsage.vnext import engine
from perfsage.vnext.cross_frame import hypothesis_signature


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


