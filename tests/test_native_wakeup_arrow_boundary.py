"""Recorded wake endpoints survive same-timestamp scheduler boundaries."""
import hashlib
import json
import re
import subprocess
from pathlib import Path

import pytest

from perfsage.vnext.native_preview_projection import project_previews
from perfsage.vnext.window_report import build_fence_window_payload
from test_native_parallel_1_sources_scopes import _execute, _source
from test_native_preview_causal_selection import trace


@pytest.mark.parametrize('dense', [False, True])
@pytest.mark.parametrize('offset_ns', [-1000, -1, 0, 1, 999, 1000])
def test_recorded_waker_running_start_boundary_reaches_report(tmp_path, dense, offset_ns):
    same_or_earlier_us = offset_ns // 1000 <= 0
    path = trace(tmp_path / 'boundary.ftrace')
    stamp = f'{(1090000000 + offset_ns) / 1e9:.9f}'
    text = path.read_text(encoding='utf-8').replace(
        '1.080000000: sched_switch', stamp + ': sched_switch')
    lines = text.splitlines(True)
    if dense:
        # More than 180 source states precede the selected wake. Its endpoint
        # must be pinned rather than depending on ordinary context sampling.
        for index in range(200):
            ns = 1001000000 + index * 30000
            for delta, previous, following, state in [(0, 200, 0, 'S'), (10000, 0, 200, 'R')]:
                lines.append(
                    f'selectedWorker-200 (200) [001] .... {(ns + delta) / 1e9:.9f}: '
                    f'sched_switch: prev_pid={previous} prev_prio=120 prev_state={state} '
                    f'==> next_pid={following} next_prio=120\n')
    lines.sort(key=lambda line: float(re.search(r' (\d+\.\d+):', line).group(1)))
    path.write_text(''.join(lines), encoding='utf-8')
    source = _source('boundary', path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row = dict(row=2, source_id='boundary', kind='fence-gap', start_ms=1000,
               end_ms=1110, thread_id=100, application_name='com.example.main')
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=[row])['analysis']
    assert all(not source.get('error') for source in analysis['sources'])
    window = project_previews(analysis['window_calculations'][0])
    cause = next(detail for detail in window['details'] if detail['thread_id'] == 100)['primary_conclusion']
    assert cause['status'] == 'supported' and cause['mechanism'] == 'sleep_dependency'
    assert cause['sleep_detail']['blocker_thread_id'] == 400
    # Verify both the per-finding preview and the strict requested-window view.
    views = [detail['frame_trace_window'] for detail in window['details'] if detail['thread_id'] == 100]
    views.append(window['raw_trace_window'])
    for view in views:
        edge = next(edge for edge in view['relations'] if edge['source_thread'] == '200')
        assert edge['target_thread'] == '100' and edge['target_anchor_status'] == 'observed'
        assert edge['source_anchor_status'] == ('observed' if same_or_earlier_us else 'unavailable')
        if same_or_earlier_us:
            event = next(event for track in view['tracks'] for event in track['events']
                         if event['id'] == edge['source_event_id'])
            assert event['name'] == 'Running'
            assert event['start_ms'] <= edge['source_ms'] <= event['end_ms']
    payload = build_fence_window_payload(dict(analysis, windows=[window], trace_count=1))
    chart = next(item['trace_evidence']['target'] for item in payload['frame']['items']
                 if item.get('trace_evidence'))
    assert len(chart['relations']) == len(chart['preview_selection']['relation_ids']) == 2
    renderer = Path(__file__).resolve().parents[1] / 'static' / 'frame_trace_evidence.js'
    script = '''const fs=require('fs');require(process.argv[1]);
const target=JSON.parse(fs.readFileSync(0,'utf8'));
const html=globalThis.PerfSageFrameTraceEvidence.render({trace_evidence:{target}});
console.log((html.match(/marker-end=/g)||[]).length);'''
    arrows = int(subprocess.check_output(['node', '-e', script, str(renderer)],
                                        input=json.dumps(chart).encode('utf-8')))
    assert arrows == (2 if same_or_earlier_us else 1)


@pytest.mark.parametrize('offset_ns', [-1000, -1, 0, 1, 1000])
def test_wakeup_at_frame_right_boundary_remains_excluded(tmp_path, offset_ns):
    path = trace(tmp_path / 'frame-end.ftrace')
    stamp = f'{(1100000000 + offset_ns) / 1e9:.9f}'
    text = path.read_text(encoding='utf-8').replace(
        '1.090000000: sched_wakeup', stamp + ': sched_wakeup').replace(
        '1.092000000: sched_switch', '1.100500000: sched_switch')
    text = ('com.example.main-100 (100) [000] .... 0.999100000: print: B|100|Choreographer#doFrame 41\n'
            'com.example.main-100 (100) [000] .... 1.000000000: print: E\n' + text)
    lines = sorted(text.splitlines(True), key=lambda line: float(re.search(r' (\d+\.\d+):', line).group(1)))
    path.write_text(''.join(lines), encoding='utf-8')
    source = _source('frame-end', path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    analysis = _execute(tmp_path, [source])['analysis']
    finding = next(row for row in analysis['findings'] if row['thread_id'] == 100)
    assert finding['primary_conclusion']['status'] == 'supported'
    assert finding['primary_conclusion']['mechanism'] == 'sleep_dependency'
    assert finding['end_ns'] == 1100000000
    chart = finding['frame_trace_window']
    main_edges = [edge for edge in chart['relations'] if edge['target_thread'] == '100']
    assert len(main_edges) == (1 if offset_ns < 0 else 0)
    assert len(chart['relations']) == (2 if offset_ns < 0 else 1)
