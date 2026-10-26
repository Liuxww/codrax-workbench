"""Fence wake arrows retain both real endpoints beyond the state display cap."""
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
import pytest

from perfsage.vnext.native_preview_projection import project_previews
from perfsage.vnext.window_report import build_fence_window_payload
from test_native_parallel_1_sources_scopes import _execute, _source
from test_native_preview_causal_selection import trace


@pytest.mark.parametrize('transitions', [0, 110])
def test_fence_supply_blocker_keeps_late_waker_running_anchor(tmp_path, transitions):
    path = trace(tmp_path / 'supply-blocker.ftrace')
    lines = path.read_text(encoding='utf8').splitlines(True)
    # Uninstrumented worker work is quantified by scheduler/frequency facts;
    # do not let a single large named function outrank the supply estimate.
    lines = [line for line in lines if not ('rootWorker-400' in line and ': print:' in line)]
    # Enough genuine scheduling transitions to place the selected wake's
    # Running endpoint after the raw window's first 180 state rows.
    for index in range(transitions):
        stamp = 1.004 + index * .0002
        for time, prev, nxt in ((stamp, 400, 0), (stamp + .00001, 0, 400)):
            lines.append('rootWorker-400 (400) [003] .... %.9f: sched_switch: '
                         'prev_pid=%d prev_prio=120 prev_state=R ==> next_pid=%d next_prio=120\n'
                         % (time, prev, nxt))
    for stamp, frequency in ((.998, 500000), (1.104, 3000000)):
        lines.append('rootWorker-400 (400) [003] .... %.9f: cpu_frequency: state=%d cpu_id=3\n'
                     % (stamp, frequency))
    lines.sort(key=lambda line: float(re.search(r' (\d+\.\d+):', line).group(1)))
    path.write_text(''.join(lines), encoding='utf8')
    source = _source('supply-blocker', path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row = dict(row=2, source_id=source['source_id'], kind='fence-gap', start_ms=1000,
               end_ms=1105, platform='aosp', thread_id=100, refresh_hz=60,
               application_name='com.example.main')
    analysis = _execute(tmp_path, [source], kind='fence-gap', rows=[row])['analysis']
    window = analysis['window_calculations'][0]
    finding = next(detail for detail in window['details'] if detail['thread_id'] == 100)
    cause = finding['primary_conclusion']
    assert cause['mechanism'] == 'sleep_dependency'
    nested = cause
    while nested.get('sleep_detail'):
        nested = nested['sleep_detail']['root_cause']
    assert nested['mechanism'] == 'cpu_supply' and nested['status'] == 'supported'
    chart = window['raw_trace_window']
    assert {(edge['source_thread'], edge['target_thread']) for edge in chart['relations']} == {
        ('400', '200'), ('200', '100')}
    for edge in chart['relations']:
        assert edge['source_anchor_status'] == edge['target_anchor_status'] == 'observed'
        for side in ('source', 'target'):
            assert any(event['id'] == edge[side + '_event_id']
                       for track in chart['tracks'] if track['thread_key'] == edge[side + '_thread']
                       for event in track['events'])
    assert all(len(track['events']) <= 180 for track in chart['tracks'] if track['kind'] == 'state')
    payload = build_fence_window_payload(dict(analysis, windows=[project_previews(window)], trace_count=1))
    item = payload['frame']['items'][0]
    assert '供给不足' in json.dumps(item['target'], ensure_ascii=False)
    saved = tmp_path / 'item.json'
    saved.write_text(json.dumps(item), encoding='utf8')
    module = Path(__file__).resolve().parents[1] / 'static/frame_trace_evidence.js'
    script = ("require(process.argv[1]);const f=JSON.parse(require('fs').readFileSync(process.argv[2]));"
              "const h=PerfSageFrameTraceEvidence.render(f);"
              "console.log((h.match(/marker-end=/g)||[]).length)")
    count = subprocess.check_output([os.environ.get('PERFSAGE_TEST_NODE', 'node'), '-e', script,
                                     str(module), str(saved)], text=True)
    assert int(count.strip()) == 2
