"""Synthetic ftrace -> production C++ -> receipt/reduce/report, without fallback."""
from contextlib import nullcontext
import pytest
from perfsage import native_unit
from perfsage.startup_native_report import render
from perfsage.vnext.native_checkpoints import _save_outcome
from perfsage.vnext.native_execution import _reduce
from test_native_parallel_1_sources_scopes import _execute, _source, _config
from perfsage.vnext.native_execution import _request


def trace(path, *, birth=True, click=True, report=True, conflict=False, missing=False,
          wrong_wm=False, second=False):
    lines=[]
    def span(start,end,name,tid=200,pid=200,comm='com.example.harmony'):
        lines.extend([f'{comm}-{tid} ({pid}) [000] .... {start:.9f}: tracing_mark_write: B|{pid}|{name}',
                      f'{comm}-{tid} ({pid}) [000] .... {end:.9f}: tracing_mark_write: E'])
    if birth:lines.append('init-9 (9) [000] .... 2.800000000: sched_process_fork: comm=init pid=9 child_comm=com.example.harmony child_pid=200')
    if click:
        span(2.85,2.854,'H:DispatchTouchEvent type=1',1,1,'com.ohos.sceneboard')
        span(2.851,2.852,'H:startSceneFromIcon bundleName:com.example.harmony',1,1,'com.ohos.sceneboard')
    span(2.90,2.91,'H:AppSpawnExecuteClearEnvHook')
    span(2.91,2.94,'H:AppSpawnExecuteSpawningHook')
    span(2.94,2.95,'H:MainThread::Attach()')
    span(2.95,3.00,'H:MainThread::HandleLaunchApplication')
    span(2.96,2.98,'H:JSPandaFileManager::LoadJSPandaFileSecure')
    span(3.02,3.08,'H:HandleLaunchAbility##com.example.harmony')
    span(3.04,3.05,'H:JsUIAbility::OnStart')
    if not missing:span(3.10,3.12,'H:UIAbilityThread::HandleAbilityTransaction')
    span(3.13,3.15,'H:ReceiveVsync name:WM_'+('2009' if wrong_wm else '200')+' dataCount:24bytes')
    span(3.14,3.145,'H:MarshRSTransactionData cmdCount:1 transactionFlag:[200,1]')
    if report:span(3.18,3.181,'H:RSJankStats::ReportEventFirstFrame app pid 200',300,300,'render_service')
    if conflict:span(3.19,3.191,'H:RSJankStats::ReportEventFirstFrame app pid 200',300,300,'render_service')
    span(3.17,3.171,'H:RSJankStats::ReportEventFirstFrame app pid 2009',300,300,'render_service')
    if second:
        span(4.02,4.08,'H:HandleLaunchAbility##com.example.harmony')
        span(4.04,4.05,'H:JsUIAbility::OnStart')
        span(4.10,4.12,'H:UIAbilityThread::HandleAbilityTransaction')
        span(4.13,4.15,'H:ReceiveVsync name:WM_200 dataCount:24bytes')
        span(4.14,4.145,'H:MarshRSTransactionData cmdCount:1 transactionFlag:[200,2]')
        span(4.18,4.181,'H:RSJankStats::ReportEventFirstFrame app pid 200',300,300,'render_service')
    span(4.3 if second else 3.3,4.31 if second else 3.31,'tail')
    lines.sort(key=lambda line:float(line.split(' .... ')[1].split(':')[0]))
    path.write_text('\n'.join(lines)+'\n',encoding='utf8')
    return path


def run(tmp_path, **options):
    path=trace(tmp_path/'harmony.ftrace',**options)
    result=_execute(tmp_path,[_source('harmony-process',path,platform='harmony')],kind='startup')
    calculation=result['analysis']['startup_calculations']
    assert calculation==result['receipt']['payload']['startup_calculations']
    return result,calculation


def process(row):return row['startup_evidence']['harmony_process']


def test_observed_phases_early_initialization_and_exact_report_pid(tmp_path):
    result,calculation=run(tmp_path)
    row=calculation['startups'][0];value=process(row)
    assert value['schema']=='harmony-startup-process/1'
    assert value['time_origin']=='matched_click'
    assert value['application_start_ns']==2_900_000_000
    assert value['first_frame_report']['timestamp_ns']==3_180_000_000
    assert value['first_frame_report']['presentation_claim'] is False
    assert value['first_frame_report']['scope_relation']=='outside_original_scope'
    assert row['end_ns']<value['end_ns']
    assert row['first_frame_endpoint']['kind']=='application_RS_transaction_not_present_fence'
    assert row['report_measurements']['first_frame']==row['end_ns']-row['start_ns']
    assert [p['id'] for p in value['phases']]==['launch_dispatch','process_initialization',
        'application_ability_load','business_initialization','page_load_first_draw','before_first_frame_report']
    assert sum(p['duration_ns'] for p in value['phases'])==value['duration_ns']
    assert all(a['end_ns']==b['start_ns'] for a,b in zip(value['phases'],value['phases'][1:]))
    assert value['work_events'][0]['id']=='abc_load'
    assert all(e['additive_to_total'] is False for e in value['work_events'])
    flow=value['execution_flow']
    assert flow['schema']=='startup-execution-flow/1' and flow['complete']
    assert len(flow['segments'])>3
    assert sum(s[1]-s[0] for s in flow['segments'])==value['duration_ns']
    assert any('JsUIAbility::OnStart' in s[2] for s in flow['segments'])
    assert all(p['scheduler']['measurement']=='scheduler_overlap/1' for p in value['phases'])
    html=render(calculation)
    assert '鸿蒙启动过程' in html and '首帧上报' in html and 'Application／Ability 加载' in html
    assert 'startup-execution-flow/1' in html and 'JsUIAbility::OnStart' in html


@pytest.mark.parametrize('options,status',[
    ({'report':False},'not_observed'),({'conflict':True},'ambiguous')])
def test_missing_or_conflicting_report_preserves_existing_endpoint(tmp_path,options,status):
    _,calculation=run(tmp_path,**options)
    row=calculation['startups'][0];value=process(row)
    assert value['first_frame_report']['status']==status
    assert value['first_frame_report']['timestamp_ns'] is None
    assert value['end_ns']==row['end_ns']
    assert sum(p['duration_ns'] for p in value['phases'])==value['duration_ns']


def test_missing_boundary_and_other_wm_preserve_unassigned_time(tmp_path):
    _,calculation=run(tmp_path,missing=True,wrong_wm=True)
    value=process(calculation['startups'][0])
    assert any(p['id']=='unassigned' for p in value['phases'])
    assert next(s for s in value['phase_status'] if s['id']=='page_load_first_draw')['status']=='not_observed'
    assert sum(p['duration_ns'] for p in value['phases'])==value['duration_ns']


@pytest.mark.parametrize('birth',[True,False])
def test_no_click_only_extends_start_with_process_birth_proof(tmp_path,birth):
    _,calculation=run(tmp_path,click=False,birth=birth)
    row=calculation['startups'][0];value=process(row)
    assert value['time_origin']=='application_work'
    assert value['start_ns']==(2_900_000_000 if birth else row['start_ns'])
    if not birth:
        assert value['early_initialization']['reason']=='process_incarnation_not_proven'
        assert value['first_frame_report']['status']=='not_observed'


def test_multiple_startups_do_not_reuse_previous_initialization_or_report(tmp_path):
    _,calculation=run(tmp_path,second=True)
    rows=calculation['startups'];assert len(rows)==2
    first,second=map(process,rows)
    assert first['first_frame_report']['timestamp_ns']==3_180_000_000
    assert second['first_frame_report']['timestamp_ns']==4_180_000_000
    assert second['early_initialization']['status']=='not_observed'
    assert second['application_start_ns']>=4_000_000_000


def test_checkpoint_reduce_keeps_process_after_source_removed(tmp_path):
    path=trace(tmp_path/'harmony.ftrace')
    source=_source('harmony-process',path,platform='harmony')
    manifest=dict(run_id='startup-process',config=_config(),sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'harmony-process-unit','harmony-process-fingerprint',native_unit.implementation_identity(),kind='startup')
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    result=native_unit.execute(request)
    expected=process(result['analysis']['startup_calculations']['startups'][0])
    reference=_save_outcome(tmp_path/'checkpoints',request,result,nullcontext,lambda:False)
    path.unlink()
    reduced=_reduce(manifest,[reference,reference],request['analysis_fingerprint'],request['implementation'],kind='startup',cancelled=lambda:False)
    assert len(reduced['startups'])==1
    assert process(reduced['startups'][0])==expected


def rewrite(path, transform):
    lines=transform(path.read_text('utf8').splitlines())
    lines.sort(key=lambda line:float(line.split(' .... ')[1].split(':')[0]))
    path.write_text('\n'.join(lines)+'\n',encoding='utf8')
    return path


def execute_path(tmp_path,path,**kwargs):
    return _execute(tmp_path,[_source('harmony-process',path,platform='harmony')],kind='startup',**kwargs)['analysis']['startup_calculations']


def test_instant_report_preserves_emitter_and_target_identity(tmp_path):
    path=trace(tmp_path/'instant.ftrace')
    def change(lines):
        lines=[line for line in lines if not any(stamp in line for stamp in ('3.180000000:','3.181000000:'))]
        return lines+['render_service-301 (300) [000] .... 3.180000000: tracing_mark_write: C|300|H:RSJankStats::ReportEventFirstFrame app pid 200']
    value=process(execute_path(tmp_path,rewrite(path,change))['startups'][0])
    report=value['first_frame_report']
    assert report['timestamp_ns']==3_180_000_000
    assert report['evidence'][0]==301


def test_unrelated_instant_markers_do_not_hide_startup_boundaries(tmp_path):
    path=trace(tmp_path/'many-instant.ftrace')
    rewrite(path,lambda lines:lines+[
        f'worker-400 (400) [000] .... 2.800000000: tracing_mark_write: C|400|unrelated-{i}'
        for i in range(5000)])
    value=process(execute_path(tmp_path,path)['startups'][0])
    assert value['first_frame_report']['status']=='observed'
    assert len(value['boundary_refs'])==5
    assert any(p['id']=='application_ability_load' for p in value['phases'])


def test_last_trace_instant_can_be_first_frame_report(tmp_path):
    path=trace(tmp_path/'last-instant.ftrace')
    def change(lines):
        lines=[line for line in lines if float(line.split(' .... ')[1].split(':')[0])<3.18]
        return lines+['render_service-301 (300) [000] .... 3.180000000: tracing_mark_write: C|300|H:RSJankStats::ReportEventFirstFrame app pid 200']
    value=process(execute_path(tmp_path,rewrite(path,change))['startups'][0])
    assert value['first_frame_report']['timestamp_ns']==3_180_000_000


def test_pid_reuse_does_not_attach_new_process_report(tmp_path):
    path=trace(tmp_path/'reused.ftrace')
    def change(lines):
        return lines+[
            'com.example.harmony-200 (200) [000] .... 3.160000000: sched_process_exit: comm=com.example.harmony pid=200 prio=120',
            'init-9 (9) [000] .... 3.175000000: sched_process_fork: comm=init pid=9 child_comm=com.example.harmony child_pid=200']
    value=process(execute_path(tmp_path,rewrite(path,change))['startups'][0])
    assert value['first_frame_report']['status']=='not_observed'


def test_explicit_window_is_clipped_without_changing_original_scope(tmp_path):
    path=trace(tmp_path/'window.ftrace')
    window=dict(source_id='harmony-process',row=1,kind='startup',application_name='com.example.harmony',
                start_ms=2955,end_ms=3150)
    calculation=execute_path(tmp_path,path,rows=[window])
    row=calculation['startups'][0];value=process(row)
    assert value['time_origin']=='explicit_window'
    assert value['start_ns']==row['start_ns']==2_955_000_000
    assert value['end_ns']==row['end_ns']==3_150_000_000
    assert value['first_frame_report']['timestamp_ns']==3_180_000_000
    assert value['first_frame_report']['inside_selected_window'] is False
    assert all(value['start_ns']<=p['start_ns']<=p['end_ns']<=value['end_ns'] for p in value['phases'])
    assert sum(p['duration_ns'] for p in value['phases'])==value['duration_ns']


def test_explicit_tail_after_report_stays_in_selected_window(tmp_path):
    path=trace(tmp_path/'window-tail.ftrace')
    window=dict(source_id='harmony-process',row=1,kind='startup',application_name='com.example.harmony',
                start_ms=2955,end_ms=3250)
    value=process(execute_path(tmp_path,path,rows=[window])['startups'][0])
    assert value['end_ns']==3_250_000_000
    assert value['first_frame_report']['timestamp_ns']==3_180_000_000
    assert value['phases'][-1]['id']=='unassigned'
    assert value['phases'][-1]['duration_ns']==70_000_000


def test_preclick_preparation_is_context_not_click_latency(tmp_path):
    path=trace(tmp_path/'preclick.ftrace')
    def change(lines):
        replacements={'2.850000000:':'3.005000000:','2.851000000:':'3.006000000:',
                      '2.852000000:':'3.007000000:','2.854000000:':'3.008000000:'}
        for a,b in replacements.items():lines=[line.replace(a,b) for line in lines]
        return lines
    value=process(execute_path(tmp_path,rewrite(path,change))['startups'][0])
    assert value['time_origin']=='matched_click'
    assert value['start_ns']==3_005_000_000
    assert value['application_start_ns']==2_900_000_000
    assert value['early_initialization']['before_selected_start'] is True
    assert sum(p['duration_ns'] for p in value['phases'])==175_000_000


def test_multiple_source_process_evidence_survives_eviction_and_recovery(tmp_path):
    sources=[_source('harmony-'+str(i),trace(tmp_path/('source-'+str(i)+'.ftrace')),platform='harmony') for i in range(6)]
    first=_execute(tmp_path,sources,kind='startup')
    calculation=first['analysis']['startup_calculations']
    rows=calculation['startups'];assert len(rows)==6
    assert all(process(row)['first_frame_report']['timestamp_ns']==3_180_000_000 for row in rows)
    replay=_execute(tmp_path,sources,kind='startup',input_assets=first['continuation']['assets'])
    assert [process(row) for row in replay['analysis']['startup_calculations']['startups']]==[process(row) for row in rows]


def test_stage_boundaries_do_not_change_original_startup_window_or_measurements(tmp_path):
    path=trace(tmp_path/'control.ftrace',report=False)
    control=execute_path(tmp_path,path)
    path=trace(tmp_path/'with-report.ftrace',report=True)
    changed=execute_path(tmp_path,path)
    # Neither report admission nor the extended evidence window may change the
    # actual investigation window or legacy measurements.
    for field in ('start_ns','end_ns','first_frame_endpoint','report_measurements'):
        assert changed['startups'][0][field]==control['startups'][0][field]
    assert {k:v for k,v in changed['startups'][0]['observation'].items() if k!='trace_id'}=={
        k:v for k,v in control['startups'][0]['observation'].items() if k!='trace_id'}


def test_nested_event_limit_is_explicit_and_does_not_drop_phase_time(tmp_path):
    path=trace(tmp_path/'many-events.ftrace')
    def change(lines):
        for i in range(20):
            start=2.981+i*0.0005
            lines.extend([f'com.example.harmony-200 (200) [000] .... {start:.9f}: tracing_mark_write: B|200|H:SourceTextModule::Evaluate',
                          f'com.example.harmony-200 (200) [000] .... {start+0.0002:.9f}: tracing_mark_write: E'])
        return lines
    value=process(execute_path(tmp_path,rewrite(path,change))['startups'][0])
    assert len(value['work_events'])==16
    assert value['work_events_complete'] is False and value['complete'] is False
    assert value['first_frame_report']['status']=='observed'
    assert sum(p['duration_ns'] for p in value['phases'])==value['duration_ns']


def test_official_sqlite_facts_use_the_same_cpp_phase_rules(tmp_path):
    import sqlite3
    from test_native_parallel_1_sources_scopes import _make_official_export
    path=tmp_path/'startup.db';_make_official_export(path)
    with sqlite3.connect(path) as db:
        db.execute('UPDATE process SET pid=200,name=?',('com.example.harmony',))
        db.execute('UPDATE thread SET tid=200,name=?',('com.example.harmony',))
        db.execute('DELETE FROM callstack')
        calls=[(1,4294967295,'H:AppSpawnExecuteSpawningHook',2_900_000_000,40_000_000,0),
               (2,4294967295,'H:MainThread::HandleLaunchApplication',2_950_000_000,50_000_000,0),
               (3,4294967295,'H:HandleLaunchAbility##com.example.harmony',3_020_000_000,60_000_000,0),
               (4,3,'H:JsUIAbility::OnStart',3_040_000_000,10_000_000,1),
               (5,4294967295,'H:UIAbilityThread::HandleAbilityTransaction',3_100_000_000,20_000_000,0),
               (6,4294967295,'H:ReceiveVsync name:WM_200 dataCount:24bytes',3_130_000_000,20_000_000,0),
               (7,6,'H:MarshRSTransactionData transactionFlag:[200,1]',3_140_000_000,5_000_000,1),
               (8,4294967295,'H:RSJankStats::ReportEventFirstFrame app pid 200',3_180_000_000,1,0)]
        # Depth is derived from the existing parent links by the native adapter.
        db.executemany('INSERT INTO callstack VALUES(?,?,?,?,?,?,NULL,NULL,NULL)',[r[:5]+(1,) for r in calls])
        db.execute('UPDATE trace_range SET start_ts=2800000000,end_ts=3310000000')
    window=dict(source_id='official-harmony',row=1,kind='startup',application_name='com.example.harmony',
                start_ms=2850,end_ms=3250)
    calculation=_execute(tmp_path,[_source('official-harmony',path,platform='harmony',format='trace_streamer_db')],
                         kind='startup',rows=[window])['analysis']['startup_calculations']
    value=process(calculation['startups'][0])
    assert value['first_frame_report']['timestamp_ns']==3_180_000_000
    assert any(p['id']=='application_ability_load' for p in value['phases'])
    assert sum(p['duration_ns'] for p in value['phases'])==400_000_000
