import importlib.util
import json
import logging
import re
from pathlib import Path

import pytest

from perfsage.startup_analysis import analyze_startups, describe_startup, validate_startup, union_duration
from perfsage.startup_pipeline import run_startup_analysis
from perfsage.startup_report import render_startup_report
from perfsage.startup_trace import parse_ftrace
from perfsage.startup_segments import execution_segments
from perfsage.startup_dependencies import critical_dependencies


@pytest.fixture(autouse=True)
def restore_pipeline_logger():
    logger=logging.getLogger('perfsage.pipeline')
    handlers,level,propagate=list(logger.handlers),logger.level,logger.propagate
    yield
    logger.handlers=handlers
    logger.setLevel(level)
    logger.propagate=propagate


def row(side='target',sid='1',**kw):
    return dict(dict(side=side,startup_id=sid,trace_id=side,application_name='app',trace_path='unused',
                     process_id=10,start_us=0,response_us=1000,first_frame_us=100000,complete_us=150000),**kw)


def facts(duration=20000,name='work'):
    return dict(start_us=0,end_us=2200000,diagnostics={},states=[],slices=[dict(id=1,thread_id=10,thread_name='app',
        process_id=10,thread_role='main',name=name,path=[name],start_us=2000,end_us=2000+duration,depth=0)])


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_explicit_startup_comparison_needs_no_case_or_operation(platform):
    target=describe_startup(row(platform=platform,first_frame_us=140000),facts(40000))
    baseline=describe_startup(row('baseline',platform=platform,first_frame_us=100000),facts(20000))
    result=analyze_startups([target,baseline])
    app=result['applications'][0]
    assert app['target_count']==app['baseline_count']==1
    assert app['metrics']['first_frame']['target']['median']==140
    assert app['metrics']['first_frame']['baseline']['median']==100
    assert any(f['delta_ms']==20 for f in result['findings'])
    assert all(not s.get('test_case_name') and not s.get('operation_name') for s in result['startups'])
    summary=result['population_summaries'][0]
    assert summary['baseline_count']==1 and summary['platform']==platform
    assert summary['test_case_name']==summary['operation_name']==''


@pytest.mark.parametrize('baseline',[False,True])
def test_startup_details_statistics_precede_timeline_and_causes_are_selectable(baseline):
    measured=facts(40000)
    measured['states']=[dict(thread_id=10,start_us=0,end_us=150000,state='Running')]
    rows=[describe_startup(row(sid=str(i)),measured) for i in range(2)]
    if baseline:rows.append(describe_startup(row('baseline'),facts()))
    result=analyze_startups(rows)
    original=json.dumps(result,ensure_ascii=False,sort_keys=True)
    html=render_startup_report(result)
    body=html.split('<section id="details"',1)[1].split('</section>',1)[0]
    assert body.count('data-startup-instance="app"')==2
    assert 'data-startup-instance-nav' in body
    for article in re.findall(r'<article id="startup-.*?</article>',body,re.S):
        assert article.index('启动阶段统计') < article.index('data-startup-trace=')
        assert 'data-startup-cause-title=' in article
        assert '<details open data-startup-problem-start=' not in article
    assert json.dumps(result,ensure_ascii=False,sort_keys=True)==original


def test_local_increase_survives_faster_total_startup():
    t=describe_startup(row(first_frame_us=80000),facts(40000))
    b=describe_startup(row('baseline'),facts(20000))
    result=analyze_startups([t,b])
    assert result['applications'][0]['metrics']['first_frame']['target']['median']==80
    assert result['findings'][0]['delta_ms']==20
    assert result['findings'][0]['expected_benefit_ms'] is None


def test_each_startup_conclusion_uses_local_increment_not_absolute_cost():
    def measured(side,sid,first_cost,second_cost):
        f=facts(first_cost,'largeWork')
        f['slices'].append(dict(f['slices'][0],id=2,name='smallWork',path=['smallWork'],
            start_us=60000,end_us=60000+second_cost))
        f['states']=[dict(thread_id=10,start_us=0,end_us=200000,state='Running')]
        return describe_startup(row(side,sid,complete_us=None),f)
    base=measured('baseline','b',40000,2000)
    first=measured('target','t1',42000,12000)
    second=measured('target','t2',55000,2000)
    result=analyze_startups([first,second,base])
    assert first['regression_causes'][0]['function_name']=='smallWork'
    assert first['regression_causes'][0]['delta_ms']==10
    assert second['regression_causes'][0]['function_name']=='largeWork'
    assert second['regression_causes'][0]['delta_ms']==15
    assert [f['degradation_ms'] for f in result['findings']]==sorted(
        [f['degradation_ms'] for f in result['findings']],reverse=True)
    html=render_startup_report(result)
    assert '本次主要耗时增加' in html


def test_single_startup_flow_uses_measured_leaf_costs_not_comparisons():
    f=facts(60000,'bindApplication')
    f['slices'].extend([
        dict(f['slices'][0],id=2,name='makeApplication',path=['bindApplication','makeApplication'],
             depth=1,start_us=10000,end_us=30000),
        dict(f['slices'][0],id=3,name='postStartupAnimation',path=['postStartupAnimation'],
             start_us=110000,end_us=500000)])
    f['states']=[dict(thread_id=10,start_us=0,end_us=500000,state='Running')]
    described=describe_startup(row(complete_us=None),f)
    stages=described['flow_analysis']['stages']
    init=next(s for s in stages if s['stage']=='bindApplication')
    assert init['duration_ms']==60
    assert sum(c['duration_ms'] for c in init['causes'])==60
    assert next(c for c in init['causes'] if c['function_name']=='makeApplication')['duration_ms']==20
    assert sum(s['duration_ms'] for s in stages if s['group']!='首帧后观察')==100
    result=analyze_startups([described])
    assert result['analysis_mode']=='single'
    assert not any('postStartupAnimation' in finding['name'] for finding in result['findings'])
    html=render_startup_report(result)
    visible=re.sub(r'<script>.*?</script>','',html,flags=re.S)
    assert all(word not in visible for word in ('目标','基线','差异','差值'))
    assert 'bindApplication' in html and '完成</td>' in html and '未观测' in html
    assert '启动事务分发' not in html and '首帧准备' not in html


def test_startup_flow_names_follow_trace_markers():
    from perfsage.startup_flow import lifecycle_label, flow_display_name
    assert lifecycle_label('H:JsUIAbility::Init','harmony')=='JsUIAbility::Init'
    assert lifecycle_label('bindApplication','aosp')=='bindApplication'
    assert flow_display_name('启动事务分发','harmony')=='未识别'
    assert flow_display_name('应用模块加载','harmony')=='JsAbilityStage::LoadModule'


def test_adjacent_unknown_startup_flow_is_one_measured_range():
    from perfsage.startup_flow import official_flow_stages,flow_range_label
    parts=[dict(stage='未识别',group='启动过程',start_us=i*1000,end_us=(i+1)*1000,
        duration_ms=1,causes=[{'cause_id':str(i),'title':'work'}],render_work=[]) for i in range(2)]
    grouped=official_flow_stages(parts)
    assert len(grouped)==1
    assert grouped[0]['duration_ms']==2
    assert len(grouped[0]['work_segments'])==2
    assert len(grouped[0]['causes'])==2
    assert flow_range_label(grouped[0],0)=='0.00ms～2.00ms'
    assert parts[0]['end_us']==1000


def test_report_flow_never_extends_beyond_the_last_startup_boundary():
    described=describe_startup(row(complete_us=None),facts())
    result=analyze_startups([described])
    original_end=result['startups'][0]['flow_analysis']['stages'][-1]['end_us']
    html=render_startup_report(result)
    views,_=json.JSONDecoder().raw_decode(html.split('const startupViews=',1)[1])
    view=next(iter(views.values()))['trace_evidence']['target']
    assert view['duration_ms']==100
    assert all(p['end_ms']<=100 for p in view['overview_stages'])
    assert result['startups'][0]['flow_analysis']['stages'][-1]['end_us']==original_end


def test_missing_response_and_completion_do_not_invent_phase_boundaries():
    from perfsage.startup_milestones import startup_phase_data
    row=dict(start_us=1000,first_frame_us=101000,response_us=None,complete_us=201000,
        evidence_end_us=201000,milestone_evidence=dict(response='desktop_presentation_not_observed',
            first_frame='application_swapBuffers_fallback',complete='external_Excel_interval_end'))
    phases=startup_phase_data(row)['overview_phases']
    assert [p['label'] for p in phases]==['0.00ms～100.00ms','完成']
    assert phases[0]['status']=='boundary_not_observed'
    row['first_frame_us']=None
    phases=startup_phase_data(row)['overview_phases']
    assert len(phases)==1 and phases[0]['label']=='0.00ms～200.00ms'
    row.update(response_us=21000,first_frame_us=101000)
    row['milestone_evidence']['response']='desktop_owned_swapBuffers_fallback'
    assert [p['label'] for p in startup_phase_data(row)['overview_phases']]==['响应','首帧','完成']


def test_official_startup_flow_groups_nested_work_and_gaps_without_changing_costs():
    from perfsage.startup_flow import official_flow_stages
    names=['JsAbilityStage::LoadModule','未识别','JSPandaFileExecutor::ExecuteFromAbcFile',
           'JsAbilityStage::OnCreate','JsUIAbility::Init','FlushLayoutTask']
    parts=[dict(stage=name,group='首帧',start_us=i*1000,end_us=(i+1)*1000,
                duration_ms=1,causes=[{'title':name}],render_work=[]) for i,name in enumerate(names)]
    grouped=official_flow_stages(parts,'harmony')
    assert [p['stage'] for p in grouped]==['Application & Ability 初始化','Ability / AbilityStage 生命周期','加载绘制首页']
    assert [p['duration_ms'] for p in grouped]==[3,2,1]
    assert [c for p in grouped for c in p['causes']]==[c for p in parts for c in p['causes']]
    assert parts[0]['end_us']==1000
    assert official_flow_stages([dict(parts[0],stage='未识别')],'harmony')[0]['stage']=='阶段边界未确认'


def test_startup_interval_union_accepts_mixed_fact_and_result_containers():
    from perfsage.startup_dependencies import _union
    assert _union([[2,4],(0,3),[0,1],(4,6)])==[[0,6]]


def test_startup_chart_keeps_multihop_wakeup_and_blocker_states():
    f=facts()
    f['thread_names']={10:'app',20:'worker',30:'service'}
    f['states']=[dict(thread_id=tid,start_us=2000,end_us=22000,state='Sleep' if tid!=30 else 'Running')
                 for tid in (10,20,30)]
    f['slices'] += [dict(f['slices'][0],id=tid,thread_id=tid,thread_name=f['thread_names'][tid]) for tid in (20,30)]
    def wake(tid,lo,hi):
        return dict(wait_start_ns=lo*1000,timestamp_ns=hi*1000,waker_tid=tid,
                    exited_state='sleep',source_line=tid,wait_start_line=1)
    f['wakeup_source']=dict(thread_names={str(k):v for k,v in f['thread_names'].items()},
        states={str(tid):[[2000000,22000000,'sleep' if tid!=30 else 'running']] for tid in (10,20,30)},
        wakes={'10':[wake(20,2000,22000)],'20':[wake(30,3000,18000)]})
    r=describe_startup(row(complete_us=None),f)
    chart=r['trace_view']
    assert {(edge['source_thread'],edge['target_thread']) for edge in chart['relations']}=={('20','10'),('30','20')}
    assert any(t['thread_key']=='20' and t['kind']=='state' for t in chart['tracks'])
    assert chart['thread_order'][0]=='10'


def test_startup_chart_recovers_sched_names_without_ellipsis(tmp_path):
    from perfsage.startup_trace_view import _thread_names
    trace=tmp_path/'names.ftrace'
    trace.write_text('<...>-20 [000] .... 1.0: sched_switch: prev_comm=queued-work-loop prev_pid=20 prev_prio=120 prev_state=S ==> next_comm=RenderThread next_pid=30 next_prio=120\n')
    names=_thread_names(trace,{20,30},{20:'<...>',30:'<...>'})
    assert names=={20:'queued-work-loop',30:'RenderThread'}


def test_main_budget_is_disjoint_and_excludes_parallel_render_work():
    f=facts(40000)
    f['states']=[dict(thread_id=10,start_us=0,end_us=150000,state='Running')]
    f['slices'].extend([
        dict(f['slices'][0],id=2,name='child',path=['work','child'],depth=1,start_us=10000,end_us=20000),
        dict(f['slices'][0],id=3,thread_id=11,thread_role='render',name='parallel',path=['parallel'])])
    r=describe_startup(row(),f)
    assert sum(s['duration_ms'] for s in r['time_budget'])==pytest.approx(150)
    assert sum(s['duration_ms'] for s in r['time_budget'] if s['located'])==pytest.approx(40)
    assert not any(s['function_name']=='parallel' for s in r['time_budget'])


def test_budget_deltas_reconcile_and_do_not_claim_speedup():
    t=describe_startup(row(first_frame_us=80000),facts(40000))
    b=describe_startup(row('baseline'),facts())
    analyze_startups([t,b])
    c=t['latency_comparisons'][0]
    assert c['delta_ms']==-20
    assert sum(e['delta_ms'] for e in c['entries'])==pytest.approx(-20)
    assert c['located_delta_ms']+c['unassigned_delta_ms']==pytest.approx(-20)
    assert c['expected_benefit_ms'] is None
    assert all(not s['located'] for s in t['time_budget']) # absent scheduling is not CPU work


def test_dependency_budget_attributes_functions_only_inside_service(tmp_path):
    record=demo_provider(tmp_path).scan_startups()[0]
    r=describe_startup(record,parse_ftrace(record['trace_path']))
    spans=[s for s in r['time_budget'] if s['dependency']]
    assert sum(s['duration_ms'] for s in spans)==pytest.approx(40)
    assert any(s['function_name']=='readStartupIndex' and s['thread_name']=='StartupWorker' for s in spans)
    assert sum(s['duration_ms'] for s in r['time_budget'])==pytest.approx(r['durations_ms']['complete'])


def test_budget_without_baseline_has_no_comparison():
    t=describe_startup(row(),facts())
    analyze_startups([t])
    assert t['latency_comparisons']==[]


def test_missing_facts_are_not_zero_baseline():
    f=facts();f['slices']=[]
    result=analyze_startups([describe_startup(row(),facts()),describe_startup(row('baseline'),f)])
    assert result['findings'][0]['baseline'] is None
    assert result['findings'][0]['baseline_samples']==0
    assert result['startups'][0]['latency_comparisons']==[]


def test_missing_corresponding_work_is_zero_and_target_new():
    t=describe_startup(row(),facts(40000,name='newWork'))
    b=describe_startup(row('baseline'),facts(name='existingWork'))
    result=analyze_startups([t,b])
    finding=next(f for f in result['findings'] if f['name']=='newWork')
    assert finding['baseline']['median']==0
    assert finding['delta_ms']==40
    assert finding['reason']=='目标新增'
    assert finding['affected'][0]['change_kind']=='target_only'
    entry=next(e for e in t['latency_comparisons'][0]['entries'] if 'newWork' in e['label'])
    assert entry['baseline_ms']==0 and entry['delta_ms']==40
    assert entry['change_kind']=='target_only'
    assert '目标新增' in render_startup_report(result)


def test_absence_in_one_baseline_still_counts_as_zero_sample():
    rows=[describe_startup(row(),facts(40000,name='work')),
          describe_startup(row('baseline','1'),facts(20000,name='work')),
          describe_startup(row('baseline','2'),facts(20000,name='other'))]
    result=analyze_startups(rows)
    finding=next(f for f in result['findings'] if f['name']=='work')
    assert finding['baseline']['median']==10
    assert finding['baseline_samples']==2
    assert finding['reason']!='目标新增'


def test_counts_normalized_per_startup_not_population_size():
    rows=[describe_startup(row('target',str(i)),facts()) for i in range(7)]
    rows += [describe_startup(row('baseline',str(i)),facts()) for i in range(2)]
    assert analyze_startups(rows)['findings']==[]


def test_minority_regression_not_lost_to_median():
    rows=[describe_startup(row('target',str(i)),facts(60000 if i==4 else 20000)) for i in range(5)]
    rows += [describe_startup(row('baseline',str(i)),facts()) for i in range(4)]
    findings=analyze_startups(rows)['findings']
    assert len(findings)==1
    assert findings[0]['affected_count']==1
    assert findings[0]['delta_ms']==0
    assert findings[0]['affected'][0]['delta_ms']==40


def test_missing_completion_only_common_first_frame_comparison():
    t=describe_startup(row(complete_us=None),facts())
    b=describe_startup(row('baseline'),facts())
    r=analyze_startups([t,b])
    assert 'complete' not in r['applications'][0]['metrics']
    assert 'content' not in r['applications'][0]['metrics']
    assert t['evidence_end_us']==2100000


def test_bad_required_milestones_error():
    with pytest.raises(ValueError,match='response_us'):
        validate_startup(row(response_us=None))
    with pytest.raises(ValueError,match='precedes'):
        validate_startup(row(first_frame_us=500))


def test_provider_kind_not_used_as_gate():
    t=describe_startup(row(startup_type='cold'),facts())
    assert t['startup_type']=='unknown'


def test_union_avoids_recursive_double_counting():
    assert union_duration([(0,10),(2,8),(9,12)])==12


def test_report_has_every_target_and_no_synthetic_baseline_timeline():
    rows=[describe_startup(row('target',str(i)),facts(40000)) for i in range(3)]
    rows.append(describe_startup(row('baseline'),facts()))
    result=analyze_startups(rows)
    html=render_startup_report(result)
    assert html.count('data-startup-trace=')==6
    assert '统计基线' in html
    for i in range(3):
        assert 'id="startup-%d"' % i in html


def demo_provider(tmp_path):
    spec=importlib.util.spec_from_file_location('startup_demo',Path(__file__).resolve().parents[1]/'scripts/demo_startup_analysis.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.DemoProvider(tmp_path/'inputs')


def test_ftrace_real_parser_and_reuse(tmp_path):
    provider=demo_provider(tmp_path)
    result=run_startup_analysis(provider,tmp_path/'out',workers=1,synthetic=True)
    assert result['status']=='PASS'
    assert result['startup_count']==24
    assert result['finding_count']>0
    assert result['cache_hits']==0
    retry=run_startup_analysis(provider,tmp_path/'out',workers=1,synthetic=True)
    assert retry['cache_hits']==12
    html=Path(result['report_path']).read_text(encoding='utf-8')
    assert len(re.findall(r'id="startup-\d+"',html))==12


def test_ftrace_rejects_unsupported_and_retains_open_slices(tmp_path):
    p=tmp_path/'bad.trace';p.write_text('not ftrace',encoding='utf-8')
    with pytest.raises(ValueError,match='UNSUPPORTED_TRACE'):
        parse_ftrace(p)
    p.write_text('app-10 [000] .... 1.000000: tracing_mark_write: B|10|work\napp-10 [000] .... 1.100000: tracing_mark_write: C|10|x|0\n',encoding='utf-8')
    result=parse_ftrace(p)
    assert result['slices'][0]['incomplete']
    assert result['diagnostics']['open_slices']==1


def test_invalid_record_does_not_drop_valid_siblings(tmp_path):
    records=demo_provider(tmp_path).scan_startups()
    records[0]['response_us']=None
    class Provider:
        def scan_startups(self):return records
    result=run_startup_analysis(Provider(),tmp_path/'out',workers=1)
    assert result['status']=='PARTIAL'
    assert result['startup_count']==23
    assert 'response_us' in result['errors'][0]['error']


def test_startup_ignores_provider_trace_facts_and_parses_trace_itself(tmp_path):
    source=demo_provider(tmp_path).scan_startups()[0]
    source.pop('application_name')
    class Provider:
        calls=0
        def scan_startups(self):return [source]
        def extract_thread_interval_facts_batch(self,**request):
            self.calls+=1
            raise AssertionError('startup analysis must extract Trace facts itself')
    provider=Provider()
    result=run_startup_analysis(provider,tmp_path/'out',workers=1)
    assert result['status']=='PASS' and result['startup_count']==1
    assert provider.calls==0
    data=json.loads(Path(result['result_path']).read_text(encoding='utf-8'))
    assert data['startups'][0]['application_name']=='阅读器'
    assert data['startups'][0]['has_function_evidence']


def test_missing_trace_fails_without_using_provider_facts(tmp_path):
    class Provider:
        def scan_startups(self):return [row(trace_path=str(tmp_path/'missing.ftrace'))]
        def extract_thread_interval_facts_batch(self,**kwargs):
            raise AssertionError('must not be called')
    result=run_startup_analysis(Provider(),tmp_path/'out',workers=1)
    assert result['status']=='FAIL' and result['startup_count']==0
    assert result['finding_count']==0
    assert 'No such file' in result['errors'][0]['error']


@pytest.mark.parametrize('workers',[1,2])
def test_invalid_startup_inputs_are_successfully_skipped(tmp_path,monkeypatch,workers):
    from perfsage import startup_pipeline
    from perfsage.trace_validity import InvalidTraceError
    class Provider:
        def scan_startups(self):return [row(trace_path=str(tmp_path/'a.sys')),
                                       row(sid='2',trace_path=str(tmp_path/'b.sys'))]
    def empty(*a,**kw):raise InvalidTraceError('empty input')
    monkeypatch.setattr(startup_pipeline,'_parse_cached',empty)
    result=run_startup_analysis(Provider(),tmp_path/'out',workers=workers)
    assert result['status']=='PASS' and result['errors']==[] and result['startup_count']==0
    data=json.loads(Path(result['result_path']).read_text(encoding='utf-8'))
    assert data['invalid_traces']==2
    assert '存在 2 份无效 Trace' in Path(result['report_path']).read_text(encoding='utf-8')


def test_trace_is_parsed_once_for_multiple_startups_and_cache_is_reused(tmp_path):
    records=demo_provider(tmp_path).scan_startups()
    selected=records[:2]
    assert selected[0]['trace_path']==selected[1]['trace_path']
    class Provider:
        def scan_startups(self):return selected
    p=Provider()
    first=run_startup_analysis(p,tmp_path/'out',workers=2)
    assert first['status']=='PASS' and first['startup_count']==2 and first['cache_hits']==0
    second=run_startup_analysis(p,tmp_path/'out',workers=2)
    assert second['status']=='PASS' and second['startup_count']==2 and second['cache_hits']==1


def test_provider_cumulative_states_are_not_prorated_across_milestones():
    from perfsage.startup_provider import convert
    r=row()
    f=convert(dict(function_trees=[dict(function_name='cross',start_time_us=0,duration_us=20000,
        running_time_ms=15,children=[])]),r)
    described=describe_startup(r,f)
    assert all(v['states_ms'] is None for v in described['features'].values())


def test_cold_warm_hot_identification_uses_combinations():
    for names,kind in [(['bindApplication','activityStart','activityResume'],'cold'),
                       (['activityStart','activityResume'],'warm'),(['activityResume'],'hot'),
                       (['bindApplication'],'unknown')]:
        f=facts()
        proto=f['slices'][0]
        f['slices']=[dict(proto,id=i,name=name,path=[name],start_us=2000+i*5000,end_us=4000+i*5000)
                     for i,name in enumerate(names)]
        assert describe_startup(row(),f)['startup_type']==kind


def test_partial_after_first_frame_does_not_become_false_added_work():
    f=facts(20000);f['slices'][0].update(start_us=110000,end_us=140000)
    t=describe_startup(row(complete_us=None),f)
    b=describe_startup(row('baseline'),f)
    assert analyze_startups([t,b])['findings']==[]


def test_sched_wakeup_splits_sleep_and_runnable(tmp_path):
    p=tmp_path/'state.trace'
    p.write_text('app-10 [000] .... 1.000000: sched_switch: prev_comm=app prev_pid=10 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n'
                 'worker-20 [001] .... 1.020000: sched_wakeup: comm=app pid=10 prio=120 target_cpu=000\n'
                 'idle-0 [000] .... 1.030000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=10 next_prio=120\n',encoding='utf-8')
    states=parse_ftrace(p)['states']
    assert [(s['state'],s['end_us']-s['start_us']) for s in states]==[('Sleep',20000),('Runnable',10000)]


def test_report_escapes_trace_names():
    r=analyze_startups([describe_startup(row(),facts(name='<script>alert(1)</script>'))])
    html=render_startup_report(r)
    assert '<script>alert' not in html
    assert '\\u003cscript>' in html or '&lt;script&gt;' in html


def test_execution_segments_are_disjoint_and_not_milestone_divisions():
    r=row();r.update(evidence_end_us=150000,slices=[
        dict(id=1,name='parent',path=['parent'],thread_role='main',thread_id=10,thread_name='app',depth=0,start_us=10000,end_us=120000),
        dict(id=2,name='child',path=['parent','child'],thread_role='main',thread_id=10,thread_name='app',depth=1,start_us=20000,end_us=40000)])
    segments=execution_segments(r)[0]['segments']
    assert [s['name'] for s in segments]==['未定位片段','parent','child','parent','未定位片段']
    assert sum(s['end_us']-s['start_us'] for s in segments)==150000
    assert all(a['end_us']==b['start_us'] for a,b in zip(segments,segments[1:]))
    assert 100000 not in [s['start_us'] for s in segments] # first-frame milestone is not a work boundary


def test_incomplete_calls_do_not_become_confirmed_execution_stages():
    f=facts();f['slices'][0]['incomplete']=True
    r=describe_startup(row(),f)
    assert not any(s['observed'] for t in r['execution_tracks'] for s in t['segments'])


def test_startup_report_reuses_frame_style_and_milestones_are_lines():
    r=analyze_startups([describe_startup(row(),facts(40000)),describe_startup(row('baseline'),facts())])
    html=render_startup_report(r)
    shared=(Path(__file__).resolve().parents[1]/'static/report.css').read_text(encoding='utf-8')
    assert shared in html
    assert 'class="top-nav"' in html
    assert 'PerfSageFrameTraceEvidence.render(startupViews' in html
    assert r['startups'][0]['trace_view']['milestones'][0]['label']=='响应'
    assert 'fill="#8596b7"' not in html


def test_startup_page_selection_uses_frame_tab_buttons_and_deep_links():
    html=render_startup_report(analyze_startups([describe_startup(row(),facts(40000))]))
    assert 'class="tab active" data-page-target="overview"' in html
    assert 'class="tab" data-page-target="details"' in html
    assert 'id="overview" class="report-page active"' in html
    assert 'id="details" class="report-page"' in html
    assert '<a class="tab"' not in html
    assert "destination?.closest('.report-page')" in html
    assert "window.addEventListener('hashchange', navigate)" in html


def test_startup_legend_does_not_inherit_shared_swatch_dimensions():
    result=analyze_startups([describe_startup(row(),facts(40000)),describe_startup(row('baseline'),facts())])
    html=render_startup_report(result)
    assert '<div class="startup-timeline-legend">' in html
    assert '<div class="legend">' not in html
    rule=html.split('.startup-report .startup-timeline-legend{',1)[1].split('}',1)[0]
    assert 'flex-wrap:wrap' in rule
    assert 'width:100%' in rule and 'height:auto' in rule
    assert '.startup-report .startup-timeline-legend>span:before' in html


def test_dependency_tracks_come_from_real_binder_links(tmp_path):
    record=demo_provider(tmp_path).scan_startups()[0]
    raw=parse_ftrace(record['trace_path'])
    r=describe_startup(record,raw)
    assert [d['thread_name'] for d in r['critical_dependencies']]==['StartupWorker','ConfigService']
    assert [d['blocking_ms'] for d in r['critical_dependencies']]==[29,11]
    assert [t['thread_role'] for t in r['execution_tracks']]==['main','render','dependency','dependency']
    assert any(s['name']=='readStartupIndex' for s in r['execution_tracks'][2]['segments'])
    html=render_startup_report(analyze_startups([r]))
    chart=r['trace_view']
    assert {rel['source_thread'] for rel in chart['relations']}=={str(dep['thread_id']) for dep in r['critical_dependencies']}
    assert chart['main_thread_key']==str(r['thread_id'])
    assert any(t['thread_name'].startswith('StartupWorker · TID ') for t in chart['tracks'])
    assert 'PerfSageFrameTraceEvidence.render(startupViews' in html


@pytest.mark.parametrize('mutation',['missing_reply','async','wake_only','wrong_receiver'])
def test_unverified_dependencies_are_not_claimed(tmp_path,mutation):
    record=demo_provider(tmp_path).scan_startups()[0]
    raw=parse_ftrace(record['trace_path'])
    if mutation=='wake_only':raw['binder_events']=[]
    elif mutation=='missing_reply':
        raw['binder_events']=[e for e in raw['binder_events'] if e.get('reply')!=1]
    else:
        for event in raw['binder_events']:
            if event.get('reply')==0:
                if mutation=='async':event['flags']=1
                else:event['dest_thread']=999999
    assert not critical_dependencies(record,raw)[0]


def test_dependency_display_budget_and_empty_call_tree(tmp_path):
    record=demo_provider(tmp_path).scan_startups()[0]
    raw=parse_ftrace(record['trace_path'])
    deps,audit=critical_dependencies(record,raw,max_threads=1)
    assert len(deps)==1 and deps[0]['thread_name']=='StartupWorker'
    assert audit['identified_threads']==2
    raw['slices']=[s for s in raw['slices'] if s['process_id']==record['thread_id'] and s['thread_id']==record['thread_id']]
    r=describe_startup(record,raw)
    assert len(r['critical_dependencies'])==2
    tracks=[t for t in r['execution_tracks'] if t['thread_role']=='dependency']
    assert len(tracks)==2 and all(not s['observed'] for t in tracks for s in t['segments'])
