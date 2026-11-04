"""Synthetic three-hop waits through the native ABI and the real SVG renderer."""
import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from perfsage.vnext.legacy_report_adapter import adapt
from perfsage.vnext.native_preview_projection import project_previews
from perfsage.vnext.native_result_projection import trace_result
from perfsage.vnext.window_report import build_fence_window_payload
from test_native_parallel_1_sources_scopes import _config, _execute, _source


def chain_trace(path, *, relay_calls=True, equal_boundary=False, render_wait=False):
    rows = []
    names = {0: 'swapper', 100: 'com.example.main',
             200: 'A', 300: 'B', 400: 'C'}
    if render_wait:
        names[101] = 'RenderThread'

    def event(stamp, tid, body, cpu):
        pid = 100 if tid == 101 else tid
        rows.append((stamp, len(rows),
            f'{names[tid]}-{tid} ({pid}) [{cpu:03d}] .... {stamp:.9f}: {body}\n'))

    def switch(stamp, previous, following, state, cpu):
        event(stamp, previous, f'sched_switch: prev_pid={previous} prev_prio=120 '
              f'prev_state={state} ==> next_pid={following} next_prio=120', cpu)

    def wake(stamp, tid, target, cpu):
        event(stamp, tid, f'sched_wakeup: pid={target} prio=120 success=1 target_cpu=0', cpu)

    def call(start, end, tid, name, cpu):
        event(start, tid, f'print: B|{100 if tid == 101 else tid}|{name}', cpu)
        event(end, tid, 'print: E', cpu)

    for tid, cpu in [(100, 0), (200, 1), (300, 2), (400, 3)]:
        switch(.999, 0, tid, 'R', cpu)
    if render_wait:
        # A published RT dependency adds a fourth hop, RT -> main -> A -> B -> C.
        switch(.999, 101, 0, 'S', 4)
        wake(1.0925, 100, 101, 0)
        switch(1.093, 0, 101, 'R', 4)
        call(1.093, 1.099, 101, 'DrawFrames 42', 4)
        switch(1.103, 101, 0, 'S', 4)
    call(1, 1.1, 100, 'Choreographer#doFrame 42', 0)
    call(1.001, 1.094, 100, 'postAndWait', 0)
    call(1.003, 1.098, 200, 'A_wait_B', 1)
    if relay_calls:
        call(1.004, 1.097, 300, 'B_wait_C', 2)
    call(1.003, 1.099, 400, 'C_compute', 3)
    switch(1.002, 100, 0, 'S', 0)
    switch(1.010, 200, 0, 'S', 1)
    switch(1.020, 300, 0, 'S', 2)
    wake(1.060, 400, 300, 3)
    switch(1.060 if equal_boundary else 1.062, 0, 300, 'R', 2)
    wake(1.078, 300, 200, 2)
    switch(1.078 if equal_boundary else 1.080, 0, 200, 'R', 1)
    wake(1.090, 200, 100, 1)
    switch(1.092, 0, 100, 'R', 0)
    for tid, cpu in [(100, 0), (200, 1), (300, 2), (400, 3)]:
        switch(1.103, tid, 0, 'S', cpu)
    path.write_text(''.join(row for _, _, row in sorted(rows)), encoding='utf-8')
    return path


def rendered_threads_and_arrows(chart):
    renderer = Path(__file__).resolve().parents[1] / 'static' / 'frame_trace_evidence.js'
    script = r"""const fs=require('fs');require(process.argv[1]);
const target=JSON.parse(fs.readFileSync(0,'utf8'));
const html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target}});
process.stdout.write(JSON.stringify({threads:[...html.matchAll(/<text data-frame-trace-thread="(\d+)"/g)].map(m=>Number(m[1])),
arrows:(html.match(/marker-end=/g)||[]).length}));"""
    return json.loads(subprocess.check_output(['node', '-e', script, str(renderer)],
        input=json.dumps(chart).encode('utf-8')))


@pytest.mark.parametrize('kind', ['trace', 'fence-gap'])
@pytest.mark.parametrize('relay_calls', [True, False])
@pytest.mark.parametrize('equal_boundary', [False, True])
@pytest.mark.parametrize('render_wait', [False, True])
def test_three_hop_chain_keeps_intermediate_threads_to_svg(tmp_path, kind, relay_calls, equal_boundary, render_wait):
    path = chain_trace(tmp_path / 'chain.ftrace', relay_calls=relay_calls,
                       equal_boundary=equal_boundary, render_wait=render_wait)
    source = _source('chain', path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    rows = [dict(row=2, source_id='chain', kind=kind, start_ms=1000, end_ms=1110,
                 thread_id=100, application_name='com.example.main')] if kind == 'fence-gap' else []
    analysis = _execute(tmp_path, [source], kind=kind, rows=rows)['analysis']
    (tmp_path / 'native.json').write_text(json.dumps(analysis, ensure_ascii=False, indent=2), encoding='utf-8')
    assert all(not item.get('error') for item in analysis['sources'])
    if kind == 'trace':
        finding = next(item for item in analysis['findings'] if item['thread_id'] == 100)
        manifest = dict(run_id='native-parallel-1', config=_config(), sources=[source],
                        metrics=[], local_scopes=[], comparison_context={})
        payload = adapt(trace_result(analysis, manifest))
        views = [finding['frame_trace_window']]
    else:
        window = project_previews(analysis['window_calculations'][0])
        finding = next(item for item in window['details'] if item['thread_id'] == 100)
        payload = build_fence_window_payload(dict(analysis, windows=[window], trace_count=1))
        views = [finding['frame_trace_window'], window['raw_trace_window']]
    cause = (next(h for h in finding['hypotheses'] if h['mechanism'] == 'sleep_dependency'
                  and h['status'] == 'supported') if render_wait else finding['primary_conclusion'])
    assert cause['status'] == 'supported' and cause['mechanism'] == 'sleep_dependency'
    assert cause['sleep_detail']['blocker_thread_id'] == 400
    assert cause['thread_id'] == (101 if render_wait else 100)
    charts = [item['trace_evidence']['target'] for item in payload['frame']['items']
              if item.get('trace_evidence')]
    assert charts
    (tmp_path / 'report-charts.json').write_text(json.dumps(charts, ensure_ascii=False, indent=2), encoding='utf-8')
    expected = {(200, 100), (300, 200), (400, 300)}
    expected_threads = {100, 200, 300, 400}
    if render_wait:
        expected.add((100, 101))
        expected_threads.add(101)
    for chart in views + charts:
        assert expected_threads <= {int(track['thread_key']) for track in chart['tracks']}
        assert expected <= {(int(edge['source_thread']), int(edge['target_thread']))
                            for edge in chart['relations']}
    for chart in charts:
        rendered = rendered_threads_and_arrows(chart)
        assert expected_threads <= set(rendered['threads']), rendered
        assert rendered['arrows'] == len(expected), rendered
