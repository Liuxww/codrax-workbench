"""Startup production handoff: native boundaries, bounded text, real CLI protocol."""
import json
from pathlib import Path
import sys
import time

import pytest

from perfsage import native_unit
from perfsage.native_trace_text import export_window
from perfsage.vnext.startup_agent import _invoke,analyze,prompt,render
from perfsage.vnext.mode_execution import run_startup_inputs
from test_native_parallel_1_sources_scopes import _config,_source
from perfsage.vnext.native_execution import _request

FIXTURES=Path(__file__).parent/'fixtures/native_parallel/1'


@pytest.fixture
def agent_config(tmp_path,monkeypatch):
    from perfsage.vnext import startup_agent
    def startup_export(*args,**kwargs):
        assert 'max_output_bytes' in kwargs and kwargs['max_output_bytes'] is None
        return export_window(*args,**kwargs)
    monkeypatch.setattr(startup_agent,'export_window',startup_export)
    script=tmp_path/'agent.py';counter=tmp_path/'calls'
    script.write_text('''import argparse,json,html,time,subprocess,sys,os
from pathlib import Path
p=argparse.ArgumentParser()
p.add_argument('--request');p.add_argument('--htrace',action='append');p.add_argument('--report-html');p.add_argument('--report-md');p.add_argument('--counter');p.add_argument('--sleep',type=float,default=0);p.add_argument('--child')
a=p.parse_args()
if a.child:
 c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)'])
 Path(a.child).write_text(str(c.pid))
time.sleep(a.sleep)
packet=json.loads(a.request.rsplit('\\n',1)[1])
medium=packet.get('analysis_intensity')=='medium'
assert packet['analysis_task']==('application_startup_followup' if medium else 'application_startup')
assert len(a.htrace or [])==(1 if len(packet['startups'])==1 else 0)
for row in packet['startups']:
 path=row['trace_text_path']
 assert path in a.request
 assert Path(path).is_file() and row['thread_id']>0
 assert row['context']['start_ns']==max(0,row['start_ns']-(0 if medium else 500000000))
 assert row['context']['end_ns']==row['end_ns']+(0 if medium else 500000000)
 if medium:
  assert row['unresolved_questions']
if a.counter:
 c=Path(a.counter);c.write_text(str(int(c.read_text())+1) if c.exists() else '1')
Path(a.report_html).write_text('<!doctype html><h1>问题</h1><pre>'+html.escape(a.request)+'</pre><h1>回答</h1><h2>AGENT_REPORT_ONLY</h2>',encoding='utf-8')
Path(a.report_md).write_text('# 问题\\n'+a.request+'\\n# 回答\\nAGENT_REPORT_ONLY',encoding='utf-8')
''',encoding='utf-8')
    config=_config();config['frame_platform']='all';config['analysis_intensity']='high'
    config['codrax']=dict(enabled=True,semantic_version='fixture-startup-agent/1',timeout_seconds=30,
        executables=[dict(id='fixture',path=sys.executable,args=[str(script),'--counter',str(counter),
            '--request','{request_prompt}','--htrace','{trace_path}','--root-causes-out','{output_json}'])])
    return config,counter


@pytest.mark.parametrize('platform',['aosp','harmony'])
def test_native_startup_handoff_never_enters_root_analysis(tmp_path,platform):
    source=_source('s',FIXTURES/('startup-'+platform+'.ftrace'))
    config=_config();config['frame_platform']=platform
    manifest=dict(run_id='ranges',config=config,sources=[source],metrics=[],local_scopes=[])
    request=_request(manifest,'ranges','fp',native_unit.implementation_identity(),kind='startup')
    request.update(planning_mode='startup_ranges',input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    result=native_unit.execute(request)
    assert result['diagnostics']['query_sessions']==0
    analysis=result['analysis']
    assert analysis['schema']=='native-startup-ranges/1' and analysis['root_analysis_executed'] is False
    assert analysis['startup_ranges'] and 'findings' not in analysis and 'startup_calculations' not in analysis
    for row in analysis['startup_ranges']:
        assert row['start_ns']<row['end_ns'] and row['thread_id']>0 and row['thread_name']
        assert row['context_start_ns']==max(0,row['start_ns']-500_000_000)
        assert row['context_end_ns']==row['end_ns']+500_000_000
        assert row['preanalysis']


@pytest.mark.parametrize('android_side',['target','baseline'])
@pytest.mark.parametrize('host_format',['text_ftrace','openharmony_sys'])
def test_guest_choice_uses_native_android_startup_on_detected_side(tmp_path,android_side,host_format):
    android=FIXTURES/'startup-aosp.ftrace'
    if host_format=='openharmony_sys':
        from test_sys_native_facts import capture
        events=[]
        for start,marker in [(10,'bindApplication'),(20,'activityStart'),(30,'activityResume'),(60,'MSG_WINDOW_FOCUS_CHANGED')]:
            events.extend([(start*1000,'print',100,dict(buf='B|100|'+marker)),
                           ((start+1)*1000,'print',100,dict(buf='E|100'))])
        guest=capture(tmp_path/'guest.sys',events,names={100:'com.example.app'},processes={100:100})
    else:
        guest=tmp_path/'guest.ftrace'
        guest.write_text('render_service-900 (900) [000] .... 0.700000000: print: B|900|work\n'
                         'render_service-900 (900) [000] .... 0.800000000: print: E\n'+android.read_text(),encoding='utf8')
    sources=[_source(side,android if side==android_side else guest,platform='all',side=side,
                     format='text_ftrace' if side==android_side else host_format)
             for side in ('target','baseline')]
    manifest=dict(run_id='ranges',config=dict(_config(),frame_platform='guest'),sources=sources,metrics=[],local_scopes=[])
    request=_request(manifest,'ranges','fp',native_unit.implementation_identity(),kind='startup')
    request.update(planning_mode='startup_ranges',input_assets=[
        dict(s,cache_directory=str(tmp_path/'facts'/s['side'])) for s in sources])
    result=native_unit.execute(request)['analysis']
    assert {s['side']:s['analysis_platform'] for s in result['sources']}=={
        side:'aosp' if side==android_side else 'guest' for side in ('target','baseline')}
    assert {r['side']:r['preanalysis']['application_environment'] for r in result['startup_ranges']}=={
        s['side']:s['analysis_platform'] for s in result['sources']}
    if host_format=='openharmony_sys':
        host, = [r for r in result['startup_ranges'] if r['side']!=android_side]
        assert host['preanalysis']['first_frame_endpoint']['kind']=='application_window_focus'
        assert host['end_ns']==1_000_060_000


@pytest.mark.parametrize('focus_mode',['one','two','missing','lost','other_thread'])
def test_native_sys_startup_handoff_uses_selected_guest_platform(tmp_path,focus_mode,agent_config):
    from perfsage.startup_milestones import first_frame_label
    from test_sys_native_facts import capture

    events=[]
    for timestamp,name in enumerate(('bindApplication','activityStart','activityResume',
                                     'activityStart','activityResume'),1):
        events.extend([(timestamp*10,'print',100,dict(buf='B|100|'+name)),
                       (timestamp*10+5,'print',100,dict(buf='E|100'))])
    events.extend([(36,'print',201,dict(buf='C|7|QueuedBuffer - com.other.app')),
                   (37,'print',101,dict(buf='C|8|QueuedBuffer - com.example.app'))])
    focus_times={'one':[60],'two':[38,60],'missing':[],'lost':[60],'other_thread':[60]}[focus_mode]
    focus_tid=101 if focus_mode=='other_thread' else 100
    focus_name='MSG_WINDOW_FOCUS_CHANGED' + (' hasFocus=false' if focus_mode=='lost' else '')
    for timestamp in focus_times:
        events.extend([(timestamp,'print',focus_tid,dict(buf='B|100|'+focus_name)),
                       (timestamp+1,'print',focus_tid,dict(buf='E|100'))])
    events.sort(key=lambda event:event[0])
    path=capture(tmp_path/'guest.sys',events,
        names={100:'com.example.app',101:'RenderThread',201:'RenderThread'},
        processes={100:100,101:100,201:200})
    source=_source('s',path,format='openharmony_sys')
    del source['platform']
    config=_config()
    config['frame_platform']='guest'
    manifest=dict(run_id='ranges',config=config,sources=[source],metrics=[],local_scopes=[])
    request=_request(manifest,'ranges','fp',native_unit.implementation_identity(),kind='startup')
    request.update(planning_mode='startup_ranges',input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])

    ranges=native_unit.execute(request)['analysis']['startup_ranges']

    expected={'one':[(10,60)],'two':[(10,38),(40,60)],'missing':[(10,55)],
              'lost':[(10,61)],'other_thread':[(10,61)]}[focus_mode]
    assert [(row['start_ns']-10**9,row['end_ns']-10**9) for row in ranges]==expected
    assert all(row['preanalysis']['desktop_association']['status']=='unmatched' for row in ranges)
    assert ranges[0]['preanalysis']['first_application_submission_ns']==1_000_000_037
    assert [milestone['timestamp_ns']-10**9 for row in ranges
            for milestone in row['preanalysis']['startup_milestones']
            if milestone['name']=='activityStart']==[20,40]
    for row in ranges:
        preanalysis=row['preanalysis']
        endpoint=preanalysis['first_frame_endpoint']
        if focus_mode in ('one','two'):
            assert endpoint['kind']=='application_window_focus'
            assert endpoint['timestamp_ns']==preanalysis['first_frame_ns']==row['end_ns']
            assert endpoint['thread_id']==100 and endpoint['presentation_claim'] is False
            assert first_frame_label(preanalysis)=='首帧完成（应用获焦）'
        else:
            assert endpoint['status']=='not_observed' and preanalysis['first_frame_ns'] is None
    if focus_mode=='one':
        config,counter=agent_config
        config['frame_platform']='guest'
        result=run_startup_inputs([str(path)],tmp_path/'run',configuration=config,workers=1)
        assert result['status']=='completed'
        assert result['execution_summary']['startup_count']==1
        assert counter.read_text()=='1'


def test_text_export_is_half_open_and_always_scoped_even_for_small_inputs(tmp_path):
    path=tmp_path/'full.ftrace'
    rows=['# tracer: nop\n']+[f'app-10 (10) [000] .... {t}: print: C|10|point|1\n' for t in ('0.499999999','0.500000000','1.000000000','1.200000000','1.699999999','1.700000000','2.000000000')]
    path.write_text(''.join(rows),encoding='utf-8')
    output=tmp_path/'window.ftrace'
    result=export_window(dict(path=str(path),format='text_ftrace'),output,500_000_000,1_700_000_000)
    text=output.read_text()
    assert result['event_count']==4
    for value in ('0.500000000','1.000000000','1.200000000','1.699999999'):assert value in text
    for value in ('0.499999999','1.700000000','2.000000000'):assert value not in text
    assert path.read_text()==''.join(rows)
    with pytest.raises(ValueError,match='overwrite'):export_window(dict(path=str(path),format='text_ftrace'),path,0,1)


def test_headerless_text_export_adds_format_marker_without_changing_events(tmp_path):
    path=tmp_path/'source.ftrace'
    events=b'app-10 (10) [000] .... 1.000000000: print: B|10|Work\napp-10 (10) [000] .... 1.001000000: print: E\n'
    path.write_bytes(events);output=tmp_path/'window.ftrace'
    result=export_window(dict(path=str(path),format='text_ftrace'),output,1_000_000_000,1_002_000_000)
    assert output.read_bytes().startswith(b'# tracer: nop\n')
    assert b''.join(line for line in output.read_bytes().splitlines(keepends=True) if not line.startswith(b'#'))==events
    assert result['event_count']==2 and path.read_bytes()==events


@pytest.mark.parametrize('platform',['aosp','harmony'])
def test_startup_entry_returns_agent_report_and_reuses_completed_report(tmp_path,agent_config,monkeypatch,platform):
    config,counter=agent_config
    config['frame_platform']=platform
    from perfsage.vnext import mode_execution
    def forbidden(*args,**kwargs):raise AssertionError('startup entered native root analysis/reduction')
    monkeypatch.setattr(mode_execution,'_execute_jobs',forbidden)
    monkeypatch.setattr(mode_execution,'_reduce',forbidden)
    target=FIXTURES/('startup-'+platform+'.ftrace')
    baseline=tmp_path/'baseline.ftrace';baseline.write_bytes(target.read_bytes())
    run=tmp_path/'run'
    result=run_startup_inputs([str(target)],run,baselines=[str(baseline)],configuration=config,workers=2)
    assert result['status']=='completed' and result['root_analysis_executed'] is False
    assert {row['side'] for row in result['startups']}=={'target','baseline'}
    assert all(row['preanalysis'] and row['thread_name'] for row in result['startups'])
    from perfsage.output_branding import report_path
    report=report_path(run).read_text(encoding='utf-8')
    assert 'AGENT_REPORT_ONLY' in report and 'sandbox="allow-scripts"' in report
    assert 'application_startup' not in report
    assert '# 问题' not in Path(result['agent_reports'][0]['markdown_path']).read_text(encoding='utf-8')
    assert not any(run.rglob('startup-context-*'))
    calls=counter.read_text()
    restored=run_startup_inputs([str(target)],run,baselines=[str(baseline)],configuration=config,workers=2)
    assert restored==result and counter.read_text()==calls
    Path(result['agent_reports'][0]['html_path']).write_text('changed')
    with pytest.raises(ValueError,match='changed'):
        run_startup_inputs([str(target)],run,baselines=[str(baseline)],configuration=config,workers=2)


def test_prompt_contains_preanalysis_thread_and_exact_range():
    packet=dict(unit_id='startup-1',analysis_task='application_startup',startups=[dict(thread_id=10,
        thread_name='main',process_id=10,start_ns=1_000_000_000,end_ns=1_200_000_000,
        preanalysis=dict(application='example',startup_milestones=[{'name':'first_frame'}]),
        context=dict(start_ns=500_000_000,end_ns=1_700_000_000),trace_text_path='/context.ftrace')])
    text=prompt(packet)
    for value in ('main','thread_id','1000000000','1200000000','first_frame','example','application_startup','500ms'):
        assert value in text


def test_startup_admission_enables_startup_and_medium_frame_agent():
    from perfsage.analysis_execution_policy import deterministic_configuration,execution_policy
    original=dict(codrax=dict(enabled=True),llm=dict(enabled=True),window_llm=dict(enabled=True))
    startup=deterministic_configuration(original,kind='startup')
    trace=deterministic_configuration(original,kind='trace')
    assert not startup['codrax']['enabled'] and not trace['codrax']['enabled']
    for level in ('medium','high'):
        assert deterministic_configuration(original,kind='startup',analysis_intensity=level)['codrax']['enabled']
    assert not startup['llm']['enabled'] and not startup['window_llm']['enabled']
    assert execution_policy('startup')=='deterministic-native/1'
    assert execution_policy('startup','medium')=='unresolved-startup-codrax-agent/1'
    assert execution_policy('startup','high')=='startup-codrax-agent/2'
    assert execution_policy('trace')=='deterministic-native/1'
    assert original['llm']['enabled'] is True


def test_startup_low_and_medium_use_native_report(tmp_path,agent_config):
    from perfsage.output_branding import report_path
    config,counter=agent_config
    trace=FIXTURES/'startup-aosp.ftrace'
    low=run_startup_inputs([str(trace)],tmp_path/'low',configuration=dict(config,analysis_intensity='low'),workers=1)
    assert low['native_startup_schema']=='native-startup-calculations/1'
    assert low['startups'] and not counter.exists()
    medium_config=dict(config,analysis_intensity='medium')
    run=tmp_path/'medium'
    medium=run_startup_inputs([str(trace)],run,configuration=medium_config,workers=1)
    for field in ('primary_conclusion','hypotheses'):
        assert [row.get(field) for row in low['findings']]==[row.get(field) for row in medium['findings']]
    followups=[row['startup_agent_followup'] for row in medium['startups'] if 'startup_agent_followup' in row]
    assert followups and all(row['status']=='completed' for row in followups)
    assert counter.read_text()==str(len(followups))
    assert 'AGENT_REPORT_ONLY' in report_path(run).read_text(encoding='utf-8')
    run_startup_inputs([str(trace)],run,configuration=medium_config,workers=1)
    assert counter.read_text()==str(len(followups))


def test_sys_export_only_publishes_requested_events(tmp_path):
    from test_sys_native_facts import capture
    base=1_000_000_000
    source=capture(tmp_path/'source.sys',[(t,'print',1,dict(buf='B|1|draw-%d'%t)) for t in (1,10,20,30,40)])
    output=tmp_path/'selected.ftrace'
    result=export_window(dict(path=str(source),format='openharmony_sys'),output,base+10,base+30)
    assert result['event_count']==2
    text=output.read_text('utf-8')
    assert 'draw-10' in text and 'draw-20' in text
    assert 'draw-30' not in text and 'draw-40' not in text


def test_failed_export_never_publishes_output(tmp_path):
    path=tmp_path/'source.ftrace';path.write_text('app-10 (10) [000] .... 1.000000000: print: C|10|value|1\n')
    output=tmp_path/'selected.ftrace'
    with pytest.raises(RuntimeError,match='budget'):
        export_window(dict(path=str(path),format='text_ftrace'),output,0,2_000_000_000,max_output_bytes=1)
    assert not output.exists() and not list(tmp_path.glob('*.part'))
    with pytest.raises(native_unit.NativeUnitCancelled):
        export_window(dict(path=str(path),format='text_ftrace'),output,0,2_000_000_000,cancelled=lambda:True)
    assert not output.exists()


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
def test_unlimited_export_preserves_content_and_cleanup(tmp_path,format):
    if format=='openharmony_sys':
        from test_sys_native_facts import capture
        path=capture(tmp_path/'source.sys',[(10,'print',1,dict(buf='B|1|work'))])
    else:
        path=tmp_path/'source.ftrace'
        path.write_text('app-1 (1) [000] .... 1.000000010: print: B|1|work\n')
    source=dict(path=str(path),format=format)
    bounded=tmp_path/'bounded.ftrace';unlimited=tmp_path/'unlimited.ftrace'
    expected=export_window(source,bounded,0,2_000_000_000)
    actual=export_window(source,unlimited,0,2_000_000_000,max_output_bytes=None)
    assert actual==expected and unlimited.read_bytes()==bounded.read_bytes()
    assert actual['bytes']==unlimited.stat().st_size
    with pytest.raises(RuntimeError,match='budget'):
        export_window(source,unlimited,0,2_000_000_000,max_output_bytes=1)
    assert unlimited.read_bytes()==bounded.read_bytes()
    with pytest.raises(native_unit.NativeUnitCancelled):
        export_window(source,unlimited,0,2_000_000_000,max_output_bytes=None,cancelled=lambda:True)
    assert unlimited.read_bytes()==bounded.read_bytes() and not list(tmp_path.glob('*.part'))


def test_missing_agent_report_does_not_reuse_stale_output(tmp_path,agent_config):
    config,_=agent_config;endpoint=dict(config['codrax']['executables'][0])
    silent=tmp_path/'silent.py';silent.write_text('pass\n')
    endpoint['args']=[str(silent),'--request','{request_prompt}','--root-causes-out','{output_json}']
    directory=tmp_path/'invoke';directory.mkdir()
    for name in ('report.html','report.md'):(directory/name).write_text('stale')
    packet=dict(unit_id='missing',analysis_task='application_startup',startups=[dict(thread_id=1,
        start_ns=1_000_000_000,end_ns=1_200_000_000,trace_text_path='unused')])
    with pytest.raises(ValueError,match='missing'):_invoke(endpoint,directory,packet,30,lambda:False)
    assert not (directory/'report.html').exists() and not (directory/'report.md').exists()


def test_startup_requires_agent_and_has_no_native_fallback(tmp_path):
    config=_config();config['codrax']=dict(semantic_version='fixture',executables=[])
    with pytest.raises(ValueError,match='executable'):
        analyze(dict(config=config,sources=[]),tmp_path,workers=1)


@pytest.mark.parametrize('mode',['timeout','cancel'])
def test_agent_timeout_or_cancel_cleans_process_tree(tmp_path,agent_config,mode):
    import psutil
    config,_=agent_config;endpoint=dict(config['codrax']['executables'][0]);child=tmp_path/'child.pid'
    endpoint['args']=endpoint['args']+['--child',str(child),'--sleep','120']
    packet=dict(unit_id='cancel',analysis_task='application_startup',startups=[dict(thread_id=1,
        start_ns=1_000_000_000,end_ns=1_200_000_000,context=dict(start_ns=500_000_000,end_ns=1_700_000_000),trace_text_path='unused')])
    cancelled=(lambda:child.exists()) if mode=='cancel' else (lambda:False)
    error=native_unit.NativeUnitCancelled if mode=='cancel' else TimeoutError
    directory=tmp_path/'invoke';directory.mkdir()
    with pytest.raises(error):_invoke(endpoint,directory,packet,1 if mode=='timeout' else 30,cancelled)
    if child.is_file():
        process=psutil.Process(int(child.read_text())) if psutil.pid_exists(int(child.read_text())) else None
        if process:
            try:assert not process.is_running() or process.status()==psutil.STATUS_ZOMBIE
            except psutil.NoSuchProcess:pass


def test_startup_sys_text_export_uses_actual_native_decoder(tmp_path,capfd):
    from test_sys_native_facts import capture
    source=capture(tmp_path/'source.sys',[(t,'print',1,dict(buf='B|1|draw-%d'%t)) for t in (1,10,20)],
        names={1:'app'},processes={1:1})
    before=source.read_bytes();output=tmp_path/'window.ftrace'
    result=export_window(dict(path=str(source),format='openharmony_sys'),output,1_000_000_001,1_000_000_020)
    assert result['event_count']==2 and result['unknown_events']==0
    text=output.read_text('utf-8')
    assert text.startswith('# tracer: nop\n')
    assert 'B|1|draw-1' in text and 'B|1|draw-10' in text and 'B|1|draw-20' not in text
    assert source.read_bytes()==before
    asset=dict(path=str(source),format='openharmony_sys')
    with native_unit.summary_fact_cache(tmp_path) as query:
        for index,bounds in enumerate(((1_000_000_001,1_000_000_020),(1_000_000_010,1_000_000_021))):
            reference=tmp_path/f'reference-{index}.ftrace'
            shared=tmp_path/f'shared-{index}.ftrace'
            expected=export_window(asset,reference,*bounds)
            assert export_window(asset,shared,*bounds,native_export=query.export_source)==expected
            assert reference.read_bytes()==shared.read_bytes()
    assert capfd.readouterr().err.count('[native_summary_input] status=opened')==1
    with pytest.raises(RuntimeError,match='budget'):
        export_window(dict(path=str(source),format='openharmony_sys'),tmp_path/'too-small.ftrace',
            1_000_000_001,1_000_000_020,max_output_bytes=1)
    assert not (tmp_path/'too-small.ftrace').exists()


def test_sys_text_export_keeps_valid_events_when_one_payload_is_short(tmp_path):
    from test_sys_native_facts import capture
    source=capture(tmp_path/'short-event.sys',[
        (10,'print',1,dict(buf='B|1|startup')),
        (20,'custom_event',1,dict(value=7)),
        (30,'print',1,dict(buf='E')),
    ])
    source.write_bytes(source.read_bytes().replace(b'value; offset:8;',b'value; offset:9;'))
    output=tmp_path/'window.ftrace'
    asset=dict(path=str(source),format='openharmony_sys')
    result=export_window(asset,output,1_000_000_010,1_000_000_031)
    assert result['event_count']==2
    assert result['malformed_events']==1 and result['unknown_events']==0 and not result['complete']
    text=output.read_text('utf-8')
    assert 'B|1|startup' in text
    assert ': print: E\n' in text and 'custom_event:' not in text
    assert '# selected_malformed_event_payloads 1' in text

    empty=tmp_path/'unusable.ftrace'
    with pytest.raises(RuntimeError,match='event field exceeds record: value'):
        export_window(asset,empty,1_000_000_020,1_000_000_021)
    assert not empty.exists()


def test_sys_text_export_counts_escaped_events_without_extra_event_comments(tmp_path):
    from test_sys_native_facts import capture

    source=capture(tmp_path/'escaped.sys',[
        (10,'print',1,dict(buf='B|1|first\nsecond')),
        (20,'print',1,dict(buf='E')),
    ],names={1:'app'})
    output=tmp_path/'window.ftrace'
    asset=dict(path=str(source),format='openharmony_sys')
    bounds=(1_000_000_010,1_000_000_021)
    result=export_window(asset,output,*bounds)

    text=output.read_text('utf-8')
    assert result['event_count']==2 and result['escaped_events']==1
    assert not result['complete'] and result['bytes']==output.stat().st_size
    assert ': print: B|1|first\\nsecond\n' in text and ': print: E\n' in text
    assert '# codrax_byte_escaped_event' not in text
    shared=tmp_path/'shared.ftrace'
    with native_unit.summary_fact_cache(tmp_path) as query:
        assert export_window(asset,shared,*bounds,native_export=query.export_source)==result
    assert shared.read_bytes()==output.read_bytes()
