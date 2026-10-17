"""The native path must use the existing report, not a replacement template."""
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
import pytest

from perfsage.startup_native_report import project
from perfsage.startup_report import render_startup_report
from test_native_parallel_1_sources_scopes import _source, _execute, STARTUP_TRACE


def saved_result():
    observation=dict(thread_id=7,main_thread_id=7,trace_id='trace',startup_type='cold')
    primary=dict(id='root',mechanism='function_load',status='supported',function='measure',
        impact_duration_ns=73_085_000,scheduler_state='running',
        function_detail=dict(name='measure',calls=2,exclusive_running_ns=73_085_000))
    finding=dict(source_id='s',observation_id='f',thread_id=7,start_ns=1_000_000_000,end_ns=1_200_000_000,
        primary_conclusion=primary,scope_identity=dict(observation=observation),hypotheses=[primary],
        frame_trace_window=dict(schema='native-frame-preview-facts/1',start_ns=1_000_000_000,
            end_ns=1_200_000_000,tracks=[],main_thread_key='7',relations=[]))
    row=dict(source_id='s',startup_id='start',side='target',application_name='demo',startup_platform='harmony',
        start_ns=1_000_000_000,end_ns=1_200_000_000,observation=observation,
        first_frame_endpoint=dict(status='observed',kind='application_draw_completed_fallback',timestamp_ns=1_200_000_000),
        stages=[dict(start_boundary='start',end_boundary='first',start_ns=1_000_000_000,
            end_ns=1_200_000_000,duration_ns=200_000_000)],report_measurements=dict(first_frame=200_000_000))
    return dict(native_startup_schema='native-startup-calculations/1',status='PASS',startups=[row],findings=[finding],
        applications=[dict(business_identity=dict(application_name='demo'),target_startup_count=1,baseline_startup_count=0)],errors=[])


def test_saved_native_report_uses_original_three_page_template_without_recomputation():
    result=saved_result();before=deepcopy(result)
    with patch('perfsage.native_unit.execute',side_effect=AssertionError('no native rerun')), \
         patch('perfsage.startup_function_load.project_startup_function_loads',side_effect=AssertionError('no legacy calculations')):
        html=render_startup_report(result)
    assert '<body class="startup-report">' in html
    assert all('data-page-target="'+page+'"' in html for page in ('overview','issues','details'))
    assert all(text in html for text in ('codrax分析报告','启动流程统计','主要耗时','根因详情','measure高负载','73.08'))
    assert '<title>Codrax · 启动分析</title>' not in html
    assert '&quot;function_detail&quot;' not in html
    assert '200.00' in html and '自启动开始' in html
    assert result==before
    projected=project(result)['startups'][0]
    assert projected['response_us'] is None and projected['complete_us'] is None
    assert 'response' not in projected['durations_ms'] and 'content' not in projected['durations_ms']
    costs=[c for s in projected['flow_analysis']['stages'] for c in s['causes']]
    assert len(costs)==1 and costs[0]['impact_ms']==73.085


@pytest.mark.parametrize('scheduler,expected',[(True,'PASS'),(False,'PARTIAL')])
def test_target_only_startup_is_not_incomplete_just_because_there_is_no_baseline(tmp_path,scheduler,expected):
    text=STARTUP_TRACE.read_text(encoding='utf8')
    if scheduler:
        text=('com.example.app-100 ( 100) [000] .... 1.960000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120\n'
              'RenderThread-101 ( 100) [001] .... 1.960000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=101 next_prio=120\n'+text+
              'com.example.app-100 ( 100) [000] .... 2.050000000: sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120\n'
              'RenderThread-101 ( 100) [001] .... 2.050000000: sched_switch: prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120\n')
    path=tmp_path/'startup.ftrace';path.write_text(text,encoding='utf8')
    outcome=_execute(tmp_path,[_source('s',path)],kind='startup')
    calculation=outcome['analysis']['startup_calculations']
    assert calculation['status']==expected
    diagnostics=outcome['diagnostics']['investigation']
    assert not any(d.get('reason')=='comparison_measurement_or_state_deltas_incomplete' for d in diagnostics['items'])
    assert len(calculation['startups'])==1
    assert calculation['applications'][0]['report_metrics']['first_frame']['baseline'] is None
    assert 'response' not in calculation['startups'][0]['report_measurements']
    assert '<body class="startup-report">' in render_startup_report(dict(calculation,native_startup_schema=calculation['schema']))


def test_baseline_input_keeps_original_comparison_template_and_no_fictitious_pair():
    result=saved_result();baseline=deepcopy(result['startups'][0]);baseline.update(side='baseline',source_id='b',startup_id='baseline')
    result['startups'].append(baseline)
    result['applications'][0]['baseline_startup_count']=1
    html=render_startup_report(result)
    assert '基线启动来源' in html and '统计基线明细' in html
    assert '未观测' in html
    assert project(result)['startups'][0]['startup_comparison']['status']=='unpaired'


def test_saved_supported_secondary_is_not_lost_or_promoted_from_insufficient():
    result=saved_result()
    extra=dict(mechanism='cpu_supply',status='supported',thread_id=7,
        impact_duration_ns=20_000_000,supply_counterfactual=dict(supply_ratio=.2,impact_duration_ns=20_000_000))
    result['findings'][0]['hypotheses'].extend([extra,dict(extra,status='insufficient',mechanism='io_blocking')])
    row=project(result)['startups'][0]
    assert len(row['supplementary_explanations'])==1
    assert row['supplementary_explanations'][0]['root_cause_id']=='cpu_supply'
    assert row['supplementary_explanations'][0]['impact_duration_ns']==20_000_000
