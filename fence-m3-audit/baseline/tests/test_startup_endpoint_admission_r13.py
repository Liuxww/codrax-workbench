"""Reviewed R13 endpoint admission through raw traces and the production ABI.

Native cases require the explicitly built current candidate. Python cases read
saved facts only; they do not claim a native execution or infer an endpoint.
"""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.startup_milestones import first_frame_label, startup_phase_data
from test_native_parallel_1_sources_scopes import _execute, _source, _request, _config


KINDS = [
    ('application_draw_completed_fallback', '首帧绘制完成'),
    ('application_QueuedBuffer_not_present_fence', '首帧提交'),
    ('application_RS_transaction_not_present_fence', '首帧提交'),
    ('application_buffer_submission_not_present_fence', '首帧提交'),
    ('application_swapBuffers_fallback', '首帧提交'),
    ('application_correlated_present_fence_wait_end', '首帧关联Fence等待结束'),
    ('not_observed', '首帧未观测'),
    ('future_endpoint_kind', '首帧未观测'),
    (None, '首帧未观测'),
]


@pytest.mark.parametrize('kind,label', KINDS)
@pytest.mark.parametrize('legacy', [False, True], ids=['endpoint', 'saved-legacy-kind'])
def test_recorded_endpoint_label_is_not_presentation(kind, label, legacy):
    row = dict(first_frame_us=100, milestone_evidence=dict(first_frame=kind))
    if not legacy:
        row['first_frame_endpoint'] = dict(status='observed', kind=kind, presentation_claim=False)
    before = deepcopy(row)
    assert first_frame_label(row) == label
    assert row == before


@pytest.mark.parametrize('status', ['not_observed', 'ambiguous', None])
def test_missing_endpoint_status_cannot_be_overridden_by_legacy_evidence(status):
    row = dict(first_frame_endpoint=dict(status=status, kind='application_draw_completed_fallback'),
        milestone_evidence=dict(first_frame='application_draw_completed_fallback'))
    assert first_frame_label(row) == '首帧未观测'


def test_future_claim_without_a_known_presentation_contract_is_unknown():
    assert first_frame_label(dict(first_frame_endpoint=dict(status='observed',
        kind='future_presented', presentation_claim=True))) == '首帧未观测'


def test_phase_projection_preserves_saved_boundaries_and_measurements():
    row = dict(start_us=0, response_us=10, first_frame_us=50, complete_us=80, evidence_end_us=100,
        milestone_evidence=dict(response='observed', first_frame='application_swapBuffers_fallback', complete='observed'))
    before = deepcopy(row)
    result = startup_phase_data(row)
    assert [p['duration_ms'] for p in result['phase_status']] == [.01, .04, .03]
    assert '应用首帧提交' in result['phase_status'][1]['definition']
    assert row == before


@pytest.fixture
def current_candidate():
    explicit = os.environ.get('PERFSAGE_NATIVE_LIBRARY')
    assert explicit, 'Bind the newly built current candidate; never the default DLL'
    library = Path(explicit).resolve()
    digest = hashlib.sha256(library.read_bytes()).hexdigest()
    build = json.loads(library.with_suffix(library.suffix + '.build.json').read_text(encoding='utf-8'))
    assert build['artifact_sha256'] == digest
    assert native_unit.implementation_identity() == dict(abi=1, artifact_sha256=digest)
    scopes = [name for name in build['sources'] if Path(name).name == 'unit_scopes.cpp']
    assert len(scopes) == 1
    assert hashlib.sha256(Path(scopes[0]).read_bytes()).hexdigest() == build['sources'][scopes[0]]
    return digest


def harmony_trace(path, draws, *, submit=True, broken=False):
    events = []
    def marker(tid, pid, name, stamp, payload):
        events.append((stamp, len(events), f'{name}-{tid} ( {pid}) [000] .... {stamp:.9f}: print: {payload}\n'))
    def span(tid, pid, name, start, end, payload):
        marker(tid, pid, name, start, f'B|{pid}|H:{payload}')
        marker(tid, pid, name, end, 'E')
    span(200, 200, 'com.example.harmony', 3.10, 3.11, 'JsUIAbility::OnStart')
    if submit:
        span(200, 200, 'com.example.harmony', 3.20, 3.21, 'MarshRSTransactionData cmdCount: 1, transactionFlag:[200,1]')
    span(300, 300, 'render_service', 3.15, 3.16, 'QuickPrepare: nodeId[123] pid[200]')
    for index, draw in enumerate(draws):
        shift = index * .10
        vsync = index + 1
        span(301, 300, 'RSUniRender', 3.23 + shift, 3.26 + shift,
             f'Render vsyncId:{vsync}')
        span(301, 300, 'RSUniRender', 3.24 + shift, 3.25 + shift, draw)
        span(302, 300, 'HardwareThread', 3.27 + shift, 3.30 + shift,
             f'CommitLayers vsyncId:{vsync + 100 if broken else vsync}')
        span(302, 300, 'HardwareThread', 3.28 + shift, 3.29 + shift, f'PresentFence_0 {vsync}')
        span(303, 300, 'FenceTracker', 3.31 + shift, 3.32 + shift, f'Waiting for PresentFence_0 {vsync}')
    marker(200, 200, 'com.example.harmony', 3.6, 'B|200|H:tail')
    marker(200, 200, 'com.example.harmony', 3.7, 'E')
    path.write_text(''.join(line for _, _, line in sorted(events)), encoding='utf-8')
    return path


NORMAL = 'RSSurfaceRenderNodeDrawable::OnDraw[main](0, 0, 1, 1), id:123, alpha:[1]'
SKIPS = [
    'RSSurfaceRenderNodeDrawable::OnDraw[main](0, 0, 1, 1) occlusion skip, id:123, alpha:1',
    'RSSurfaceRenderNodeDrawable::OnDraw[main](0, 0, 1, 1) filterCache occlusion skip, id:123, alpha:1',
]


def analyze(tmp_path, draws, **options):
    path = harmony_trace(tmp_path / 'r13.ftrace', draws, **options)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    source = _source('r13-harmony', path, platform='openharmony', sha256=digest)
    result = _execute(tmp_path, [source], kind='startup',
        startup=dict(application='com.example.harmony', synthetic=False, stop_at_first_frame=True))
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    rows = result['analysis']['startup_calculations']['startups']
    assert len(rows) == 1
    return rows[0], result


@pytest.mark.parametrize('skip', SKIPS)
def test_skip_only_does_not_admit_present_chain_and_keeps_submission_fallback(tmp_path, current_candidate, skip):
    row, _ = analyze(tmp_path, [skip])
    endpoint = row['first_frame_endpoint']
    assert endpoint['kind'] == 'application_RS_transaction_not_present_fence'
    assert endpoint['timestamp_ns'] == 3_210_000_000
    assert endpoint['presentation_claim'] is False
    assert not row['observation']['presentation_links']


@pytest.mark.parametrize('skip', SKIPS)
def test_skip_before_actual_draw_selects_actual_draw_not_skip(tmp_path, current_candidate, skip):
    row, _ = analyze(tmp_path, [skip, NORMAL])
    endpoint = row['first_frame_endpoint']
    assert endpoint['kind'] == 'application_correlated_present_fence_wait_end'
    assert endpoint['timestamp_ns'] == 3_420_000_000
    assert endpoint['presentation_claim'] is False
    assert row['observation']['presentation_links']['application']['draw']['start_ns'] == 3_340_000_000
    assert first_frame_label(row) == '首帧关联Fence等待结束'


@pytest.mark.parametrize('draw', [NORMAL, NORMAL.replace('[main]', '[occlusion skip, id:999]')])
def test_normal_draw_chain_is_retained_including_skip_word_in_surface_name(tmp_path, current_candidate, draw):
    row, _ = analyze(tmp_path, [draw])
    assert row['first_frame_endpoint']['timestamp_ns'] == 3_320_000_000
    assert row['first_frame_endpoint']['kind'] == 'application_correlated_present_fence_wait_end'
    assert row['first_frame_endpoint']['presentation_claim'] is False


def test_missing_ancestor_uses_existing_fallback(tmp_path, current_candidate):
    row, _ = analyze(tmp_path, [NORMAL], broken=True)
    assert row['first_frame_endpoint']['kind'] == 'application_RS_transaction_not_present_fence'


def test_skip_without_submission_remains_unknown(tmp_path, current_candidate):
    row, _ = analyze(tmp_path, [SKIPS[0]], submit=False)
    assert row['first_frame_endpoint']['status'] == 'not_observed'
    assert row['first_frame_endpoint'].get('timestamp_ns') is None
    assert row['first_frame_endpoint']['presentation_claim'] is False
    assert first_frame_label(row) == '首帧未观测'


def test_pre_cancelled_native_startup_never_returns_a_presentation(tmp_path, current_candidate):
    source = _source('r13-cancel', harmony_trace(tmp_path / 'cancel.ftrace', [NORMAL]), platform='openharmony')
    manifest = dict(run_id='r13-cancel', config=_config(startup=dict(application='com.example.harmony')),
        sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'r13-cancel', 'r13-frozen', native_unit.implementation_identity(), kind='startup')
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request, cancelled=lambda: True)
