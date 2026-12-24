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


@pytest.mark.parametrize('platform,bind,expected', [
    ('aosp','main','cold_marker_observed'), ('guest','main','cold_marker_observed'),
    ('guest','worker','unknown'), ('aosp','none','unknown'),
    ('harmony','main','cold'), ('harmony','existing','hot'), ('harmony','none','unknown'),
])
@pytest.mark.parametrize('explicit_platform',[True,False])
def test_operation_light_scan_frame_prefix(tmp_path, platform, bind, expected, explicit_platform):
    _,manifest=run_startup(tmp_path, platform=platform, bind=bind)
    source,=manifest['sources']
    path=Path(source['path'])
    # 卓易通的客体标记参数可以使用不同的 PID 命名空间。
    if platform=='guest':
        path.write_text(path.read_text().replace('B|100|bindApplication','B|7|bindApplication'))
        source=dict(source,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    result=native_unit.execute(dict(schema='native-summary-frame-scan-request/1',source=source,
        configuration=manifest['config'],start_ns=250_000_000,end_ns=1_200_000_000,thread_id=0,
        operation_behavior_only=True,operation_scoped_facts=True,
        startup_frames=[dict(observation_id='frame',thread_id=100,start_ns=1_000_000_000,
                             platform=platform if explicit_platform else '')]))
    frame,=result['startup_frame_evidence']
    assert frame['state']==expected
    if expected=='cold_marker_observed':
        assert frame['marker_ns']==100_000_000


def run_startup(tmp_path, *, side='target', bind='main', windowed=True,
                name='点击启动应用', normal=False, truncated=False, second=False, platform='aosp',final=False,
                binary=False,bind_time=.1,duplicate_main=False,worker_frame=False,history=(),declared='com.example.app'):
    rows=[];events=[]
    def event(t, tid, pid, app, body):
        rows.append((t, f'{app}-{tid} ({pid}) [000] .... {t:.9f}: print: {body}\n'))
        events.append((round(t*1_000_000_000),'print',tid,dict(buf=body)))
    def span(t, end, label, tid=100, pid=100, app='com.example.app'):
        event(t,tid,pid,app,f'B|{pid}|{label}')
        event(end,tid,pid,app,'E')
    for item in history:span(*item)
    if not truncated:
        if platform=='harmony':span(0,.001,'captureStart',tid=9,pid=9,app='init')
        else:span(0,.001,'captureStart')
    if platform=='harmony':
        if bind in ('main','existing'):
            birth=.08 if bind=='main' else .02
            rows.append((birth,f'init-9 (9) [000] .... {birth:.9f}: sched_process_fork: comm=init pid=9 child_comm=com.example.app child_pid=100\n'))
        if bind=='main':
            span(.1,.11,'H:MainThread::HandleLaunchApplication')
            span(.2,.21,'H:JsUIAbility::OnStart')
        span(.3,.31,'H:JsUIAbility::OnForeground')
        span(1,1.1,'H:OnVsyncEvent now:1000000000 vsyncId:42')
    else:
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
    operation=dict(source_id=side,side=side,application=declared,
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


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('windowed',[False,True])
def test_declared_full_package_finds_unique_startup_comm(tmp_path,platform,windowed):
    result,_=run_startup(tmp_path,platform=platform,windowed=windowed,declared='org.com.example.app')
    row,=result['analysis']['operation_startup_states']
    assert row['application']=='org.com.example.app'
    assert row['state']=='cold' and row['main_thread_id']==100


@pytest.mark.parametrize('peer',['net.com.example.app','org.com.example.app'])
def test_startup_comm_never_borrows_another_process_bind(tmp_path,peer):
    result,_=run_startup(tmp_path,declared='org.com.example.app',
                         history=[(.92,.95,'Choreographer#doFrame 7',200,200,peer)])
    row,=result['analysis']['operation_startup_states']
    assert row['state']=='unknown' and row['main_thread_id'] is None


@pytest.mark.parametrize('platform',['aosp','guest'])
@pytest.mark.parametrize('windowed',[False,True])
def test_confirmed_window_owner_prevents_suffix_reassignment(tmp_path,platform,windowed):
    marker='notifyContentCapture(START) for {net.com.example.app/org.shared.Page}'
    result,_=run_startup(tmp_path,platform=platform,declared='org.com.example.app',windowed=windowed,
                         history=[(.91,.92,marker)])
    row,=result['analysis']['operation_startup_states']
    assert row['state']=='unknown' and row['main_thread_id'] is None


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


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
@pytest.mark.parametrize('binary', [False, True])
@pytest.mark.parametrize('normal', [False, True])
def test_catalogue_saves_only_observed_binds_for_selected_frames(tmp_path, platform, binary, normal):
    _,target=run_startup(tmp_path,platform=platform,binary=binary)
    _,baseline=run_startup(tmp_path,platform=platform,binary=binary,side='baseline',
                           normal=normal,bind_time=.12)
    manifest=dict(target,sources=target['sources']+baseline['sources'],
                  local_scopes=target['local_scopes']+baseline['local_scopes'])
    request=_request(manifest,'startup-pair','startup-pair',native_unit.implementation_identity())
    request.update(input_assets=manifest['sources'],frame_fact_window_ms=200,
                   final_frame_results=True,frame_cards_only=True,output_profile='report')
    analysis=native_unit.execute(request)['analysis']
    if platform=='harmony':
        assert all('startup_bind_evidence' not in source for source in analysis['sources'])
        return
    if normal:
        assert any(row['side']=='baseline' and row['count']==0 for row in analysis['findings'])
    for source,raw in zip(analysis['sources'],manifest['sources']):
        saved,=source['startup_bind_evidence']
        stamp=next(row['start_ns'] for row in analysis['findings'] if row['source_id']==source['source_id'])
        assert saved['start_ns']==stamp
        receipt=native_unit.execute(dict(schema='native-summary-frame-scan-request/1',source=raw,
            configuration=manifest['config'],start_ns=stamp,end_ns=stamp+1,thread_id=0,
            operation_behavior_only=True,startup_frames=[dict(observation_id='f',
                thread_id=100,start_ns=stamp,platform='aosp')]))
        assert receipt['startup_frame_evidence']==[dict(saved,observation_id='f')]
        assert saved['state']=='cold_marker_observed'
        assert saved['marker_ns']==(1_000_000_000 if binary else 0)+(100_000_000 if raw['side']=='target' else 120_000_000)


@pytest.mark.parametrize('bind,stamp',[('worker',.1),('other',.1),('none',.1),('main',1.2)])
def test_catalogue_never_infers_a_binding_from_another_thread_or_after_the_frame(tmp_path, bind, stamp):
    _,target=run_startup(tmp_path,bind=bind,bind_time=stamp)
    _,baseline=run_startup(tmp_path,side='baseline',normal=True)
    manifest=dict(target,sources=target['sources']+baseline['sources'],
                  local_scopes=target['local_scopes']+baseline['local_scopes'])
    request=_request(manifest,'startup-pair','startup-pair',native_unit.implementation_identity())
    request.update(input_assets=manifest['sources'],frame_fact_window_ms=200)
    sources=native_unit.execute(request)['analysis']['sources']
    assert 'startup_bind_evidence' not in sources[0]
    assert sources[1]['startup_bind_evidence'][0]['state']=='cold_marker_observed'


@pytest.mark.parametrize('bind_time,state',[(.05,'cold'),(1.2,'warm_or_hot')])
def test_bind_uses_half_open_operation_bounds(tmp_path,bind_time,state):
    result,_=run_startup(tmp_path,bind_time=bind_time)
    assert result['analysis']['operation_startup_states'][0]['state']==state


@pytest.mark.parametrize('bind,state',[('main','cold'),('existing','warm_or_hot'),('none','unknown')])
def test_harmony_operation_startup_uses_lifecycle_and_process_birth(tmp_path,bind,state):
    result,_=run_startup(tmp_path,platform='harmony',bind=bind)
    row,=result['analysis']['operation_startup_states']
    assert row['platform']=='harmony' and row['main_thread_id']==100
    assert row['state']==state and row['bind_application_ns'] is None
    assert row['startup_evidence']['activation_marker'].startswith('H:JsUIAbility::')


@pytest.mark.parametrize('attached,expected',[(False,'unknown'),(True,'cold')])
def test_harmony_spawn_chain_without_kernel_birth(tmp_path,attached,expected):
    history=[(.07,.08,'H:AppSpawnExecuteSpawningHook'),(.15,.17,'H:MainThread::HandleLaunchApplication')]
    if attached:history.append((.10,.11,'H:MainThread::Attach'))
    result,_=run_startup(tmp_path,platform='harmony',bind='none',history=history)
    row,=result['analysis']['operation_startup_states']
    assert row['state']==expected
    assert 'process_start_ns' not in row['startup_evidence']
    if attached:assert row['startup_evidence']['spawn_ns']==70_000_000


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
    assert row['state']=='warm_or_hot'
    assert row['main_thread_id']==100 and row['bind_application_ns'] is None


def test_truncated_capture_without_bind_is_unknown(tmp_path):
    result,_=run_startup(tmp_path,bind='none',truncated=True)
    assert result['analysis']['operation_startup_states'][0]['state']=='unknown'


def test_non_startup_operation_does_not_collect_states(tmp_path):
    result,_=run_startup(tmp_path,name='滑动页面')
    assert not result['analysis'].get('operation_startup_states')


def test_each_execution_uses_own_half_open_operation_window(tmp_path):
    result,_=run_startup(tmp_path,second=True)
    assert [row['state'] for row in result['analysis']['operation_startup_states']]==['cold','warm_or_hot']


@pytest.mark.parametrize('platform',['aosp','guest'])
@pytest.mark.parametrize('binary',[False,True])
@pytest.mark.parametrize('history,state',[
    ([(.1,.11,'performCreate:Main')],'warm'),
    ([(.01,.02,'performStop:Main'),(.32,.33,'performResume:Main')],'hot'),
    ([(.01,.02,'performStop:Other'),(.32,.33,'performResume:Main')],'warm_or_hot'),
    ([(.01,.02,'performStop:Main'),(.03,.04,'performDestroy:Main'),(.32,.33,'performResume:Main')],'warm_or_hot'),
])
def test_activity_instance_evidence(tmp_path,platform,binary,history,state):
    result,_=run_startup(tmp_path,platform=platform,binary=binary,bind='none',history=history)
    row,=result['analysis']['operation_startup_states']
    assert row['state']==state
    assert row['startup_evidence']['activation_marker'].startswith('perform')
    assert ('previous_stop_ns' in row['startup_evidence'])==(state=='hot')


@pytest.mark.parametrize('history,state',[
    ([(.20,.21,'OnStart'),(.302,.304,'OnSceneCreated')],'warm'),
    ([(.20,.21,'OnStart'),(.202,.204,'OnSceneCreated')],'prelaunch'),
    ([(.022,.030,'OnStart'),(.024,.025,'OnSceneCreated'),(.038,.040,'OnBackground')],'prelaunch'),
    ([(.022,.030,'OnForeground'),(.024,.025,'OnSceneCreated'),(.038,.040,'OnBackground')],'hot'),
    ([(.022,.030,'OnForeground'),(.024,.025,'OnSceneCreated'),(.038,.040,'OnBackground'),(.041,.042,'OnStop')],'warm_or_hot'),
    ([(.038,.040,'OnBackground')],'warm_or_hot'),
])
def test_harmony_scene_owner_and_previous_lifecycle(tmp_path,history,state):
    result,_=run_startup(tmp_path,platform='harmony',bind='existing',
                         history=[(a,b,'H:JsUIAbility::'+name) for a,b,name in history])
    row,=result['analysis']['operation_startup_states']
    assert row['state']==state
    baseline=dict(row,side='baseline',source_id='b',state='hot')
    comparison=compare([row,baseline])
    assert comparison['counts']['target'][state]==1
    assert comparison['status']=={'hot':'same','warm_or_hot':'unknown'}.get(state,'different')


def compare(records):
    return native_unit.execute(dict(schema='native-startup-state-comparison-request/1',records=records))['rows'][0]


@pytest.mark.parametrize('target,baseline,status',[
    ('main','main','same'),('none','none','unknown'),('main','none','unknown'),('none','main','unknown')])
def test_native_comparison_includes_baseline_without_jank(tmp_path,target,baseline,status):
    a,_=run_startup(tmp_path,bind=target)
    b,_=run_startup(tmp_path,side='baseline',bind=baseline,normal=True)
    assert not any(row.get('metric_kind')=='jank' and row.get('count',0)>0 for row in b['analysis']['findings'])
    records=a['analysis']['operation_startup_states']+b['analysis']['operation_startup_states']
    value=compare(records+records)
    assert value['status']==status
    assert len(value['executions'])==2  # Duplicates never inflate execution counts.
    if status=='same':assert value['text'].startswith('启动状态一致：均为')


def test_tied_states_use_first_and_unknown_majority_remains_unknown(tmp_path):
    a,_=run_startup(tmp_path,second=True)
    b,_=run_startup(tmp_path,side='baseline')
    records=a['analysis']['operation_startup_states']+b['analysis']['operation_startup_states']
    assert compare(records)['status']=='same'  # A tie uses the first cold record.
    records[-1]=dict(records[-1],state='unknown')
    assert compare(records)['status']=='unknown'


@pytest.mark.parametrize('change',[
    dict(state='hot',bind_application_ns=None),
    dict(reason='startup_capture_coverage_unverified',state='unknown'),
    dict(bind_application_source_line=999),
])
def test_conflicting_saved_execution_keeps_first_per_state_and_counts_conflicts(tmp_path,change):
    raw,_=run_startup(tmp_path)
    original,=raw['analysis']['operation_startup_states']
    changed=dict(original,**change)
    baseline=dict(original,side='baseline',source_id='baseline')
    records=[original,changed,baseline,original]
    result=compare(records)
    assert result['status']=='same'
    assert result['counts']['target']==dict(cold=1,hot=int(changed['state']=='hot'),unknown=int(changed['state']=='unknown'))
    assert result['counts']['baseline']==dict(cold=1,hot=0,unknown=0)
    assert result['executions'][0]==original
    assert result['conflict_count']==1
    assert '冲突' in result['text']


def test_comparison_takes_majority_after_five_field_deduplication(tmp_path):
    raw,_=run_startup(tmp_path)
    original,=raw['analysis']['operation_startup_states']
    hot=dict(original,state='hot',bind_application_ns=None)
    hot2=dict(hot,source_id='second-source')
    baseline=dict(hot,source_id='baseline',side='baseline')
    result=compare([original,hot,hot2,baseline]+[original]*20)
    assert result['status']=='same'
    assert result['counts']['target']==dict(cold=1,hot=2,unknown=0)
    assert result['conflict_count']==1
    assert result['executions']==[original,hot,hot2,baseline]
    assert '均为热启动' in result['text']
    unknown=dict(original,state='unknown',source_id='unknown')
    assert compare([original,unknown,dict(unknown,source_id='unknown2'),baseline])['status']=='unknown'


def test_same_state_conflicts_preserve_first_scope_and_do_not_add_votes():
    first=dict(source_id='source',side='target',execution_identity='run',application='app',state='cold',
        scope=dict(test_case_name='case',operation_name='启动'),reason='first',bind_application_ns=123)
    changed=dict(first,reason='later',scope=dict(first['scope'],extra='metadata'))
    baseline=dict(first,side='baseline')
    result=compare([first,changed,changed,first,baseline])
    assert result['executions']==[first,baseline]
    assert result['counts']['target']==dict(cold=1,hot=0,unknown=0)
    assert result['conflict_count']==2
    assert result['status']=='same'


@pytest.mark.parametrize('field,value',[('side','invalid'),('state','invalid')])
def test_invalid_saved_state_still_rejected(field,value):
    row=dict(source_id='s',side='target',execution_identity='run',application='app',state='cold',
        scope=dict(operation_name='启动'))
    with pytest.raises(native_unit.NativeUnitRejected,match='invalid saved operation startup state'):
        compare([dict(row,**{field:value})])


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
    evidence=SimpleNamespace(known={},statistics=SimpleNamespace(roots={},known={}),operation_contexts=[],
        operation_context_ready=False,has_baseline=True,activity_scopes=[],source_names={},
        activity_ready=False,activity_records=[])
    display=project_answer(answer,evidence,dict(operation=operation))
    (tmp_path/'render').mkdir()
    report=render_saved_summary(tmp_path/'render',display,{})
    assert comparison['text'] in Path(report['html_path']).read_text('utf-8')
    single=dict(operation,has_baseline=False,
        startup_state_comparison=compare(raw['analysis']['operation_startup_states']))
    display=project_answer(answer,evidence,dict(operation=single))
    assert display['startup_state_comparison']['text']=='启动条件 · 目标 冷启动 1 次'


@pytest.mark.parametrize('platform',['guest','harmony'])
def test_same_package_startup_only_uses_current_drawing_platform(tmp_path,platform):
    from contextlib import nullcontext
    from perfsage.vnext import completed_frames
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.vnext.frame_card_report import compose
    implementation=native_unit.implementation_identity()
    raw,manifest=run_startup(tmp_path,platform=platform,final=True)
    states=raw['analysis']['operation_startup_states']
    original,=states
    other=dict(original,state='hot',main_thread_id=200,execution_identity='other-platform')
    if platform=='guest':other['platform']='harmony'
    else:other.pop('platform')
    states.append(other)
    request=_request(manifest,'startup-states-target','startup-states',implementation)
    request.update(final_frame_results=True,frame_cards_only=True,output_profile='report',frame_fact_window_ms=200)
    prepared=prepare(raw,manifest)
    # An explicit single-platform fixture omits the mixed-capture partition labels.
    for finding in prepared['analysis']['findings']:finding['scope']['report_platform']=platform
    for count in prepared['analysis'].get('frame_count_summary',()):count['report_platform']=platform
    ref=completed_frames.save(tmp_path,request,prepared,nullcontext,lambda:False)
    result=compose(manifest,[ref],'startup-states',implementation,cancelled=lambda:False)
    try:
        row,=result['platform_reports'][platform]['overview']['operation_comparison']['rows']
        assert row['startup_state_comparison']['executions']==[original]
    finally:result['findings'].close()


@pytest.mark.parametrize('conflict',[False,True])
@pytest.mark.parametrize('baseline_state,history',[
    ('hot',[(.01,.02,'performStop:Main'),(.32,.33,'performResume:Main')]),
    ('warm',[(.1,.11,'performCreate:Main')]),
    ('warm_or_hot',[]),
])
def test_final_native_checkpoints_publish_startup_comparison_with_zero_jank_baseline(tmp_path,conflict,baseline_state,history):
    from contextlib import nullcontext
    from perfsage.vnext import completed_frames
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.vnext.frame_card_report import compose
    refs=[];manifests=[]
    implementation=native_unit.implementation_identity()
    for side in ('target','baseline'):
        raw,manifest=run_startup(tmp_path,side=side,bind='main' if side=='target' else 'none',
            normal=side=='baseline',final=True,history=history if side=='baseline' else ())
        if conflict and side=='target':
            original,=raw['analysis']['operation_startup_states']
            raw['analysis']['operation_startup_states'].append(dict(original,state='hot',bind_application_ns=None))
        request=_request(manifest,'startup-states-'+side,'startup-states',implementation)
        request.update(final_frame_results=True,frame_cards_only=True,output_profile='report',frame_fact_window_ms=200)
        refs.append(completed_frames.save(tmp_path,request,prepare(raw,manifest),nullcontext,lambda:False))
        manifests.append(manifest)
    manifest=dict(manifests[0],sources=manifests[0]['sources']+manifests[1]['sources'])
    result=compose(manifest,refs,'startup-states',implementation,cancelled=lambda:False)
    try:
        row,=result['overview']['operation_comparison']['rows']
        assert row['baseline_count']==0
        assert row['startup_state_comparison']['status']==('unknown' if baseline_state=='warm_or_hot' else 'different')
        assert row['startup_state_comparison']['counts']['baseline'][baseline_state]==1
        assert row['startup_state_comparison']['counts']['target']['hot']==int(conflict)
        assert row['startup_state_comparison']['conflict_count']==int(conflict)
    finally:result['findings'].close()
