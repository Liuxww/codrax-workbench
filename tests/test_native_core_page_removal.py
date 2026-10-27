"""Page retirement preserves real native frame binding and checkpoint reduction."""
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from test_native_frame_matching_m02 import actual_m02_candidate, run_raw


RETIRED_FIELDS = {'root_cause_categories', 'application_resource_lenses',
                  'analysis_depth_summary', 'work_evidence_summary'}


@pytest.mark.parametrize('paired', [False, True])
def test_native_units_checkpoints_and_reduction_do_not_produce_page_data(tmp_path, paired):
    populations = [('target', 'target', [(1, 1., .01, ('Normal',)),
                                       (2, 1.4, .08, ('Work',))])]
    if paired:
        populations.append(('baseline', 'baseline', [(3, 1.4, .08, ('Work',))]))
    _, analysis, _, manifest, reference = run_raw(tmp_path, populations, operations=True, save=True)
    saved = json.loads(Path(reference['path']).read_text('utf8'))
    reduced = native_unit.reduce(dict(schema='native-analysis-unit-reduce/1', receipts=[reference],
        frozen_input=dict(manifest=manifest, kind='trace', analysis_fingerprint='m02-fingerprint',
                          implementation=native_unit.implementation_identity())))
    for document in (analysis, saved['analysis'], saved['receipt']['payload'], reduced):
        assert not RETIRED_FIELDS.intersection(document)
    for document in (analysis, saved['analysis'], reduced):
        janks = [row for row in document['findings'] if row.get('metric_kind') == 'jank']
        assert janks
        assert all(row['scope']['operation_name'] == 'open' for row in janks)
        assert all(row['operation_alignment']['status'] == 'matched' for row in janks)
        assert all(row.get('primary_conclusion') for row in janks)
    assert all('observation_id' in row for row in analysis.get('scope_views', []))
    assert 'scope_views' not in reduced
    assert isinstance(analysis['groups'], list) and isinstance(reduced['groups'], list)


def test_old_report_version_endpoint_is_not_an_analysis_entry():
    assert not hasattr(native_unit, 'report_versions')
    with pytest.raises(native_unit.NativeUnitRejected):
        native_unit.execute(dict(schema='native-report-version-comparison/1', findings=[]))
