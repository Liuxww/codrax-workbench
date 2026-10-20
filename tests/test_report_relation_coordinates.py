"""Typed native relation coordinates survive the real report consumer."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

from perfsage.vnext.legacy_report_adapter import _marked_sleep_wakeup_chain, adapt
from test_preview_sleep_integrity import sample


def test_native_ns_takes_precedence_and_preserves_identity_and_input():
    window,finding,hypothesis=sample()
    window['source_id']=finding['source_id']='source-a'
    original=window['relations'][0]
    original.update(id='native-wake',source_id='source-a',source_ns=130_000_000,
        target_ns=130_000_000,source_ms=999,target_ms=999,
        source_event_id='work',target_event_id='main-wait')
    before=deepcopy((window,finding,hypothesis))
    view=_marked_sleep_wakeup_chain(window,finding,hypothesis)
    edge=view['relations'][0]
    assert edge['id']=='native-wake' and edge['source_id']=='source-a'
    assert (edge['source_thread'],edge['target_thread'],edge['source_lines'])==('20','10',[1,2])
    assert (edge['source_event_id'],edge['target_event_id'])==('work','main-wait')
    assert (edge['source_ns'],edge['target_ns'])==(130_000_000,130_000_000)
    assert (edge['source_ms'],edge['target_ms'])==(30,30)
    assert (window,finding,hypothesis)==before


@pytest.mark.parametrize('stamp',[99_999_999,200_000_000,200_000_001,None,True,130_000_000.5])
def test_native_missing_invalid_or_outside_half_open_stamp_is_not_graph_end(stamp):
    window,finding,hypothesis=sample()
    window.pop('unavailable_relation_count')
    window['relations'][0]['target_ns']=stamp
    # A plausible old ms or graph clip must not rescue an invalid typed ns.
    assert _marked_sleep_wakeup_chain(window,finding,hypothesis) is None


@pytest.mark.parametrize('stamp',[None,float('nan'),float('inf'),True])
def test_legacy_missing_or_nonfinite_stamp_leaves_an_unbound_gap(stamp):
    window,finding,hypothesis=sample()
    window['relations'][0]['target_ms']=stamp
    assert _marked_sleep_wakeup_chain(window,finding,hypothesis) is None


def test_legacy_relative_ms_uses_saved_chart_origin_with_decimal_precision():
    window,finding,hypothesis=sample()
    window['start_ns']=100_000_001
    window['relations'][0].update(source_ms=29.999999,target_ms=29.999999)
    view=_marked_sleep_wakeup_chain(window,finding,hypothesis)
    assert view['relations'][0]['target_ms']==29.999999
    assert view['relations'][0]['target_event_id']=='main-wait'


def test_no_saved_relation_never_falls_back_to_graph_cropping_or_other_source():
    window,finding,hypothesis=sample()
    window.pop('unavailable_relation_count')
    window['relations']=[]
    assert _marked_sleep_wakeup_chain(window,finding,hypothesis) is None


def test_native_schema_missing_timestamp_is_a_gap_not_formatter_failure():
    window,finding,hypothesis=sample()
    window['schema']='native-frame-preview-facts/1'
    for track in window['tracks']:
        for event in track['events']:
            event.update(start_ns=window['start_ns']+int(event.pop('start_ms')*1e6),
                end_ns=window['start_ns']+int(event.pop('end_ms')*1e6))
            event['duration_ns']=event['end_ns']-event['start_ns']
    window['relations'][0].pop('target_ms')
    window['relations'][0].update(source_ns=130_000_000)
    before=deepcopy(window)
    assert _marked_sleep_wakeup_chain(window,finding,hypothesis) is None
    assert window==before
    window,finding,hypothesis=sample()
    window['source_id']=finding['source_id']='source-a'
    window['relations'][0]['source_id']='source-b'
    assert _marked_sleep_wakeup_chain(window,finding,hypothesis) is None


def test_actual_native_outcome_adapt_and_existing_js_render(tmp_path):
    from test_native_parallel_1_sources_scopes import _execute,_source
    path=tmp_path/'native-wake.ftrace'
    # Separate-process worker: a joined RenderThread's Running responsibility
    # legitimately replaces main Sleep, so it cannot exercise this consumer.
    path.write_text('''com.example.app-100 (100) [000] .... 0.999000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120
Worker-200 (200) [001] .... 0.999000000: sched_switch: prev_pid=200 prev_prio=120 prev_state=R ==> next_pid=201 next_prio=120
com.example.app-100 (100) [000] .... 1.000000000: print: B|100|Choreographer#doFrame 42
com.example.app-100 (100) [000] .... 1.001000000: print: B|100|postAndWait
com.example.app-100 (100) [000] .... 1.002000000: sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120
busy-201 (201) [001] .... 1.080000000: sched_switch: prev_pid=201 prev_prio=120 prev_state=R ==> next_pid=200 next_prio=120
Worker-200 (200) [001] .... 1.090000000: sched_wakeup: pid=100 prio=120 success=1 target_cpu=0
swapper-0 (0) [000] .... 1.092000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120
com.example.app-100 (100) [000] .... 1.094000000: print: E
com.example.app-100 (100) [000] .... 1.100000000: print: E
com.example.app-100 (100) [000] .... 1.101000000: sched_switch: prev_pid=100 prev_prio=120 prev_state=R ==> next_pid=0 next_prio=120
Worker-200 (200) [001] .... 1.102000000: sched_switch: prev_pid=200 prev_prio=120 prev_state=S ==> next_pid=201 next_prio=120
''',encoding='utf8')
    outcome=_execute(tmp_path,[_source('typed-wake',path,platform='aosp',
        sha256=hashlib.sha256(path.read_bytes()).hexdigest())])
    analysis=outcome['analysis']
    raw=[edge for finding in analysis['findings']
        for edge in finding['frame_trace_window']['relations'] if edge['kind']=='wakeup']
    assert raw and all(isinstance(edge['target_ns'],int) for edge in raw)
    before=json.dumps(analysis,sort_keys=True)
    report=adapt(analysis,explanation_source=lambda *args,**kwargs:{})
    assert json.dumps(analysis,sort_keys=True)==before
    assert report['frame']['items']
    frame=report['frame']['items'][0]
    chart=frame['trace_evidence']['target']
    assert chart['relations']
    node=os.environ.get('PERFSAGE_TEST_NODE') or shutil.which('node')
    if not node:pytest.skip('Node is needed for the actual existing renderer')
    script="const fs=require('fs');require(process.argv[1]);const f=JSON.parse(fs.readFileSync(0,'utf8'));process.stdout.write(PerfSageFrameTraceEvidence.render(f));"
    result=subprocess.run([node,'-e',script,str(Path(__file__).parents[1]/'static/frame_trace_evidence.js')],
        input=json.dumps(frame,ensure_ascii=False),text=True,encoding='utf8',capture_output=True,timeout=20)
    assert result.returncode==0,result.stderr
    assert 'marker-end=' in result.stdout
    assert 'com.example.app' in result.stdout and 'Worker' in result.stdout
