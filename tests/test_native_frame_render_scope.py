"""Production-path regressions for full renderer scope and duration-first previews."""
import re
import hashlib
from pathlib import Path
import pytest
from perfsage import native_unit
from test_native_frame_report_parity import joint_trace
from perfsage.vnext.native_execution import _request
from perfsage.vnext.native_preview_projection import project_previews
from test_native_parallel_1_sources_scopes import _source, _config


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('render_start,render_end,delegated', [
    (1.012, 1.085, 73_000_000), (1.080, 1.085, 5_000_000),
    (1.095, 1.099, 0), (1.096, 1.099, 0)])
def test_only_same_frame_overlap_is_removed_from_main_sleep(
        tmp_path, format, render_start, render_end, delegated):
    from test_sys_native_facts import capture
    path = joint_trace(tmp_path / 'overlap.ftrace')
    text = path.read_text(encoding='utf8')
    text = text.replace('1.012000000:', f'{render_start:.9f}:')
    text = text.replace('1.013000000:', f'{render_start + .0001:.9f}:')
    text = text.replace('1.080000000: print: E', f'{render_end - .0001:.9f}: print: E')
    text = text.replace('1.085000000: print: E', f'{render_end:.9f}: print: E')
    second = re.sub(r'(\d+\.\d{9}):', lambda m: f'{float(m[1])+.6:.9f}:', text)
    second = second.replace('doFrame 42', 'doFrame 43').replace('DrawFrame 42', 'DrawFrame 43')
    lines = sorted((text + second).splitlines(), key=lambda line: float(line.split('.... ')[1].split(':')[0]))
    if format == 'text_ftrace':
        path.write_text('\n'.join(lines) + '\n', encoding='utf8')
    else:
        events = []
        for line in lines:
            match = re.search(r'-(\d+) \(\d+\).*? ([\d.]+): (\w+): (.*)', line)
            tid, stamp, kind, body = match.groups()
            fields = {'buf': body} if kind == 'print' else {
                key: int(value) if value.lstrip('-').isdigit() else value
                for key, value in re.findall(r'(\w+)=([^\s]+)', body)}
            events.append((round(float(stamp)*1e9), kind, int(tid), fields))
        path = capture(tmp_path / 'overlap.sys', events,
            names={100: 'com.example.app', 101: 'RenderThread'}, processes={100: 100, 101: 100})
    source = _source('overlap', path, format=format, platform='all',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config(); config['frame_platform'] = 'guest'
    manifest = dict(run_id='overlap', config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'overlap', 'overlap', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    analysis = native_unit.execute(request)['analysis']
    frames = [f for f in analysis['findings'] if f.get('frame_responsibility', {}).get('status') == 'linked']
    assert frames
    for frame in frames:
        assert frame['states_ns']['sleep'] == 79_000_000
        assert frame['frame_responsibility']['delegated_sleep_ns'] == delegated
        assert frame['analysis_states_ns']['sleep'] == 79_000_000 - delegated
        assert frame['frame_responsibility']['render_observed_ns'] == round((render_end-render_start)*1e9)
        assert frame['frame_components'][0]['finding']['frame_identities']
        assert (frame.get('sleep_investigation') or {}).get('segments')
        render_tid = frame['frame_components'][0]['thread_id']
        state_track = next(t for t in frame['frame_trace_window']['tracks']
                           if t['thread_id'] == render_tid and t['kind'] == 'state')
        for node in frame['wakeup_source_graph']['nodes']:
            if node['thread_id'] != render_tid or node['start_ns'] >= node['end_ns']:
                continue
            assert any(span['start_ns'] <= node['start_ns'] and span['end_ns'] >= node['end_ns']
                       for span in state_track['scope_ranges'])


def execute(tmp_path, sources, platform):
    # Repeated frame identity supplies the production population selector with
    # the same evidence used by the established post-wait regression fixture.
    path = Path(sources[0]['path'])
    text = path.read_text(encoding='utf8')
    repeat = re.sub(r'(\d+\.\d{9}):', lambda m: f'{float(m[1])+.6:.9f}:', text)
    repeat = repeat.replace('doFrame 42', 'doFrame 43').replace('DrawFrame 42', 'DrawFrame 43')
    path.write_text(text + repeat, encoding='utf8')
    sources=[dict(row,sha256=hashlib.sha256(path.read_bytes()).hexdigest()) for row in sources]
    config=_config();config['frame_platform']=platform
    manifest=dict(run_id='render-scope',config=config,sources=sources,metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'render-scope','render-scope',native_unit.implementation_identity())
    request['input_assets']=[dict(row,cache_directory=str(tmp_path/'facts'/row['source_id'])) for row in sources]
    return project_previews(native_unit.execute(request)['analysis'])


def test_full_renderer_after_post_wait_and_main_non_sleep_are_retained(tmp_path):
    path = joint_trace(tmp_path / 'complete.ftrace')
    text = path.read_text(encoding='utf8')
    text = text.replace('1.095000000: print: E', '1.020000000: print: E')
    text = text.replace('1.013000000: print: B|100|shader_compile',
                        '1.030000000: print: B|100|shader_compile')
    lines = text.splitlines(keepends=True)
    for i in range(100):
        stamp = 1.04 + i * .0001
        for t, body in ((stamp, f'B|100|render_detail_{i}'), (stamp + .00001, 'E')):
            lines.append(f'RenderThread-101 (100) [000] .... {t:.9f}: print: {body}\n')
    lines.sort(key=lambda line: float(line.split('.... ')[1].split(':')[0]))
    path.write_text(''.join(lines), encoding='utf8')
    analysis = execute(tmp_path, [_source('complete', path, platform='all')], 'guest')
    frame = next(f for f in analysis['findings'] if f['metric_kind'] == 'jank' and f.get('frame_trace_window'))
    result = frame
    assert result['states_ns']['running'] == 40_000_000
    assert result['states_ns']['runnable'] == 1_000_000
    assert result['states_ns']['sleep'] == 79_000_000
    assert result['analysis_states_ns']['sleep'] == 71_000_000
    handoff = result['frame_responsibility']
    assert handoff['delegated_sleep_ns'] == 8_000_000
    assert handoff['render_observed_ns'] == 73_000_000
    chart = frame['frame_trace_window']
    render = [t for t in chart['tracks'] if t['thread_key'] == '101']
    state = next(t for t in render if t['kind'] == 'state')
    # Preview also retains the 6 ms investigated through main-thread Sleep;
    # render_observed_ns above still measures only the same-frame callback.
    assert state['coverage']['requested_ns'] == 79_000_000
    slices = next(t['events'] for t in render if t['kind'] == 'slice')
    assert len(slices) >= 102
    assert {'shader_compile', 'render_detail_99'} <= {e['name'] for e in slices}
    # The nondelegated main Sleep still gets investigated, but the delegated
    # interval [1.012, 1.020) must never reappear in its dependency scopes.
    investigation = result.get('sleep_investigation') or {}
    assert investigation.get('segments')
    for segment in investigation.get('segments', []):
        start = segment.get('start_ns', segment.get('wait_start_ns'))
        end = segment.get('end_ns', segment.get('wait_end_ns'))
        if start is not None and end is not None:
            assert end <= 1_012_000_000 or start >= 1_020_000_000


def test_duration_first_state_selection_preserves_long_interval(tmp_path):
    path = tmp_path / 'dense.ftrace'
    rows = ['com.example.app-100 (100) [000] .... 0.990000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120\n',
            'com.example.app-100 (100) [000] .... 1.000000000: print: B|100|Choreographer#doFrame 42\n']
    stamp = 1.001
    for i in range(300):
        old, new = (100, 200) if i % 2 == 0 else (200, 100)
        if new == 100:
            rows.append(f'com.example.app-200 (100) [000] .... {stamp-.00000001:.9f}: sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0\n')
        rows.append(f'com.example.app-{old} (100) [000] .... {stamp:.9f}: sched_switch: prev_comm=com.example.app prev_pid={old} prev_prio=120 prev_state=S ==> next_comm=com.example.app next_pid={new} next_prio=120\n')
        stamp += .04 if i == 123 else .001
    rows.extend(['com.example.app-100 (100) [000] .... 1.500000000: print: E\n',
                 'com.example.app-100 (100) [000] .... 1.510000000: sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n'])
    path.write_text(''.join(rows), encoding='utf8')
    analysis = execute(tmp_path, [_source('dense', path, platform='all')], 'guest')
    frame = next(f for f in analysis['findings'] if f['metric_kind'] == 'jank' and f.get('frame_trace_window'))
    track = next(t for t in frame['frame_trace_window']['tracks'] if t['kind'] == 'state')
    assert any(abs(e['duration_ms'] - 40) < .001 for e in track['events'])
    assert track['omitted_state_count'] > 0
    assert track['omitted_state_ns'] > 0
    assert track['omitted_state_ranges']
    assert all(span['end_ms'] > span['start_ms'] for span in track['omitted_state_ranges'])


def test_renderer_tail_beyond_main_end_is_analyzed_and_drawn(tmp_path):
    path = joint_trace(tmp_path / 'tail.ftrace')
    text = path.read_text(encoding='utf8').replace(
        '1.085000000: print: E', '1.120000000: print: E')
    text += ('RenderThread-101 (100) [000] .... 1.105000000: print: B|100|late_submit\n'
             'RenderThread-101 (100) [000] .... 1.115000000: print: E\n')
    path.write_text(''.join(sorted(text.splitlines(keepends=True),
        key=lambda line: float(line.split('.... ')[1].split(':')[0]))), encoding='utf8')
    analysis = execute(tmp_path, [_source('tail', path, platform='all')], 'guest')
    frame = next(f for f in analysis['findings'] if f.get('frame_trace_window'))
    assert frame['frame_responsibility']['render_observed_ns'] == 108_000_000
    chart = frame['frame_trace_window']
    assert chart['end_ns'] == frame['end_ns']
    assert frame['end_ns'] == frame['scope']['do_frame_end_ns'] + 20_000_000
    assert any(e['name'] == 'late_submit' and not e['clipped']
        for t in chart['tracks'] if t['kind'] == 'slice' for e in t['events'])
    component = frame['frame_components'][0]['finding']
    assert component['end_ns'] == chart['end_ns']


@pytest.mark.parametrize('post_wait,render_pid', [(False, 100), (True, 999)])
def test_sleep_is_not_excluded_without_confirmed_handoff(tmp_path, post_wait, render_pid):
    path = joint_trace(tmp_path / 'unlinked.ftrace', post_wait=post_wait, render_process=render_pid)
    analysis = execute(tmp_path, [_source('unlinked', path, platform='all')], 'guest')
    frame = next(f for f in analysis['findings'] if f.get('frame_trace_window'))
    assert frame['states_ns']['sleep'] == 79_000_000
    handoff = frame.get('frame_responsibility') or {}
    assert handoff.get('delegated_sleep_ns', 0) == 0
    if render_pid == 100:
        assert handoff['render_observed_ns'] == 73_000_000
