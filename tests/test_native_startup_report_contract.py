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


def test_secondary_java_lock_and_scheduler_delay_mark_their_original_events():
    from test_saved_cause_event_refs import wait_fixture
    chart,facts=wait_fixture();result=saved_result()
    finding=result['findings'][0];row=result['startups'][0]
    observation=dict(row['observation'],thread_id=10,main_thread_id=10)
    row.update(source_id='A',start_ns=0,end_ns=200_000_000,observation=observation)
    finding.update(facts,scope_identity=dict(observation=observation),frame_trace_window=chart)
    lock=dict(id='lock',mechanism='lock_contention',status='supported',scheduler_state='sleep',
        impact_duration_ns=59_000_000,wait_detail=dict(caller='LoadedApk.java:1203',
            intervals=[dict(start_ns=21_000_000,end_ns=80_000_000)]))
    delay=dict(id='delay',mechanism='cpu_scheduling_delay',status='supported',
        scheduler_state='runnable',impact_duration_ns=10_000_000)
    finding['hypotheses']=[finding['primary_conclusion'],lock,delay]
    before=deepcopy(result)
    view=project(result)['startups'][0]['trace_view']
    assert {(m['rank'],m['id']) for m in view['evidence_events']} >= {
        (2,'function:32'),(3,'r1'),(3,'r2')}
    assert not any(c.get('unlocated') for c in view['evidence_causes'] if c['rank'] in (2,3))
    assert result==before


def test_saved_native_report_uses_original_three_page_template_without_recomputation():
    result=saved_result();before=deepcopy(result)
    with patch('perfsage.native_unit.execute',side_effect=AssertionError('no native rerun')), \
         patch('perfsage.startup_function_load.project_startup_function_loads',side_effect=AssertionError('no legacy calculations')):
        html=render_startup_report(result)
    assert '<body class="startup-report">' in html
    assert all('data-page-target="'+page+'"' in html for page in ('overview','issues','details'))
    assert all(text in html for text in ('codrax workbench 分析报告','启动流程统计','主要耗时','根因详情','measure高负载','73.08'))
    assert '<title>Codrax · 启动分析</title>' not in html
    assert '&quot;function_detail&quot;' not in html
    assert '200.00' in html and '自启动开始' in html
    assert result==before
    projected=project(result)['startups'][0]
    assert projected['response_us'] is None and projected['complete_us'] is None
    assert 'response' not in projected['durations_ms'] and 'content' not in projected['durations_ms']
    costs=[c for s in projected['flow_analysis']['stages'] for c in s['causes']]
    assert len(costs)==1 and costs[0]['impact_ms']==73.085


@pytest.mark.parametrize('scheduler,expected',[(True,'PASS'),(False,'PASS')])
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
    if not scheduler:
        assert calculation['findings'][0]['unknown_ns'] > 0
        assert not any(h.get('mechanism')=='function_load' and h.get('status')=='supported'
                       for h in calculation['findings'][0]['hypotheses'])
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
    assert [c['impact_ms'] for c in row['startup_display_causes']]==[73.085,20]
    assert len(row['trace_view']['focus_regions'])==2
    assert len(row['startup_causes'])==1
    assert len([c for s in row['flow_analysis']['stages'] for c in s['causes']])==1


def test_secondary_selectors_keep_canonical_order_without_promoting_unresolved_sleep():
    import json,re
    result=saved_result()
    supply=dict(id='supply',mechanism='cpu_supply',status='supported',thread_id=7,
        impact_duration_ns=20_000_000,scheduler_state='running',
        supply_counterfactual=dict(supply_ratio=.2,impact_duration_ns=20_000_000))
    sleep=dict(id='sleep',mechanism='sleep_dependency',status='supported',thread_id=7,
        impact_duration_ns=35_000_000,scheduler_state='sleep',sleep_detail=None,cause=None)
    result['findings'][0]['hypotheses'].extend([sleep,supply,deepcopy(supply),dict(supply,status='insufficient')])
    before=deepcopy(result)
    row=project(result)['startups'][0]
    assert [c['cause_id'] for c in row['startup_display_causes']]==['root','supply']
    assert [c['rank'] for c in row['startup_display_causes']]==[1,2]
    assert row['startup_causes'][0]['impact_ms']==73.085
    assert len(row['analysis_diagnostics']['unresolved'])==1
    html=render_startup_report(result)
    views=json.loads(re.search(r'const startupViews=(.*?);document.querySelectorAll',html).group(1))
    target=next(iter(views.values()))['trace_evidence']['target']
    assert len(target['focus_regions'])==2
    assert target['focus_regions'][1]['evidence_events']==[]
    assert target['focus_regions'][1]['evidence_binding']=='scope_only'
    assert 'data-startup-cause-rank="2"' in html
    assert '尚未定位的线索' in html and '不与首因累加' in html
    assert result==before


def test_startup_supply_reuses_saved_frame_bands_and_rebases_the_process_axis():
    result=saved_result();row=result['startups'][0];finding=result['findings'][0]
    finding['frame_trace_window']['source_id']='s'
    finding['hypotheses'].append(dict(id='supply',mechanism='cpu_supply',status='supported',thread_id=7,
        impact_duration_ns=15_000_000,scheduler_state='running',supply_counterfactual=dict(supply_ratio=.5)))
    finding['native_frame_work_facts']=dict(resource_context=dict(frequency_supply=dict(
        schema='cpu-frequency-supply/1',intervals=[dict(start_ns=1_020_000_000,end_ns=1_050_000_000,
            cpu=1,frequency=1_000_000,reference_frequency=2_000_000,compute_scale=1,compute_ratio=.5)])))
    row['startup_evidence']=dict(harmony_process=dict(schema='harmony-startup-process/1',
        start_ns=950_000_000,end_ns=1_200_000_000,duration_ns=250_000_000,phases=[]))
    before=deepcopy(result);projected=project(result)['startups'][0]
    band=projected['trace_view']['supply_bands'][0]
    assert band['rank']==2 and band['total_impact_ms']==15
    assert band['impact_scope']=='whole_startup'
    assert [(s['start_ms'],s['end_ms']) for s in band['segments']]==[(70,100)]
    assert band['segments'][0]['frequency']==1_000_000
    html=render_startup_report(result)
    assert 'saved-supply-band/1' in html and '整段影响估算' in html
    assert result==before
    finding['native_frame_work_facts']={}
    assert not project(result)['startups'][0]['trace_view'].get('supply_bands')


def test_guest_startup_keeps_main_and_render_first_with_native_blocker_membership():
    result=saved_result();finding=result['findings'][0]
    result['startups'][0]['startup_platform']='guest'
    facts=finding['frame_trace_window'];facts['source_id']='s'
    facts['preview_selection']=dict(schema='native-preview-selection/1',authoritative=True,source_id='s',
        fixed_thread_ids=[7,20],causal_thread_ids=[30],relation_ids=[])
    facts['tracks']=[dict(thread_key=str(tid),thread_id=tid,thread_name=name,thread_role=role,kind='state',
        events=[dict(id=f'state:{tid}',name='running',start_ns=1_000_000_000,end_ns=1_200_000_000,duration_ns=200_000_000)])
        for tid,name,role in [(30,'blocker','dependency'),(20,'RenderThread','render'),(7,'main','main')]]
    view=project(result)['startups'][0]['trace_view']
    assert view['thread_order']==['7','20']
    assert view['preview_selection']['causal_thread_ids']==[30]
    assert {t['thread_id'] for t in view['tracks']}=={7,20,30}



def test_startup_io_verdict_pins_original_wait_before_context_sampling(tmp_path):
    import hashlib,re
    text=STARTUP_TRACE.read_text(encoding='utf8')
    rows=text.splitlines()
    def emit(stamp,body):
        rows.append(f'com.example.app-100 ( 100) [000] .... {stamp:.9f}: '+body)
    emit(1.96,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    for i in range(400):
        a=1.972+i*.00004
        emit(a,'sched_switch: prev_pid=100 prev_prio=120 prev_state=R ==> next_pid=0 next_prio=120')
        emit(a+.00002,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    for i in range(200):
        a=1.9901+i*.00014
        emit(a,'sched_switch: prev_pid=100 prev_prio=120 prev_state=D ==> next_pid=0 next_prio=120')
        emit(a+.000001,'sched_blocked_reason: pid=100 io_wait=1 caller=io_schedule')
        rows.append(f'worker-200 ( 200) [001] .... {a+.00012:.9f}: sched_wakeup: pid=100 prio=120 success=1 target_cpu=0')
        emit(a+.00013,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    emit(2.045,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    rows.sort(key=lambda s:float(re.search(r' (\d+\.\d+): ',s).group(1)))
    path=tmp_path/'startup-io.ftrace';path.write_text('\n'.join(rows)+'\n',encoding='utf8')
    outcome=_execute(tmp_path,[_source('s',path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())],kind='startup')
    finding=next(f for f in outcome['analysis']['startup_calculations']['findings'] if f['thread_id']==100)
    assert any(h.get('mechanism')=='io_blocking' and h.get('status')=='supported' for h in finding['hypotheses']), (
        finding['states_ns'],[(h.get('mechanism'),h.get('status')) for h in finding['hypotheses']])
    chart=finding['frame_trace_window']
    track=next(t for t in chart['tracks'] if t['thread_id']==100 and t['kind']=='state')
    assert len(track['events'])<=380
    spans=[e for e in track['events'] if e['name'].lower()=='io']
    assert len(spans)==200
    assert sum(e['end_ns']-e['start_ns'] for e in spans)/1e6==pytest.approx(24)
