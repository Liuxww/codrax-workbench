"""Explicit guest/AOSP frame selection and its saved window label via ABI."""
import hashlib

import pytest

from test_native_content_preview import no_frame_video_trace
from test_native_fence_independent_producer_label import _payload, _row, _run
from test_native_fence_window_boundaries import trace
from test_native_parallel_1_sources_scopes import _source


@pytest.mark.parametrize('platform', ['guest', 'aosp'])
@pytest.mark.parametrize('source_only', [False, True])
def test_oh_only_source_keeps_empty_aosp_candidates_and_reports_missing_frame(tmp_path, monkeypatch, platform, source_only):
    path = trace(tmp_path / 'oh-only.ftrace', harmony=True)
    source = _source('selected', path, platform=platform if source_only else 'all', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row = dict(_row('selected'), platform=platform, start_ms=1060, end_ms=1160)
    if source_only:row.pop('platform')
    analysis, manifest = _run(tmp_path, [source], [row])
    window = analysis['window_calculations'][0]
    assert window['frame_decision']['kind'] == 'no_frame'
    assert window['frame_decision']['candidate_frames'] == []
    assert window['details'] == []
    assert window['conclusion'] == '未找到应用帧'
    primary = window['native_window_conclusion']
    assert primary['summary'] == '未找到应用帧' and primary['status'] == 'insufficient'
    assert primary['causal_claim'] is primary['presentation_claim'] is False
    payload = _payload(analysis, manifest, monkeypatch)
    assert payload['frame']['items'][0]['target']['root_cause'] == '未找到应用帧'
    assert [case['title'] for case in payload['root_cause_evidence']['cases']] == ['未找到应用帧']


@pytest.mark.parametrize('platform,harmony,expected', [
    ('guest', False, 'aosp'), ('harmony', True, 'harmony')])
def test_supported_frame_platform_controls_keep_original_roots(tmp_path, monkeypatch, platform, harmony, expected):
    path = trace(tmp_path / 'positive.ftrace', harmony=harmony)
    source = _source('selected', path, platform=platform, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row = dict(_row('selected'), platform=platform, start_ms=1060, end_ms=1160)
    analysis, manifest = _run(tmp_path, [source], [row])
    window = analysis['window_calculations'][0]
    assert window['frame_decision']['kind'] == 'long_frame'
    assert window['frame_decision']['representative']['platform'] == expected
    primary = window['native_window_conclusion']
    assert primary['mechanism'] == 'function_load' and primary['status'] == 'supported'
    payload = _payload(analysis, manifest, monkeypatch)
    assert payload['frame']['items'][0]['target']['root_cause'] not in ('应用未送显', '未找到应用帧')


def test_no_frame_keeps_positive_other_producer_fact_ahead_of_missing_frame_label(tmp_path, monkeypatch):
    path = no_frame_video_trace(tmp_path / 'independent.ftrace')
    source = _source('selected', path, platform='guest', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    analysis, manifest = _run(tmp_path, [source], [dict(_row('selected'), start_ms=1060, end_ms=1160)])
    window = analysis['window_calculations'][0]
    assert window['frame_decision']['kind'] == 'no_frame'
    assert window['frame_decision']['candidate_frames'] == []
    summary = window['frame_decision']['content_submission_summaries'][0]
    assert summary['thread_id'] == 102 and summary['thread_name'] == 'VideoOutput'
    assert summary['submitted_frame_count'] == 1 and summary['presentation_claim'] is False
    primary = window['native_window_conclusion']
    assert window['conclusion'] == primary['summary']
    assert primary['mechanism'] == 'content_submission_observed'
    assert 'VideoOutput' in primary['summary'] and '独立提交' in primary['summary']
    assert primary['summary'] not in ('应用未送显','前序帧未送显')
    assert primary['status'] == 'supported'
    assert primary['causal_claim'] is primary['presentation_claim'] is False
    assert primary['visual_jank_disposition'] == 'unresolved'
    assert 'VideoOutput' in primary['reason'] and '独立提交 Buffer' in primary['reason']
    assert primary['members'][0]['thread_id'] == 102
    payload = _payload(analysis, manifest, monkeypatch)
    title=primary.get('root_cause_display',{}).get('title',primary['summary'])
    assert payload['frame']['items'][0]['target']['root_cause'] == title
    assert [case['title'] for case in payload['root_cause_evidence']['cases']] == [title]
