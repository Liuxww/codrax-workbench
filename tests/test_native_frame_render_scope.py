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
    assert result['analysis_states_ns']['sleep'] == 70_000_000
    handoff = result['frame_responsibility']
    assert handoff['delegated_sleep_ns'] == 9_000_000
    assert handoff['render_observed_ns'] == 73_000_000
    chart = frame['frame_trace_window']
    render = [t for t in chart['tracks'] if t['thread_key'] == '101']
    state = next(t for t in render if t['kind'] == 'state')
    assert state['coverage']['requested_ns'] == 73_000_000
    slices = next(t['events'] for t in render if t['kind'] == 'slice')
    assert len(slices) >= 102
    assert {'shader_compile', 'render_detail_99'} <= {e['name'] for e in slices}
    # The nondelegated main Sleep still gets investigated, but the delegated
    # interval [1.011, 1.020) must never reappear in its dependency scopes.
    investigation = result.get('sleep_investigation') or {}
    assert investigation.get('segments')
    for segment in investigation.get('segments', []):
        start = segment.get('start_ns', segment.get('wait_start_ns'))
        end = segment.get('end_ns', segment.get('wait_end_ns'))
        if start is not None and end is not None:
            assert end <= 1_011_000_000 or start >= 1_020_000_000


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
    assert chart['end_ns'] == frame['end_ns'] + 20_000_000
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
