"""Native owns final title text; Python only honors the saved display envelope."""
from copy import deepcopy

import pytest

from perfsage.analysis.results import _hypothesis_title


def cause(source='window_observation', mechanism='window_presentation'):
    return dict(source=source, mechanism=mechanism, status='supported',
                summary='应用子线程VOutle2-V15独立提交Buffer',
                reason='本窗提交1次；Running 1.226ms；未确认呈现',
                count=1, impact_duration_ns=1_226_000,
                root_cause_display=dict(schema='native-root-cause-display/1',
                    mechanism=mechanism, title='应用子线程VOutleV独立提交Buffer',
                    raw_function_name_preserved=True))


@pytest.mark.parametrize('source,mechanism', [
    ('window_observation', 'window_presentation'), ('window_execution', 'window_investigation'),
    ('native_content_submission', 'content_submission_observed'), ('codrax', 'function_load')])
def test_saved_native_display_precedes_source_summary_without_mutating_evidence(source, mechanism):
    row = cause(source, mechanism);before = deepcopy(row)
    assert _hypothesis_title(row) == '应用子线程VOutleV独立提交Buffer'
    assert _hypothesis_title(row) == '应用子线程VOutleV独立提交Buffer'
    assert row == before


@pytest.mark.parametrize('admission', ['below_threshold', 'not_quantified'])
def test_display_cannot_override_impact_admission(admission):
    row = cause();row['impact_admission'] = admission
    assert _hypothesis_title(row) == '原因待确认'


@pytest.mark.parametrize('change', ['absent', 'schema', 'mechanism'])
def test_legacy_or_invalid_display_preserves_existing_summary_contract(change):
    row = cause()
    if change == 'absent':
        row.pop('root_cause_display')
    else:
        row['root_cause_display'][change] = 'different'
    assert _hypothesis_title(row) == row['summary']


def test_ordinary_native_cause_uses_same_saved_display():
    row = dict(mechanism='function_load', status='supported', function='Texture upload(98)',
        impact_duration_ns=12_000_000, root_cause_display=dict(schema='native-root-cause-display/1',
            mechanism='function_load', title='Texture upload高负载', raw_function_name_preserved=True))
    original = deepcopy(row)
    assert _hypothesis_title(row) == 'Texture upload高负载'
    assert row == original


def test_saved_independent_submission_window_title_does_not_become_unknown():
    row = dict(source='native_content_submission', mechanism='window_presentation',
               status='supported', causal_claim=False, presentation_claim=False,
               summary='应用未送显', reason='应用子线程独立提交 Buffer')
    before = deepcopy(row)
    assert _hypothesis_title(row) == '应用未送显'
    assert row == before
    row['impact_admission'] = 'not_quantified'
    assert _hypothesis_title(row) == '原因待确认'
    row.pop('impact_admission')
    row['mechanism'] = 'different'
    assert _hypothesis_title(row) == '原因待确认'


def test_final_supplementary_projection_occurs_after_identity_and_counting():
    from perfsage.analysis.results import project_native_cause_titles
    row = cause('trace_mechanism', 'image_decode')
    row.update(root_cause_id='image_decode', root_cause='Decode 32.852ms', rank=2,
               signature_key=['image_decode', 'SkCodec::getPixels'], root_cause_scope='main_thread')
    row['root_cause_display']['title'] = 'Decode'
    before = deepcopy(row)
    result = project_native_cause_titles([row])[0]
    assert result['root_cause'] == 'Decode'
    assert {key: value for key, value in result.items() if key != 'root_cause'} == {
        key: value for key, value in before.items() if key != 'root_cause'}
    assert row == before
    assert project_native_cause_titles([result])[0] == result
    row.pop('root_cause_display')
    assert project_native_cause_titles([row])[0]['root_cause'] == 'Decode 32.852ms'


def test_native_hypothesis_supplementary_title_respects_saved_metadata_and_admission():
    from perfsage.vnext.native_supplementary_projection import _title
    row = cause('trace_mechanism', 'image_decode');row['root_cause'] = 'Decode 32.852ms'
    row['root_cause_display']['title'] = 'Decode'
    assert _title(row) == 'Decode'
    row['impact_admission'] = 'below_threshold'
    assert _title(row) == '原因待确认'


def test_ordinary_content_summary_uses_saved_display_and_preserves_raw_counts():
    from perfsage.vnext.native_supplementary_projection import append_content_submission_summaries
    row = cause('native_content_submission', 'content_submission_observed')
    row['root_cause_id'] = 'content_submission_observed'
    row['root_cause'] = row['summary'];row['submitted_frame_count'] = 4
    row['thread_name'] = 'VOutle2-V15';row['presentation_claim'] = False
    finding = dict(content_submission_summaries=[row]);before = deepcopy(finding)
    rendered = append_content_submission_summaries([], finding)
    assert rendered[0]['root_cause'] == '应用子线程VOutleV独立提交Buffer'
    assert rendered[0]['submitted_frame_count'] == 4
    assert rendered[0]['thread_name'] == 'VOutle2-V15'
    assert rendered[0]['presentation_claim'] is False
    assert finding == before
    row.pop('root_cause_display')
    assert append_content_submission_summaries([], finding)[0]['root_cause'] == row['summary']
