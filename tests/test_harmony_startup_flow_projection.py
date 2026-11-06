"""Saved native phases must survive the complete HTML projection chain."""
from copy import deepcopy
import json
import re
import shutil
import subprocess

import pytest

from perfsage.startup_native_report import project
from perfsage.startup_report import render_startup_report
from test_native_startup_report_contract import saved_result


@pytest.mark.parametrize('comparison', [False, True], ids=['single', 'comparison'])
@pytest.mark.parametrize('observed', [False, True], ids=['missing', 'observed'])
def test_report_renders_fixed_startup_stage_names(comparison, observed):
    node = shutil.which('node')
    if node is None:
        pytest.skip('Node.js is required to run the embedded report renderer')
    result = saved_result()
    row = result['startups'][0]
    if comparison:
        result['startups'].append(dict(row, side='baseline', startup_id='base'))
        result['applications'][0]['baseline_startup_count'] = 1
    if observed:
        row['observation'].update(response_ns=1_060_000_000, complete_ns=1_200_000_000)
        row['response_evidence'] = 'desktop_owned_swapBuffers_fallback'
        row['completion_evidence'] = 'external_Excel_interval_end'
        row['first_frame_endpoint'] = dict(row['first_frame_endpoint'], timestamp_ns=1_160_000_000)
        row['report_measurements'] = dict(response=60_000_000, present=100_000_000,
                                          content=40_000_000, first_frame=160_000_000,
                                          complete=200_000_000)
    html = render_startup_report(result)
    script = next(s for s in re.findall(r'<script>(.*?)</script>', html, re.S) if 'const startupViews=' in s)
    script = script.split('\n(() => {', 1)[0]
    keys = re.findall(r'data-startup-trace="([^"]+)"', html)
    runner = """
const nodes = %s.map(key => ({dataset:{startupTrace:key}}));
globalThis.document = {addEventListener(){}, querySelectorAll(){return nodes;}};
%s
console.log(JSON.stringify(nodes.map(node=>node.innerHTML)));
""" % (json.dumps(keys), script)
    rendered = json.loads(subprocess.run([node], input=runner, encoding='utf-8',
                                         capture_output=True, check=True).stdout)
    assert len(rendered) == 1
    markup = rendered[0]
    assert re.findall(r'<strong>(响应|首帧|完成)</strong>', markup) == ['响应', '首帧', '完成']
    assert ('本次目标时序' in html) == comparison
    if observed:
        assert re.findall(r'<option value="phase:\d+">(\w+) ·', markup) == ['响应', '首帧', '完成']
        assert '边界未观测' not in markup
    else:
        assert markup.count('边界未观测</span>') == 3
        assert '自启动开始至首帧绘制完成 · 200.00 ms' in markup
        assert '>阶段未确认</text>' in markup
        assert '>0.00ms～200.00ms</text>' not in markup
        assert '<option value="phase:' not in markup


def test_native_process_axis_flow_and_root_ranges_reach_html_without_reanalysis():
    result=saved_result();row=result['startups'][0]
    row['observation'].update(response_ns=1_060_000_000,complete_ns=1_240_000_000)
    row['completion_evidence']='external_Excel_interval_end'
    origin=950_000_000;end=1_250_000_000
    row['startup_evidence']={'harmony_process':dict(schema='harmony-startup-process/1',
        start_ns=origin,end_ns=end,duration_ns=end-origin,phases=[dict(id='process_initialization',
        start_ns=origin,end_ns=1_100_000_000,duration_ns=150_000_000,status='observed',
        scheduler=dict(measurement='scheduler_overlap/1',status='partial',running_ns=80_000_000,
                       runnable_ns=0,sleep_ns=0,uninterruptible_ns=0,io_ns=0,unobserved_ns=70_000_000))],
        execution_flow=dict(schema='startup-execution-flow/1',complete=True,
            segments=[[origin,1_100_000_000,'MainThread::Attach',7,4,12,18,'observed'],
                      [1_100_000_000,end,'JsUIAbility::OnStart',7,5,19,25,'observed']]),
        root_intervals=[dict(id='root',intervals=[[1_020_000_000,1_050_000_000],[1_100_000_000,1_140_000_000]])])}
    before=deepcopy(result)
    projected=project(result)['startups'][0]
    assert projected['trace_view']['duration_ms']==300
    assert projected['startup_causes'][0]['impact_ms']==73.085
    assert projected['trace_view']['focus_regions'][0]['ranges']==[
        dict(start_ms=70,end_ms=100),dict(start_ms=150,end_ms=190)]
    html=render_startup_report(result)
    views=json.loads(re.search(r'const startupViews=(.*?);document.querySelectorAll',html).group(1))
    target=next(iter(views.values()))['trace_evidence']['target']
    assert target['start_ns']==origin and target['duration_ms']==300
    assert [p['label'] for p in target['overview_stages']]==['进程准备与初始化']
    assert target['overview_stages'][0]['scheduler']['running_ns']==80_000_000
    assert [p['label'] for p in target['overview_phases'][:3]]==['响应','首帧','完成']
    assert [(p['start_ms'],p['end_ms']) for p in target['overview_phases'][:3]]==[(50,110),(110,250),(250,290)]
    assert all(p.get('native_phase_id') is None for p in target['overview_phases'])
    assert all('JsUIAbility' not in p['label'] for p in target['overview_stages'])
    assert all('整体取证' not in p['label'] for p in target['overview_stages'])
    assert result==before


def test_old_saved_results_do_not_turn_whole_window_causes_into_execution_flow():
    html=render_startup_report(saved_result())
    views=json.loads(re.search(r'const startupViews=(.*?);document.querySelectorAll',html).group(1))
    target=next(iter(views.values()))['trace_evidence']['target']
    assert all('整体取证' not in p['label'] for p in target.get('overview_stages',[]))
