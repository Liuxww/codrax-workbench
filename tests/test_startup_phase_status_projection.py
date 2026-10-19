"""Saved endpoint projection must not depend on an unrelated missing boundary."""
from copy import deepcopy

import pytest

from perfsage.startup_milestones import startup_phase_data


def recorded(kind='application_swapBuffers_fallback'):
    return dict(start_us=1_000_000, response_us=None, first_frame_us=1_675_139,
        complete_us=None, evidence_end_us=1_700_000,
        first_frame_endpoint=dict(status='observed', kind=kind, presentation_claim=False),
        milestone_evidence=dict(response='not_observed', first_frame=kind, complete='not_observed'))


@pytest.mark.parametrize('kind', [
    'application_swapBuffers_fallback', 'application_QueuedBuffer_not_present_fence',
    'application_RS_transaction_not_present_fence', 'application_draw_completed_fallback',
    'application_correlated_present_fence_wait_end',
])
def test_independent_first_endpoint_survives_missing_response(kind):
    row=recorded(kind);before=deepcopy(row)
    result=startup_phase_data(row)
    response,first,complete=result['phase_status']
    assert response['duration_ms'] is None and complete['duration_ms'] is None
    assert first['duration_ms']==675.139
    assert first['status']=='observed_from_start'
    assert first['time_origin']=='自启动开始'
    assert '送显' not in first['label']
    assert all(p.get('status')=='boundary_not_observed' for p in result['overview_phases'])
    assert row==before


@pytest.mark.parametrize('status,kind', [
    ('not_observed','application_swapBuffers_fallback'),
    ('observed','future_endpoint_kind'), ('observed','not_observed'),
])
def test_unverified_endpoint_does_not_gain_a_measurement(status,kind):
    row=recorded(kind);row['first_frame_endpoint']['status']=status
    assert startup_phase_data(row)['phase_status'][1]['duration_ms'] is None


def test_existing_phase_durations_keep_their_original_time_origin():
    row=recorded();row.update(response_us=1_100_000,complete_us=1_700_000)
    row['milestone_evidence'].update(response='observed',complete='observed')
    result=startup_phase_data(row)
    assert [s['duration_ms'] for s in result['phase_status']]==[100,575.139,24.861]
    assert all('time_origin' not in s for s in result['phase_status'])
