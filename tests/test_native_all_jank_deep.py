"""Every detected jank enters native investigation without representative limits."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture


def request_for_population(tmp_path, format, window, limit):
    events = []
    def event(stamp, body):
        events.append((stamp, 'com.example.app-100 (100) [000] .... %.9f: %s\n' % (stamp, body)))
    event(.99, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    for index in range(6):
        start = 1.0 + index * .2
        event(start, 'print: B|100|Choreographer#doFrame %d' % (41 + index))
        event(start + .001, 'print: B|100|measure')
        event(start + .080, 'print: E')
        event(start + .090, 'print: B|100|jank_event_sync: jank_frames=6')
        event(start + .091, 'print: E')
        event(start + .100, 'print: E')
    event(2.2, 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    lines = [line for _, line in sorted(events)]
    if format == 'text_ftrace':
        path = tmp_path / 'all.ftrace'
        path.write_text(''.join(lines), encoding='utf8')
    else:
        rows = []
        for line in lines:
            tid, stamp, kind, body = re.search(r'-(\d+) \(\d+\).*? ([\d.]+): (\w+): (.*)', line).groups()
            fields = {'buf': body} if kind == 'print' else {
                key: int(value) if value.lstrip('-').isdigit() else value
                for key, value in re.findall(r'(\w+)=([^\s]+)', body)}
            rows.append((round(float(stamp)*1e9), kind, int(tid), fields))
        path = capture(tmp_path / 'all.sys', rows,
                       names={100: 'com.example.app'}, processes={100: 100})
    source = _source('all', path, format=format, platform='all',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config(); config['frame_platform'] = 'guest'
    # Persisted old configuration must not restrict the new full-population policy.
    config['iterative_analysis'].update(max_representatives_per_group=limit,
                                       max_residual_representatives_per_branch=limit)
    manifest = dict(run_id='all', config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'all', 'all', native_unit.implementation_identity(), output_profile='report')
    request.update(final_frame_results=True, frame_cards_only=True, defer_frame_explanations=True,
                   input_assets=[dict(source, cache_directory=str(tmp_path / 'facts'))])
    if window is not None: request['frame_fact_window_ms'] = window
    return request


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('window', [None, 200])
@pytest.mark.parametrize('limit', [0, 1])
def test_all_janks_are_initially_deep_despite_old_sampling_limits(tmp_path, format, window, limit):
    analysis = native_unit.execute(request_for_population(tmp_path, format, window, limit))['analysis']
    frames = [f for f in analysis['findings'] if f.get('side') == 'target' and f.get('metric_kind') == 'jank']
    assert len(frames) == 6
    assert all(f['analysis_depth'] == 'deep' for f in frames)
    plan = analysis['deep_investigation_plan']
    assert set(plan['representative_target_ids']) == {f['observation_id'] for f in frames}
    assert plan['analysis_policy'] == 'all_detected_jank/1'
    assert set(plan['target_observation_ids']) == {f['observation_id'] for f in frames}
    assert plan['deferred_target_ids'] == []
    assert analysis['representative_plan']['status'] == 'disabled'
    assert analysis['representative_plan']['groups'] == []
    assert not any(r['residual_seed_ids'] for r in plan['rounds'])
    assert not any(r['requested_fact_ids'] for r in plan['rounds'])


def test_full_population_resume_and_cancellation(tmp_path):
    request = request_for_population(tmp_path, 'text_ftrace', 200, 1)
    request.pop('defer_frame_explanations')
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.execute(request, cancelled=lambda: True)
    first = native_unit.execute(request)['analysis']
    completed = first['findings'][0]
    second = native_unit.execute(dict(request, completed_frame_results=[completed]))['analysis']
    assert len(first['findings']) == len(second['findings']) == 6
    assert all(f['analysis_depth'] == 'deep' for f in second['findings'])
    assert second['frame_results_reused'] == 1
    assert {f['observation_id'] for f in first['findings']} == {f['observation_id'] for f in second['findings']}
