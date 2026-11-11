"""Startup facts survive catalogue hydration and reach operation summaries."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext import operation_agent_summary as summaries
from perfsage.vnext.summary_agent import project_answer
from perfsage.vnext.summary_llm import render_saved_summary
from test_native_parallel_1_sources_scopes import _config, _source


def run_startup(tmp_path, *, side='target', bind='main', windowed=True,
                name='点击启动应用', normal=False, truncated=False, second=False, platform='aosp',final=False,
                binary=False,bind_time=.1,duplicate_main=False,worker_frame=False):
    rows=[];events=[]
    def event(t, tid, pid, app, body):
        rows.append((t, f'{app}-{tid} ({pid}) [000] .... {t:.9f}: print: {body}\n'))
        events.append((round(t*1_000_000_000),'print',tid,dict(buf=body)))
    def span(t, end, label, tid=100, pid=100, app='com.example.app'):
        event(t,tid,pid,app,f'B|{pid}|{label}')
        event(end,tid,pid,app,'E')
    if not truncated:span(0,.001,'captureStart')
    if bind=='main':span(bind_time,bind_time+.01,'bindApplication')
    if bind=='worker':span(.1,.11,'bindApplication',101)
    if bind=='other':span(.1,.11,'bindApplication',200,200,'com.other.app')
    if not truncated:span(.3,.31,'activityStart')
    span(1,1.01 if normal else 1.1,'Choreographer#doFrame 42')
    if duplicate_main:span(1,1.1,'Choreographer#doFrame 42',200,200)
    if worker_frame:span(1,1.1,'Choreographer#doFrame 42',101)
    span(1.3,1.31,'captureEnd')
    if second:
        span(1.5,1.51,'activityResume')
        span(2,2.1,'Choreographer#doFrame 43')
        span(2.6,2.61,'captureEnd')
    path=tmp_path/(side+('.sys' if binary else '.ftrace'))
    if binary:
        from test_sys_native_facts import capture
        capture(path,sorted(events,key=lambda row:row[0]),
            names={100:'com.example.app',101:'worker',200:'com.other.app'},processes={100:100,101:100,200:200})
    else:path.write_text(''.join(line for _,line in sorted(rows)),encoding='utf-8')
    source=_source(side,path,side=side,format='openharmony_sys' if binary else 'text_ftrace',
        sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    operation=dict(source_id=side,side=side,application='com.example.app',
        test_case_name='启动场景',test_case_execution_id='run1',operation_name=name,
        operation_index=1,start_us=50_000,end_us=1_200_000,time_domain='trace')
    if binary:operation.update(start_us=1_050_000,end_us=2_200_000)  # SYS fixture page base is 1s.
    operations=[operation]
    if second:operations.append(dict(operation,operation_index=2,start_us=1_400_000,end_us=2_400_000))
    config=_config();config['frame_platform']=platform
    manifest=dict(run_id='startup-states',config=config,sources=[source],metrics=[],
        local_scopes=operations,comparison_context={})
    request=_request(manifest,'startup-states-'+side,'startup-states',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/(side+'-facts')))]
    if windowed:request['frame_fact_window_ms']=200
    if final:request.update(final_frame_results=True,frame_cards_only=True,output_profile='report')
    return native_unit.execute(request),manifest


@pytest.mark.parametrize('platform',['aosp','guest'])
@pytest.mark.parametrize('windowed',[False,True])
@pytest.mark.parametrize('binary',[False,True])
def test_bind_before_200ms_window_is_saved_with_exact_main_thread(tmp_path,platform,windowed,binary):
    result,_=run_startup(tmp_path,platform=platform,windowed=windowed,binary=binary)
    row,=result['analysis']['operation_startup_states']
    assert row['state']=='cold'
    assert row['main_thread_id']==100
    shift=1_000_000_000 if binary else 0
    assert row['bind_application_ns']==100_000_000+shift
    assert row['bind_application_ns']<1_000_000_000+shift-200_000_000


@pytest.mark.parametrize('bind_time,state',[(.05,'cold'),(1.2,'hot')])
def test_bind_uses_half_open_operation_bounds(tmp_path,bind_time,state):
    result,_=run_startup(tmp_path,bind_time=bind_time)
    assert result['analysis']['operation_startup_states'][0]['state']==state


def test_two_main_processes_with_same_application_name_remain_unknown(tmp_path):
    result,_=run_startup(tmp_path,duplicate_main=True)
    row,=result['analysis']['operation_startup_states']
    assert row['state']=='unknown' and row['reason']=='ambiguous_application_main_thread'


def test_same_name_worker_frame_cannot_replace_main_thread(tmp_path):
    result,_=run_startup(tmp_path,worker_frame=True)
    row,=result['analysis']['operation_startup_states']
    assert row['state']=='cold' and row['main_thread_id']==100


@pytest.mark.parametrize('bind',['none','worker','other'])
@pytest.mark.parametrize('binary',[False,True])
def test_foreign_or_worker_bind_does_not_make_application_cold(tmp_path,bind,binary):
    result,_=run_startup(tmp_path,bind=bind,binary=binary)
    row,=result['analysis']['operation_startup_states']
    assert row['state']=='hot'
    assert row['main_thread_id']==100 and row['bind_application_ns'] is None


def test_truncated_capture_without_bind_is_unknown(tmp_path):
    result,_=run_startup(tmp_path,bind='none',truncated=True)
    assert result['analysis']['operation_startup_states'][0]['state']=='unknown'


def test_non_startup_operation_does_not_collect_states(tmp_path):
    result,_=run_startup(tmp_path,name='滑动页面')
    assert not result['analysis'].get('operation_startup_states')


def test_each_execution_uses_own_half_open_operation_window(tmp_path):
    result,_=run_startup(tmp_path,second=True)
    assert [row['state'] for row in result['analysis']['operation_startup_states']]==['cold','hot']


def compare(records):
    return native_unit.execute(dict(schema='native-startup-state-comparison-request/1',records=records))['rows'][0]


@pytest.mark.parametrize('target,baseline,status',[
    ('main','main','same'),('none','none','same'),('main','none','different'),('none','main','different')])
def test_native_comparison_includes_baseline_without_jank(tmp_path,target,baseline,status):
    a,_=run_startup(tmp_path,bind=target)
    b,_=run_startup(tmp_path,side='baseline',bind=baseline,normal=True)
    assert not any(row.get('metric_kind')=='jank' and row.get('count',0)>0 for row in b['analysis']['findings'])
    records=a['analysis']['operation_startup_states']+b['analysis']['operation_startup_states']
    value=compare(records+records)
    assert value['status']==status
    assert len(value['executions'])==2  # Duplicates never inflate execution counts.
    if status=='same':assert value['text'].startswith('启动状态一致：均为')


def test_mixed_and_unknown_do_not_claim_same(tmp_path):
    a,_=run_startup(tmp_path,second=True)
    b,_=run_startup(tmp_path,side='baseline')
    records=a['analysis']['operation_startup_states']+b['analysis']['operation_startup_states']
    assert compare(records)['status']=='mixed'
    records[-1]=dict(records[-1],state='unknown')
    assert compare(records)['status']=='unknown'


def test_saved_states_reach_checkpoint_summary_packet_and_render(tmp_path):
    from perfsage.vnext.frame_card_records import prepare
    from test_operation_agent_summary import setup
    raw,manifest=run_startup(tmp_path)
    raw['analysis']['frame_card_schema']='frame-card-checkpoint/1'
    outcome=prepare(raw,manifest)
    assert outcome['analysis']['operation_startup_states']==raw['analysis']['operation_startup_states']
    baseline=dict(raw['analysis']['operation_startup_states'][0],side='baseline',source_id='baseline',state='hot',bind_application_ns=None)
    comparison=compare(raw['analysis']['operation_startup_states']+[baseline])
    context,result=setup(tmp_path,[1])
    row=result['overview']['operation_comparison']['rows'][0]
    row['startup_state_comparison']=comparison
    selected=summaries.select(result['overview'])
    paths=summaries._prepare(context,result,selected,lambda:None)
    path,_=paths[selected[0]['operation_id']]
    operation=json.loads(path.read_text('utf-8').splitlines()[0])['operation']
    assert operation['startup_state_comparison']==comparison
    answer=dict(summary='启动条件有差异，相关丢帧仍按保存证据解释。',highlights=[],issues=[],other_issues='',limitations='')
    display=project_answer(answer,SimpleNamespace(known={},statistics=SimpleNamespace(roots={})),dict(operation=operation))
    (tmp_path/'render').mkdir()
    report=render_saved_summary(tmp_path/'render',display,{})
    assert comparison['text'] in Path(report['html_path']).read_text('utf-8')


def test_final_native_checkpoints_publish_startup_comparison_with_zero_jank_baseline(tmp_path):
    from contextlib import nullcontext
    from perfsage.vnext import completed_frames
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.vnext.frame_card_report import compose
    refs=[];manifests=[]
    implementation=native_unit.implementation_identity()
    for side in ('target','baseline'):
        raw,manifest=run_startup(tmp_path,side=side,bind='main' if side=='target' else 'none',
            normal=side=='baseline',final=True)
        request=_request(manifest,'startup-states-'+side,'startup-states',implementation)
        request.update(final_frame_results=True,frame_cards_only=True,output_profile='report',frame_fact_window_ms=200)
        refs.append(completed_frames.save(tmp_path,request,prepare(raw,manifest),nullcontext,lambda:False))
        manifests.append(manifest)
    manifest=dict(manifests[0],sources=manifests[0]['sources']+manifests[1]['sources'])
    result=compose(manifest,refs,'startup-states',implementation,cancelled=lambda:False)
    try:
        row,=result['overview']['operation_comparison']['rows']
        assert row['baseline_count']==0
        assert row['startup_state_comparison']['status']=='different'
        assert row['startup_state_comparison']['counts']['baseline']['hot']==1
    finally:result['findings'].close()
