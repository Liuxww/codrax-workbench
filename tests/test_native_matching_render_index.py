"""Render-index pruning keeps the native matcher and evidence boundaries intact."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source


def render_request(directory, platform='mixed', render_name='DrawFrames {id}', render_pid=100):
    directory.mkdir(parents=True, exist_ok=True)
    sources, operations = [], []
    for side, identity in [('target', 41), ('baseline', 901)]:
        events = []
        names = {100: 'com.example.app', 101: 'custom-render-worker', 200: 'harmony.app'}

        def event(stamp, tid, body):
            pid = render_pid if tid == 101 else tid
            events.append((stamp, f'{names[tid]}-{tid} ({pid}) [000] .... {stamp:.9f}: {body}\n'))

        def call(tid, start, end, name):
            event(start, tid, f'print: B|{render_pid if tid == 101 else tid}|{name}')
            event(end, tid, 'print: E')

        for tid in names:
            event(.8, tid, f'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm={names[tid]} next_pid={tid} next_prio=120')
        if platform != 'harmony':
            call(100, 1., 1.1, f'Choreographer#doFrame {identity}')
            call(100, 1.002, 1.003, 'BusinessPaint')
        # Deliberate decoys in Harmony-only sources must not create render links.
        call(101, 1.005, 1.04, render_name.format(id=identity))
        call(101, 1.01, 1.015, 'RenderWork')
        if platform != 'aosp':
            call(200, 2., 2.1, f'H:ReceiveVsync name:WM_app vsyncId:{identity}')
            call(200, 2.002, 2.003, 'HarmonyPaint')
        for tid in names:
            event(2.2, tid, f'sched_switch: prev_comm={names[tid]} prev_pid={tid} prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
        path = directory / f'{side}.ftrace'
        path.write_text(''.join(row for _, row in sorted(events, key=lambda x: x[0])), encoding='utf8')
        source = _source(side, path, side=side, platform='all',
                         test_case_name='render-index', test_case_execution_id='A',
                         sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        sources.append(source)
        operations.append(dict(source_id=side, side=side, application_name='shared.app',
                               test_case_name='render-index', test_case_execution_id='A',
                               operation_name='open', operation_index=1,
                               start_us=800000, end_us=3000000, time_domain='trace'))
    config = _config('frame_duration')
    config['frame_platform'] = 'all'
    manifest = dict(run_id='render-index', config=config, sources=sources,
                    metrics=[], local_scopes=operations, comparison_context={})
    request = _request(manifest, 'render-index', 'render-index', native_unit.implementation_identity())
    request.update(frame_fact_window_ms=200, execution_slots=4,
                   input_assets=[dict(s, cache_directory=str(directory / 'facts' / s['source_id'])) for s in sources])
    return request


def render_profiles(outcome):
    matching = outcome['analysis']['comparison_contract']['frame_matching']
    assert matching['rows']
    return [row for row in matching['marker_profiles'] if row['role'] == 'render']


@pytest.mark.parametrize('name,accepted', [
    ('DrawFrames {id}', True), ('prefix#sYnCaNdDrAwFrAmE\t{id}', True),
    ('prefix.drawFrame {id}', True), ('\u00e9#DRAWFRAME {id}', True),
    ('drawFrame{id}', False), ('XdrawFrame {id}', False),
    ('prefix\tdrawFrame {id}', False), ('drawFrame {id}x', False),
    ('drawFrame 999999999999999999999999999', False),
])
def test_render_candidates_keep_original_regex(tmp_path, name, accepted):
    profiles = render_profiles(native_unit.execute(render_request(tmp_path, 'aosp', name)))
    assert bool(profiles) is accepted
    if accepted:
        assert any('RenderWork' in name for row in profiles for frame in row['frames'] for name in frame['names'])
    assert not list(tmp_path.rglob('*.psfacts'))


@pytest.mark.parametrize('platform', ['aosp', 'mixed', 'harmony'])
def test_render_source_demand_and_thread_ownership(tmp_path, platform):
    request = render_request(tmp_path, platform)
    profiles = render_profiles(native_unit.execute(request))
    assert bool(profiles) is (platform != 'harmony')
    if platform != 'harmony':
        # A custom worker in the same process remains eligible; another
        # process with the same recorded frame ID must not acquire that link.
        other = render_request(tmp_path / 'other-process', platform, render_pid=300)
        assert not render_profiles(native_unit.execute(other))
