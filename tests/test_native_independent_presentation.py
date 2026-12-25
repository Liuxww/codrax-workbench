"""Independent layers require exact presentation witnesses through the native entry."""
import hashlib

import pytest

from test_native_parallel_1_sources_scopes import _execute, _source, _config


def presentation_trace(path, *, different_layers=False, second_thread=False, presented=True, conflict=False,
                       same_surface_name=False):
    rows=[]
    names={100:'com.example.app',101:'RenderThread',102:'VideoOutput',103:'VideoOutputOther',200:'Bridge',
           300:'OS_IPC',301:'render_service',302:'CompThread_0',303:'PresentFence_0'}
    pids={tid:100 if tid in (100,101,102,103) else 200 if tid==200 else 300 for tid in names}
    def event(time,tid,text):
        rows.append((time,f'{names[tid]}-{tid} ({pids[tid]}) [000] .... {time:.9f}: {text}\n'))
    def call(a,b,tid,name):
        event(a,tid,f'print: B|{pids[tid]}|{name}')
        event(b,tid,'print: E')
    call(1.0,1.3,100,'Choreographer#doFrame 42')
    call(1.001,1.002,100,'jank_event_sync: jank_frames=18 appid=synthetic')
    # A closed same-process draw bounds the guest frame independently of the host layers.
    call(1.205,1.295,101,'DrawFrames 42')
    event(.999,100,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    event(1.301,100,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    for number in range(2):
        shift=number*.06
        t=lambda ms:1+ms/1000+shift
        tid=103 if second_thread and number else 102
        layer=3 if different_layers and number else 2
        queue=124+layer-2
        seq=8+number
        name=f'ShellAssistantAnco_{2 if same_surface_name else layer}_SurfaceViewSurface'
        call(t(20),t(28),tid,'onFrameAvailable - SurfaceView[com.example.app/Activity]#13(f:0,a:1)')
        call(t(21),t(27),tid,f'ProducerSurfaceDelegator::QueueBuffer mSurfaceViewId: {layer}')
        call(t(24),t(24.8),300,f'H:FlushBuffer name: {name} queueId: {queue} sequence: {seq}')
        cycle=999+number
        call(t(30),t(33),301,f'H:ReceiveVsync name:rs now:{cycle} vsyncId:{44+number}')
        call(t(31),t(31.1),301,f'H:AcquireBuffer name: {name} queueId: {queue}')
        call(t(31.2),t(31.21),301,f'H:RsDebug surfaceHandler(id: {layer}) AcquireBuffer success, acquireTimeStamp = {cycle}, seq = {seq}.')
        call(t(31.25),t(31.26),301,f'H:video node: {layer}')
        flush_ns=round(t(24.5)*1e9)
        call(t(31.3),t(31.31),301,f'H:RecordFlushTime vsyncId:{44+number}, flushTimestamp:{flush_ns}')
        call(t(40),t(47),302,'H:ProcessComposerFrame screenId:0')
        call(t(40.1),t(40.2),302,f'H:CommitLayers rate:60,now:{cycle},vsyncId:{44+number},size:1,Names:{name},zorder: 0,')
        call(t(40.3),t(40.31),302,f'H:RSRenderSurfaceLayer::GetDelegateMode in:layerId={layer}, 0')
        call(t(45),t(45.1),302,f'H:PresentFence_0 {5+number}')
        call(t(45.2),t(51),303,f'H:Waiting for PresentFence_0 {5+number}')
        if presented:
            call(t(130),t(130.01),302,f'H:RecordBufferTime flushTimeStamp:{flush_ns}, presentTimestamp:{round(t(50)*1e9)}')
            if conflict:
                call(t(131),t(131.01),302,f'H:RecordBufferTime flushTimeStamp:{flush_ns}, presentTimestamp:{round(t(50.5)*1e9)}')
        pairs=[(21.2,21.4,tid,200,0),(22,22.2,200,300,0),
               (25,25.2,300,200,1),(26,26.2,200,tid,1)]
        for serial,(a,b,sender,receiver,reply) in enumerate(pairs,1+number*4):
            event(t(a),sender,f'binder_transaction: transaction={serial} dest_proc={pids[receiver]} dest_thread={receiver} reply={reply} flags=0')
            event(t(b),receiver,f'binder_transaction_received: transaction={serial}')
    call(1.51,1.511,100,'endOfTrace')
    path.write_text(''.join(row for _,row in sorted(rows,key=lambda item:item[0])),encoding='utf8')
    return path


def analyze(tmp_path, **options):
    path=presentation_trace(tmp_path/'present.ftrace',**options)
    source=_source('present',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    result=_execute(tmp_path,[source],mode='jank_event_sync')['analysis']
    finding=result['findings'][0]
    hints=[row for row in finding['content_submission_summaries'] if row.get('display_as_conclusion')]
    return result,finding,hints


def test_window_rebinding_preserves_planned_content_identity(tmp_path):
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    path=presentation_trace(tmp_path/'identity.ftrace')
    prefix=[]
    for i in range(20):
        stamp=.1+i*.002
        prefix.extend([f'VideoOutput-102 (100) [000] .... {stamp:.9f}: print: B|100|earlier_work\n',
                       f'VideoOutput-102 (100) [000] .... {stamp+.001:.9f}: print: E\n'])
    path.write_text(''.join(prefix)+path.read_text(encoding='utf8'),encoding='utf8')
    source=_source('identity',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    findings=[]
    for windowed in (False,True):
        manifest=dict(run_id='identity',config=_config('jank_event_sync'),sources=[source],
                      metrics=[],local_scopes=[],comparison_context={})
        request=_request(manifest,'identity','identity',native_unit.implementation_identity())
        request['input_assets']=[dict(source,cache_directory=str(tmp_path/str(windowed)))]
        if windowed:request['frame_fact_window_ms']=200
        analysis=native_unit.execute(request)['analysis']
        findings.append(next(row for row in analysis['findings'] if row['metric_kind']=='jank'))
    full,window=findings
    planned=window['scope_identity']['observation']['content_path_validation']['paths'][0]['producer']
    frozen=full['scope_identity']['observation']['content_path_validation']['paths'][0]['producer']
    assert planned['source_call_index']==frozen['source_call_index']
    original=full['content_path_validation']['paths'][0]['producer']
    rebound=window['content_path_validation']['paths'][0]['producer']
    assert original['source_call_index']!=rebound['source_call_index']
    for field in ('thread_id','source_line','source_end_line','start_ns','end_ns','refkind','closed'):
        assert original[field]==rebound[field]==planned[field]
    lines=path.read_text(encoding='utf8').splitlines()
    assert lines[rebound['source_line']-1].endswith(rebound['name'])
    assert lines[rebound['source_end_line']-1].endswith('print: E')
    assert rebound['identity_status']=='recorded_function'


@pytest.mark.parametrize('second_thread',[False,True])
def test_same_layer_merges_producers_and_binds_original_events(tmp_path,second_thread):
    _,finding,hints=analyze(tmp_path,second_thread=second_thread)
    assert len(hints)==1
    hint=hints[0]
    assert hint['presentation_claim'] is True and hint['causal_claim'] is False
    assert hint['root_cause']=='独立视频层持续呈现'
    assert hint['presented_buffer_count']==2
    assert hint['thread_ids']==([102,103] if second_thread else [102])
    assert hint['max_presentation_gap_ns']==60_000_000
    assert finding['content_path_validation']['pipeline_association']=='on_demand_bounded_host_evidence'
    from perfsage.vnext.native_preview_projection import mark_raw_preview
    chart=finding['result']['frame_trace_window']
    marked=mark_raw_preview(chart,finding,{},[dict(hint,rank=2)])
    assert not marked['evidence_causes'][0].get('unlocated')
    assert {102,301,302,303}.issubset({mark['thread_id'] for mark in marked['evidence_events']})


@pytest.mark.parametrize('same_surface_name',[False,True])
def test_different_layers_produce_separate_hints(tmp_path,same_surface_name):
    _,_,hints=analyze(tmp_path,different_layers=True,same_surface_name=same_surface_name)
    assert len(hints)==2
    assert len({row['root_cause'] for row in hints})==2
    assert {row['queue_id'] for row in hints}=={124,125}


@pytest.mark.parametrize('options',[dict(presented=False),dict(conflict=True)])
def test_fence_batch_without_unambiguous_present_time_is_details_only(tmp_path,options):
    _,finding,hints=analyze(tmp_path,**options)
    assert not hints
    assert any(row['fence_linked_frame_count'] for row in finding['content_submission_summaries'])
    from perfsage.vnext.native_supplementary_projection import append_content_submission_summaries
    from copy import deepcopy
    existing=[dict(root_cause='原因待确认',root_cause_id='unknown',evidence_details='原根因详情')]
    saved=deepcopy(finding)
    rows=append_content_submission_summaries(existing,finding)
    assert rows==existing and rows[0]['evidence_details']=='原根因详情'
    assert finding==saved


def test_presentation_hint_keeps_unknown_primary_and_primary_statistics(tmp_path):
    _,finding,hints=analyze(tmp_path)
    from perfsage.vnext.report_conclusions import finalize_conclusions
    rows=finalize_conclusions([dict(root_cause='原因待确认',root_cause_id='unknown',rank=1),dict(hints[0],rank=2)])[0]
    assert rows[0]['root_cause_id']=='unknown' and rows[1]['presentation_claim']
    from perfsage.vnext.report_issue_projection import presentation_issues
    card=dict(frame_key=finding['observation_id'],app_name='com.example.app',target=dict(analysis_results=rows))
    issues=presentation_issues([card,card],5)
    assert len(issues)==1 and issues[0]['affected_frames']==1
    issues=presentation_issues([card,card],20,{finding['observation_id']:dict(count=18)})
    assert issues[0]['affected_frames']==18 and issues[0]['total_frame_ratio']==90


@pytest.mark.parametrize('changed', ['sequence','flush_timestamp','producer'])
def test_missing_exact_link_cannot_publish_presentation_hint(tmp_path,changed):
    path=presentation_trace(tmp_path/'missing-link.ftrace')
    text=path.read_text(encoding='utf8')
    if changed=='sequence':text=text.replace('seq = 8.','seq = 88.').replace('seq = 9.','seq = 99.')
    elif changed=='flush_timestamp':text=text.replace('RecordBufferTime flushTimeStamp:','RecordBufferTime unrelatedTimestamp:')
    else:text=text.replace('onFrameAvailable','ordinaryCallback').replace('ProducerSurfaceDelegator::QueueBuffer','ordinaryWork')
    path.write_text(text,encoding='utf8')
    source=_source('missing-link',path,platform='guest',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    finding=_execute(tmp_path,[source],mode='jank_event_sync')['analysis']['findings'][0]
    assert not any(row.get('display_as_conclusion') for row in finding.get('content_submission_summaries',[]))
    if changed=='producer':
        assert 'content_path_validation' not in finding
        assert not {301,302,303}.intersection(track['thread_id'] for track in finding['result']['frame_trace_window']['tracks'])


def test_actual_report_keeps_primary_and_projects_hint_and_evidence(tmp_path):
    analysis,finding,hints=analyze(tmp_path)
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.legacy_report_adapter import adapt
    from test_native_parallel_1_sources_scopes import _config
    payload=adapt(trace_result(analysis,dict(run_id='presentation-report',config=_config('jank_event_sync'),sources=[])))
    card=payload['frame']['items'][0]
    target=card['target']
    cause=next(row for row in target['analysis_results'] if row.get('presentation_claim'))
    assert cause['root_cause']==hints[0]['root_cause']
    assert target['analysis_results'][0]['root_cause_id']!=cause['root_cause_id']
    assert '可能没有明显感知卡顿' in cause['evidence']
    issues=payload['overview']['issue_list']
    assert [row['root_cause'] for row in issues]==[card['ledger_heads']['single']['label']]
    assert cause['root_cause'] not in {row['root_cause'] for row in issues}
    assert cause['root_cause'] not in {row['root_cause'] for row in payload['overview']['root_cause_distribution']}
    chart=card['trace_evidence']['target']
    markers=[mark for mark in chart['evidence_causes'] if mark['rank']==cause['rank']]
    assert markers and not any(mark.get('unlocated') for mark in markers)
    assert {102,301,302,303}.issubset({mark['thread_id'] for mark in chart['evidence_events'] if mark['rank']==cause['rank']})
