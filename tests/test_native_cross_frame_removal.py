"""Removed cohort explanations must stay absent on the production native path."""
from contextlib import nullcontext

from perfsage import native_unit
from perfsage.vnext.native_checkpoints import _save_outcome
from test_native_operation_detail_demand import scoped_request


def test_history_cannot_append_cross_frame_causes_or_change_first_roots(tmp_path):
    request = scoped_request(tmp_path)
    request['output_profile'] = 'report'

    def analyze(label):
        outcome = native_unit.execute(request)
        reference = _save_outcome(tmp_path / label, request, outcome,
                                  nullcontext, lambda: False)
        return native_unit.reduce(dict(
            schema='native-analysis-unit-reduce/1', receipts=[reference],
            frozen_input=dict(manifest=request['manifest'], kind='trace',
                              analysis_fingerprint=request['analysis_fingerprint'],
                              implementation=request['implementation'], output_profile='report')))

    original = analyze('without-history')
    request['manifest']['frame_marker_history'] = {'com.example.app': {'main': {'': 100}}}
    changed = analyze('with-history')
    assert changed['findings']
    for actual, expected in zip(changed['findings'], original['findings']):
        for key in ('observation_id', 'primary_conclusion', 'hypotheses',
                    'start_ns', 'end_ns', 'count', 'duration_ns'):
            assert actual.get(key) == expected.get(key), key
        assert not any(cause['root_cause_id'].startswith(('rare_work_', 'phase_work_'))
                       for cause in actual.get('native_frame_explanations', []))
        assert actual.get('native_frame_explanation_audit', []) == []
    assert len(changed['findings']) == len(original['findings'])
    assert not hasattr(native_unit.available_library(), 'perfsage_select_phase_work')
