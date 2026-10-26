"""Unresolved display slots become details once a concrete conclusion exists."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from perfsage.vnext.report_conclusions import finalize_conclusions
from perfsage.vnext.legacy_report_adapter import _saved_frame_conclusions, adapt
from perfsage.analysis.results import project_native_cause_titles
from test_vnext_single_dataset_report import _result


@pytest.mark.parametrize('impact_order,primary_first', [(False, False), (True, False), (True, True)])
def test_unresolved_moves_to_visible_details_without_changing_roots_or_impact(impact_order, primary_first):
    causes = [dict(root_cause='原因待确认', root_cause_id='unknown', rank=1,
                   status='insufficient', evidence='Missing scheduler evidence',
                   evidence_details='Saved investigation details'),
              dict(root_cause='原因未明确', root_cause_id='unknown', rank=2,
                   evidence='Other missing evidence')]
    causes += [dict(root_cause='work %d' % i, root_cause_id='function_load', rank=i+3,
                    status='supported', evidence='Confirmed evidence',
                    evidence_details='Existing full details', impact_duration_ns=(i+1)*1_000_000)
               for i in range(7)]
    before = deepcopy(causes)
    rows, rank, omitted = finalize_conclusions(causes, impact_order=impact_order, primary_first=primary_first)
    assert len(rows) == 5 and rank == 0 and omitted == 2
    assert all(row['root_cause_id'] == 'function_load' for row in rows)
    details = '\n'.join(row.get('evidence_details', '') for row in rows)
    for note in ('Missing scheduler evidence', 'Saved investigation details', 'Other missing evidence'):
        assert note in details
    for row in rows:
        original = next(item for item in causes if item['root_cause'] == row['root_cause'])
        assert row['impact_duration_ns'] == original['impact_duration_ns']
        assert row['evidence'] == original['evidence']
        assert 'Existing full details' in row['evidence_details']
    assert causes == before


def test_concrete_primary_keeps_its_marker_and_unknown_only_stays_visible():
    known = dict(root_cause='Confirmed load', root_cause_id='function_load', rank=1, status='supported')
    unknown = dict(root_cause='原因待确认', root_cause_id='unknown', rank=2, evidence='Unconfirmed work')
    rows, rank, omitted = finalize_conclusions([known, unknown])
    assert len(rows) == 1 and rank == 1 and omitted == 0
    assert 'Unconfirmed work' in rows[0]['evidence_details']
    rows, rank, omitted = finalize_conclusions([unknown], primary_rank=2)
    assert len(rows) == 1 and rows[0]['root_cause_id'] == 'unknown' and rank == 1
    candidate = dict(known, status='candidate')
    assert len(finalize_conclusions([candidate, unknown])[0]) == 2


def test_unknown_primary_then_native_supplementary_does_not_leave_a_placeholder():
    finding = dict(hypotheses=[dict(mechanism='unknown', status='insufficient', reason='Original unknown'),
        dict(mechanism='function_load', status='supported', supplementary=True,
             function='measure', function_detail=dict(name='measure', calls=2, exclusive_running_ns=20_000_000),
             impact_duration_ns=20_000_000)])
    before = deepcopy(finding)
    rows = _saved_frame_conclusions(finding)
    assert len(rows) == 1 and rows[0]['root_cause_id'] == 'function_load'
    assert '现有证据不足以确认原因' in rows[0]['evidence_details']
    assert finding == before


@pytest.mark.parametrize('admission', ['below_threshold', 'not_quantified'])
def test_late_title_downgrade_is_details_only(admission):
    causes = [dict(root_cause='Confirmed load', root_cause_id='function_load', rank=1, status='supported'),
        dict(root_cause='Not admitted', root_cause_id='image_decode', mechanism='image_decode', rank=2,
             status='supported', impact_admission=admission, evidence='Rejected impact evidence',
             root_cause_display=dict(schema='native-root-cause-display/1', mechanism='image_decode', title='Decode'))]
    before = deepcopy(causes)
    rows, rank, _ = finalize_conclusions(project_native_cause_titles(causes))
    assert len(rows) == 1 and rank == 1
    assert 'Rejected impact evidence' in rows[0]['evidence_details']
    assert causes == before


def test_adapter_preserves_original_roots_and_statistics_when_hiding_unknown():
    result = _result()
    result['groups'] = [dict(id='display', status='supported', members=['observation-0'],
                             affected_metric_count=1, independent_sources=1)]
    finding = result['findings'][0]
    finding['content_submission_summaries'] = [dict(root_cause='原因待确认', root_cause_id='unknown',
        evidence='Saved submission uncertainty', evidence_details='Saved submission investigation')]
    before = deepcopy(result)
    report = adapt(result, explanation_source=lambda *args, **kwargs: {})
    baseline = deepcopy(result)
    baseline['findings'][0].pop('content_submission_summaries')
    expected = adapt(baseline, explanation_source=lambda *args, **kwargs: {})
    frame = report['frame']['items'][0]['target']
    assert all(row['root_cause_id'] != 'unknown' for row in frame['analysis_results'])
    assert 'Saved submission uncertainty' in frame['analysis_results'][0]['evidence_details']
    assert 'Saved submission investigation' in frame['analysis_results'][0]['evidence_details']
    assert frame['root_cause'] == expected['frame']['items'][0]['target']['root_cause']
    assert report['overview'] == expected['overview']
    assert report['frame']['overview'] == expected['frame']['overview']
    assert result == before


def test_unknown_information_is_rendered_in_folded_details_and_escaped():
    rows, _, _ = finalize_conclusions([
        dict(root_cause='Confirmed load', root_cause_id='function_load', rank=1, status='supported'),
        dict(root_cause='原因待确认', root_cause_id='unknown', rank=2,
             evidence='<script>Unconfirmed evidence</script>')])
    repository = Path(__file__).resolve().parents[1]
    # Reuse the established report renderer harness against the actual output.
    harness = (repository/'tests/report_quality.test.cjs').read_text(encoding='utf8').split('const rows=')[0]
    script = harness + r'''
const rows=JSON.parse(fs.readFileSync(0,'utf8'));
const markup=context.analysisResultList(rows,'Conclusions',[],false);
assert.equal((markup.match(/class="analysis-result-item"/g)||[]).length,1);
assert(markup.includes('Confirmed load'));
const details=markup.slice(markup.indexOf('<details class="analysis-result-evidence">'));
assert(details.includes('<summary>完整调查记录</summary>'));
assert(details.includes('&lt;script&gt;Unconfirmed evidence&lt;/script&gt;'));
assert(!markup.includes('<script>'));
'''
    completed = subprocess.run([shutil.which('node'), '-e', script], cwd=str(repository),
        input=json.dumps(rows), text=True, encoding='utf8', capture_output=True)
    assert completed.returncode == 0, completed.stdout + completed.stderr
