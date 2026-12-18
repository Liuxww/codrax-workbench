"""Production chat graphs with deterministic model calls and published test data."""
import json

import pytest
from fastapi.testclient import TestClient

from perfsage.workbench.app import create_app
from test_agent_chat import MODEL, fake_model
from test_codrax_inquiry import investigation
from test_report_followups import reports
from test_workbench_app import service
from test_workbench_startup_statistics import publish_startup, saved_startup_result

API='/api/workbench/v1'


@pytest.fixture(params=['langchain','deepagents'])
def client(service,request):
    if request.param=='deepagents':
        pytest.importorskip('deepagents')
    app=create_app(service[0].state.store.root,hosts=('testserver',),origins=('http://testserver',),
                   assistant_model=MODEL,agent_chat=dict(enabled=True,report_harness=request.param))
    return TestClient(app,cookies=service[1].cookies,headers=service[2])


@pytest.fixture(autouse=True)
def no_classifier(monkeypatch):
    async def classify(model,message,history,context):
        pytest.fail('unified agent must not classify before choosing tools')
    monkeypatch.setattr('perfsage.workbench.chat_intent.classify',classify)


def test_followup_is_bound_to_the_selected_publication_and_requires_confirmation(client,investigation,fake_model,service):
    import hashlib
    from test_agent_trace_sources import admitted_trace
    from perfsage.workbench import worker
    from perfsage.vnext.result_store import ResultReader,write_result
    from perfsage.workbench.report_query_session import ReportQuerySession
    path,job,store=(investigation[k] for k in ('analysis','job','store'))
    goal=dict(question_id='Q1',topic='预取生效吗',status='partial',gaps=['触发证据不足'])
    saved=ResultReader(path).read()
    saved['overview']=dict(analysis_focus=dict(review=dict(continuation=[goal])))
    write_result(path,saved)
    _,baseline,_,_=admitted_trace(service,investigation['trace'].read_bytes()+b'\n')
    with store.db(write=True) as db:
        request=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(job,)).fetchone()[0])
        request['dataset_ids'].append(baseline['id'])
        request.update(kind='trace',analysis_intent='旧版原话',analysis_intensity='medium',
                       configuration=json.loads(db.execute('SELECT config FROM profiles WHERE id=?',(request['profile_id'],)).fetchone()[0]),
                       dataset_roles=dict(zip(request['dataset_ids'],('target','baseline'))))
        db.execute('UPDATE jobs SET request=? WHERE id=?',(json.dumps(request),job))
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(path.read_bytes()).hexdigest(),job))
    session=ReportQuerySession(store,lambda *args:None)
    try:
        page=session.read(job,'还缺什么',analysis=dict(section='version'))
        assert any('触发证据不足' in entry['text'] for entry in page['excerpts'])
    finally:
        session.close()
    install,AI=fake_model
    message='补查预取是否导致后续工作增加并更新报告'
    install([AI(content='',tool_calls=[dict(id='more',name='prepare_analysis',
             args=dict(draft_action='continue',analysis_intent=message))])])
    response=client.post(API+'/chat?stream=false',json=dict(message=message,selected_job_id=job))
    result=response.json()
    assert result.get('execution')=='confirm',result
    plan=result['plan']
    assert plan['job_id']==job and plan['followup']==message and plan['action']=='rerun'
    path=API+'/jobs/'+job+'/rerun'
    data=dict(request_key='revision',**{k:plan[k] for k in ('followup','report_sha256','analysis_sha256')})
    assert client.post(path,json=dict(data,report_sha256='old')).status_code==409
    created=client.post(path,json=data)
    assert created.is_success,created.text
    new=created.json()['id']
    assert new!=job and client.post(path,json=data).json()['id']==new
    with store.db() as db:
        stored=db.execute('SELECT * FROM jobs WHERE id=?',(new,)).fetchone()
        child=json.loads(stored['request'])
        assert json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(job,)).fetchone()[0])==request
    assert child['analysis_parent']['goals']=={'':[goal]}
    assert child['analysis_intent']==message and '旧版原话' not in json.dumps(child,ensure_ascii=False)
    assert child['dataset_roles']==request['dataset_roles']
    submitted=worker.submit_analysis(store,stored,child)
    workspace=worker.execution_workspace(store,stored)
    completed=worker.tasks.execute_task(workspace,submitted['run_id'],defer_retention=True)
    assert completed['status']=='completed',completed
    run=worker.tasks.task_execution_directory(workspace,submitted['run_id'])
    manifest=json.loads((run/'import.json').read_text(encoding='utf8'))
    assert manifest['config']['analysis_parent']['job_id']==job
    assert manifest['config']['analysis_intent_id'].startswith('focus/2:')
    assert message not in json.dumps(manifest,ensure_ascii=False)


def test_saved_findings_tool(client,investigation,fake_model):
    import hashlib
    from perfsage.vnext.result_store import ResultReader,write_result
    from perfsage.workbench.report_query_session import ReportQuerySession
    from perfsage.workbench.report_references import validate_sources
    path=investigation['analysis']
    job=investigation['job']
    store=investigation['store']
    saved=ResultReader(path).read()
    saved['overview']=dict(agent_version_summary=dict(html='<p>可比净差为零</p><p>同次操作丢帧数持平</p>'),
        operation_comparison=dict(rows=[dict(atom_scene_operation='启动',target_count=4,baseline_count=2,
            operation_evidence=dict(summary_html='<p>绘制等待增加</p>'))]))
    write_result(path,saved)
    with store.db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(path.read_bytes()).hexdigest(),job))
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='overview',name='read_analysis',args=dict(job_id=job))]),
             AI(content='',tool_calls=[dict(id='specific',name='read_analysis',args=dict(job_id=job,section='operation',operation_index=1))]),
             AI(content='',tool_calls=[dict(id='unselected',name='read_frame_diagnosis',
                args=dict(observation_id='observation-500',reason='仅核对已有候选'))]),
             AI(content='可比净差为零[1]。绘制等待增加[4]。'),
             AI(content='同次操作丢帧数持平[2]。绘制等待增加[4]。')])
    response=client.post(API+'/chat',json=dict(message='主要问题是什么？',selected_job_id=job))
    events=[json.loads(line) for line in response.text.splitlines()]
    findings=[e for e in events if e.get('phase')=='finding']
    assert len(findings)==2,findings
    assert '同次操作丢帧数持平' in findings[0]['message'] and '绘制等待增加' in findings[1]['message']
    assert all('可比' not in e['message'] for e in findings)
    assert all(job[-8:] in e['title'] for e in findings)
    assert any(e.get('phase')=='waiting_model' for e in events[events.index(findings[0])+1:events.index(findings[1])])
    assert events[-1]['type']=='result',events[-1]
    result=events[-1]['result']
    assert result.get('reply')=='同次操作丢帧数持平[2]。绘制等待增加[4]。',result
    validate_sources(result['sources'])
    session=ReportQuerySession(store,lambda *args:None)
    try:
        for source in result['sources']:
            reread=session.read(job,'核对原文',source['excerpt_id'])
            assert reread['excerpts'][0]['text']==source['text']
    finally:
        session.close()


def test_scope_repair_does_not_fetch_more_evidence(client,investigation,fake_model,monkeypatch):
    from perfsage.workbench.report_query_session import ReportQuerySession
    job=investigation['job']
    def read(self,job_id,question,*args,**kwargs):
        assert kwargs.get('analysis')
        return dict(status='ready',job_id=job_id,sha256='b'*64,excerpts=[
            dict(text='布局影响 2 帧。代表帧 VSync 500',excerpt_id='b'*64+':-2000000000')])
    monkeypatch.setattr(ReportQuerySession,'read',read)
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='results',name='read_analysis',args=dict(job_id=job))]),
             AI(content='VSync 500 是最重帧[1]。'),
             AI(content='布局影响 2 帧，代表帧为 VSync 500[1]。')])
    result=client.post(API+'/chat?stream=false',json=dict(message='有哪些主要问题？',selected_job_id=job)).json()
    assert result.get('reply')=='布局影响 2 帧，代表帧为 VSync 500[1]。',result
    assert len(result['tool_calls'])==1



def test_frame_time_assumptions():
    from perfsage.workbench.agent_chat import _unqualified_frame_time
    assert _unqualified_frame_time('丢 4 帧是四次显示机会被错过，按 100 帧算大概 40 毫秒。')
    assert _unqualified_frame_time('在 60Hz 下，一帧约 16.7ms，3 帧合起来也就 50ms。','丢了3帧，停了多久？')
    assert _unqualified_frame_time('帧不等于秒：在 60Hz 下，一帧约 16.7ms，3 帧合起来也就 50ms。','丢了3帧，停了多久？')
    assert not _unqualified_frame_time('3 帧合起来约 50ms。','固定 60Hz，连续丢了3帧，间隔多长？')
    assert not _unqualified_frame_time('这段视频只有 3 帧，时长 50ms。','这段视频多长？')
    assert not _unqualified_frame_time('如果连续丢 4 帧，按 100 帧算大概 40 毫秒。')
    assert not _unqualified_frame_time('丢 4 帧不等于停了 4 秒。')
    assert not _unqualified_frame_time('丢 4 帧，实测最长停顿为 48 毫秒。')


def test_frame_count_is_not_a_duration(client,fake_model):
    install,AI=fake_model
    corrected='仅凭丢帧条数不能推出停顿时长。只有连续错过 4 次刷新，在 100 Hz 下才约为 40 毫秒。'
    install([AI(content='按 100 Hz 算，丢 4 帧大约 40 毫秒。'),AI(content=corrected)])
    result=client.post(API+'/chat?stream=false',json=dict(message='掉了四帧是停了四秒吗？')).json()
    assert result['reply']==corrected and not result.get('tool_calls')


def test_explicit_length_limit_reuses_correction_budget(client,fake_model):
    install,AI=fake_model
    install([AI(content='这段消息有大量没有必要出现的附加说明。'), AI(content='明天下午方便吗？')])
    response=client.post(API+'/chat?stream=false',json=dict(message='写一条约时间的消息，不超过10个字'))
    assert response.json()['reply']=='明天下午方便吗？'
    assert not response.json().get('tool_calls')


def test_direct_answer_without_prefetch(client,fake_model):
    install,AI=fake_model
    install([AI(content='帧率描述每秒呈现的帧数。')])
    result=client.post(API+'/chat?stream=false',json=dict(message='帧率指什么？')).json()
    assert result==dict(provider='langchain',reply='帧率描述每秒呈现的帧数。')


@pytest.mark.parametrize('stream',[False,True])
def test_saved_frame_handoff(client,investigation,monkeypatch,fake_model,stream):
    from fastapi.responses import StreamingResponse
    job=investigation['job']
    async def response(store,authorize,session,value,stream,dispatch,*,decision):
        assert decision.intent=='saved_trace' and decision.target_job_id==job
        assert value['selected_job_id']==job
        result=dict(provider='codrax',reply='已核验指定帧')
        if not stream:return result
        async def events():
            yield json.dumps(dict(type='result',result=result))+'\n'
        return StreamingResponse(events())
    monkeypatch.setattr('perfsage.workbench.codrax_inquiry.response',response)
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='trace',name='inspect_saved_frame',args={})])])
    reply=client.post(API+'/chat',params=dict(stream=stream),json=dict(message='回到 Trace 核验帧 500',selected_job_id=job))
    result=json.loads(reply.text.splitlines()[-1])['result'] if stream else reply.json()
    assert result==dict(provider='codrax',reply='已核验指定帧')


def test_agent_frame_coordinates_disambiguate_only_with_selected_side(client,investigation,fake_model):
    import hashlib
    from perfsage.vnext.result_store import read_result,write_result
    from perfsage.workbench.report_index import backfill
    job,store,path=(investigation[k] for k in ('job','store','analysis'))
    data=read_result(path)
    frame=data['findings'][0]
    frame['scope']['vsync_id']=87654321
    data['findings'].append(dict(frame,side='baseline',observation_id='another-side'))
    data['sources'].append(dict(data['sources'][0],side='baseline'))
    write_result(path,data)
    with store.db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(path.read_bytes()).hexdigest(),job))
    backfill(store,job)
    install,AI=fake_model
    for side in (None,'target'):
        args=dict(vsync_id=87654321)
        if side:args['side']=side
        install([AI(content='',tool_calls=[dict(id='frame',name='inspect_saved_frame',args=args)])])
        message=f"{job[-8:]} 里{'新版的' if side else ''} 87654321 号，帮我深入查一下"
        response=client.post(API+'/chat?stream=false',json=dict(message=message))
        assert response.status_code==200,response.text
        if not side:
            assert '多条' in response.json()['reply'] and not investigation['record'].exists()
    calls=investigation['record'].read_text('utf-8').splitlines()
    assert len(calls)==1
    handoff=json.loads(json.loads(calls[0])['prompt'].rsplit('\n',1)[1])
    assert handoff['frame']['vsync_id']==87654321 and handoff['frame']['side']=='target'
    assert handoff['frame']['observation_id']==frame['observation_id']


def test_mixed_investigation_must_be_reselected_before_execution(client,investigation,fake_model):
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='first',name='verify_mechanism',args={'mechanism_check':'lock_wait'}),
                                       dict(id='second',name='inspect_saved_frame',args={})]),
             AI(content='没有执行调查，证据不足。')])
    result=client.post(API+'/chat?stream=false',json=dict(message='核验锁竞争',selected_job_id=investigation['job'])).json()
    assert result==dict(provider='langchain',reply='没有执行调查，证据不足。')


@pytest.mark.parametrize('bad_reference',[False,True])
def test_frame_views_reuse_one_scan_without_cli(client,investigation,fake_model,monkeypatch,bad_reference):
    from perfsage.workbench import codrax_inquiry
    case=investigation
    install,AI=fake_model
    args=dict(observation_id='observation-500',reason='报告显示供给不足')
    scans=[]
    original=codrax_inquiry._frame_measurements
    def measure(prepared,clip,*rest,**kwargs):
        scans.append(clip)
        return original(prepared,clip,*rest,**kwargs)
    monkeypatch.setattr(codrax_inquiry,'_frame_measurements',measure)
    install([AI(content='',tool_calls=[dict(id='page',name='read_report',
                args=dict(job_id=case['job'],question='比较候选帧',filters={'after':-1}))]),
             AI(content='',tool_calls=[dict(id='states',name='trace_scheduler',args=args)]),
             AI(content='',tool_calls=[dict(id='calls',name='trace_calls',args=dict(args,state='running')),
                                       dict(id='wake',name='trace_wakeup',args=args)]),
             AI(content='未经核验的归因[999]。' if bad_reference else '该帧调度证据不足[1]。')])
    result=client.post(API+'/chat?stream=false',json=dict(message='选择一帧核实原始 Trace',selected_job_id=case['job'])).json()
    if bad_reference:
        assert '报告选帧 [1]' in result['reply'] and 'VSync 500' in result['reply']
        assert '未经核验的归因' not in result['reply']
    else:
        assert result.get('reply')=='该帧调度证据不足[1]。',result
    assert {c['tool'] for c in result['tool_calls']}=={'read_report','trace_scheduler','trace_calls','trace_wakeup'}
    assert len(scans)==1 and not scans[0].exists() and not case['record'].exists()


def test_single_frame_includes_citable_dependency_scheduling(client,investigation,fake_model):
    import hashlib
    from perfsage.vnext.result_store import read_result,write_result
    from perfsage.workbench.report_index import backfill
    from perfsage.workbench.report_query_session import ReportQuerySession
    job,store,path=(investigation[k] for k in ('job','store','analysis'))
    data=read_result(path)
    frame=data['findings'][0]
    root=dict(status='supported',mechanism='cpu_scheduling_delay',thread_id=456,
              source_id=frame['source_id'],side='target')
    resources=dict(runnable_contention=dict(thread_id=456,status='observed'),
                   summary=dict(runnable_same_cpu_running_ns={'worker (TID 42)':3100000}))
    peer=dict(thread_id=456,thread_name='#pool-109',owner_source='wakeup_edge',root_cause=root,
              intervals=[dict(start_ns=1000000000,end_ns=1008501000)],
              result=dict(thread_id=456,states_ns=dict(running=39000,runnable=8462000),
                          resource_context=dict(resource_measurements=resources)))
    frame['native_frame_explanations'].append(dict(root_cause='ART 锁竞争',lock_group=['art','InternTable lock'],
        blocking_chain=[peer,dict(peer,thread_name='wrong-side',root_cause=dict(root,side='baseline'))]))
    write_result(path,data)
    with store.db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(path.read_bytes()).hexdigest(),job))
    backfill(store,job)
    session=ReportQuerySession(store,lambda *args:None)
    try:
        page=session.read(job,'单帧',filters=dict(vsync_id=500,after=-1))
        assert len(page['frame_candidates'])==1
        anchor,dependency,causes=page['excerpts']
        assert '已有调度供给记录' in causes['text']
        assert session.read(job,'引用',causes['excerpt_id'])['excerpts'][0]['text']==causes['text']
        assert json.loads(anchor['text'])['thread_id']==123
        text=dependency['text']
        assert all(s in text for s in ('#pool-109','TID 456','8.462 ms','0.039 ms','唤醒','InternTable','worker (TID 42)','3.1 ms'))
        assert 'wrong-side' not in text
        assert [e['text'] for e in session.read(job,'引用',dependency['excerpt_id'])['excerpts']]==[text]
    finally:
        session.close()
    install,AI=fake_model
    install([AI(content='同核有其他线程[2]，目前原因未知。'),
             AI(content='#pool-109 等 CPU 8.462 ms，同核 worker 运行 3.1 ms[2]。')])
    response=client.post(API+'/chat?stream=false',json=dict(message='doFrame 500的#pool线程CPU调度延迟是什么原因导致的',selected_job_id=job))
    assert response.status_code==200,response.text
    assert response.json()['sources'][0]['text']==text
    assert [c['tool'] for c in response.json()['tool_calls']]==['read_report']
    assert '8.462 ms' in response.json()['reply'] and not investigation['record'].exists()


def test_unadmitted_quick_view_can_recover_by_reading_the_frame(client,investigation,fake_model,monkeypatch):
    from perfsage.workbench.frame_trace_queries import TraceScope
    install,AI=fake_model
    received=[]
    query=TraceScope.query
    async def observe(*args,**kwargs):
        result=await query(*args,**kwargs)
        received.append(result)
        return result
    monkeypatch.setattr(TraceScope,'query',observe)
    job=investigation['job']
    args=dict(observation_id='observation-500',reason='核对可运行时间')
    install([AI(content='',tool_calls=[dict(id='early',name='trace_scheduler',args=args)]),
             AI(content='',tool_calls=[dict(id='read',name='read_report',args=dict(job_id=job,
                question='核对候选',filters=dict(observation_id='observation-500')))]),
             AI(content='',tool_calls=[dict(id='retry',name='trace_scheduler',args=args)]),
             AI(content='已核对报告帧 [1]。')])
    response=client.post(API+'/chat?stream=false',json=dict(message='这个问题原因是什么',selected_job_id=job))
    assert response.status_code==200,response.text
    denied,measured=received
    assert denied['status']=='not_admitted' and 'scheduler' not in denied
    assert measured['scheduler'] and measured['observation_id']=='observation-500'


def test_conversation_regroups_returned_samples(client,investigation,fake_model):
    install,AI=fake_model
    job=investigation['job']
    install([AI(content='',tool_calls=[dict(id='page',name='read_report',args=dict(job_id=job,
                question='定位窗口',filters=dict(contains='synthetic')))]),
             AI(content='',tool_calls=[dict(id='scan',name='scan_frame_functions',
                args=dict(observation_ids=['observation-500'],functions=['frame_start'],reason='核验点位'))]),
             AI(content='',tool_calls=[dict(id='split',name='summarize_trace_samples',
                args=dict(functions=['frame_start'],group_by=['test_case','observed_calls'],
                          reason='检查同一用例内是否还有差别'))]),
             AI(content='按出现次数核对。{{M3}}\n{{M4}}。')])
    response=client.post(API+'/chat?stream=false',json=dict(message='看看执行差异',selected_job_id=job))
    assert response.status_code==200,response.text
    reply=response.json()['reply']
    assert 'test_case=' in reply and '每窗调用 1 次' in reply and '排他运行，目标可量化 0/1 窗' in reply,reply
    assert '累计墙钟，目标可量化 1/1 窗' in reply and 'ms[1]' in reply,reply
    assert '{{M' not in reply and '。。' not in reply


@pytest.mark.parametrize('regroup',[True,False,'review'])
def test_contrast_review_can_resume_tools_or_narrow_claim(client,investigation,fake_model,monkeypatch,regroup):
    from perfsage.workbench.frame_trace_queries import TraceScope
    install,AI=fake_model
    job=investigation['job']
    async def scan(*args,**kwargs):
        rows=[dict(evidence=dict(observation_id=f'w{i}',side='target',thread_id=91,source_id='s',
                  start_ns=i*100,end_ns=(i+1)*100,function='probe',observed_calls=count,
                  complete=True,summed_clipped_wall_ns=20,exclusive_running_ns=10))
              for i,count in enumerate([1,1,2])]
        return dict(anchors={f'w{i}':'observation-500' for i in range(3)},
                    groups=[dict(platform='aosp',application='synthetic',test_case='case',operation='work',
                                 measurements=dict(results=rows))])
    monkeypatch.setattr(TraceScope,'query',scan)
    turns=[AI(content='',tool_calls=[dict(id='page',name='read_report',
               args=dict(job_id=job,question='选取样本',filters=dict(observation_id='observation-500')))]),
           AI(content='',tool_calls=[dict(id='scan',name='scan_frame_functions',
               args=dict(scope_ids=['S1'],functions=['probe'],reason='比较变化'))]),
           AI(content='所有条件都一样[1]。')]
    if regroup:
        turns.append(AI(content='',tool_calls=[dict(id='again',name='summarize_trace_samples',
                        args=dict(group_by='observed_calls',reason='检查条件是否影响差异'))]))
    if regroup=='review':
        turns.append(AI(content='这些实测表明一个条件更慢。{{M7}}'))
    turns.append(AI(content='这些样本不足以排除其他条件的影响[1]。'))
    install(turns)
    result=client.post(API+'/chat?stream=false',json=dict(message='什么情况下更慢',selected_job_id=job)).json()
    assert result.get('reply')=='这些样本不足以排除其他条件的影响[1]。',result
    assert [t['tool'] for t in result['tool_calls']]==['read_report','scan_frame_functions']+(
        ['summarize_trace_samples'] if regroup else [])


@pytest.mark.parametrize('reverse',[True,False])
def test_conversation_coalesces_scans_and_reads_only_missing_points(client,investigation,fake_model,monkeypatch,reverse):
    from perfsage import native_unit
    original=native_unit.execute
    requests=[]
    def track(request,**kwargs):
        if windows:=request.get('operation_resource_windows'):
            requests.append(windows[0]['frames'])
        return original(request,**kwargs)
    monkeypatch.setattr(native_unit,'execute',track)
    install,AI=fake_model
    job=investigation['job']
    selected=dict(scope_ids=['S1'],reason='核实调度和点位')
    calls=[dict(id='states',name='scan_frame_states',args=selected),
           dict(id='points',name='scan_frame_functions',args=dict(selected,functions=['frame_start']))]
    install([AI(content='',tool_calls=[dict(id='page',name='read_report',args=dict(job_id=job,
                question='定位应用窗口',filters=dict(observation_id='observation-500')))]),
             AI(content='',tool_calls=calls[::-1] if reverse else calls),
             AI(content='',tool_calls=[dict(id='repeat',name='scan_frame_states',args=selected),
                dict(id='extend',name='scan_frame_functions',args=dict(selected,functions=['frame_start','another']))]),
             AI(content='仅覆盖已选窗口[1]。')])
    reply=client.post(API+'/chat?stream=false',json=dict(message='核实窗口',selected_job_id=job))
    assert reply.status_code==200,reply.text
    assert len(requests)==2,requests
    assert requests[0][0]['scheduler_only']==1 and requests[0][1]['scan_functions']==['frame_start']
    assert len(requests[1])==1 and requests[1][0]['scan_functions']==['another']


def test_conversation_uses_operation_trace_tools(client,investigation,fake_model,monkeypatch):
    from perfsage import native_unit
    from perfsage.workbench import frame_trace_queries
    original=frame_trace_queries.query_windows
    receipts={}
    async def observe(*args):
        result=await original(*args)
        receipts[args[6]]=result
        return result
    monkeypatch.setattr(frame_trace_queries,'query_windows',observe)
    native=native_unit.execute
    requests=[]
    def execute(request,**kwargs):
        if request.get('operation_resource_windows'):
            requests.append(request)
        return native(request,**kwargs)
    monkeypatch.setattr(native_unit,'execute',execute)
    install,AI=fake_model
    job=investigation['job']
    selected=dict(observation_ids=['observation-500'],reason='核实应用窗口内的实际执行情况')
    install([AI(content='',tool_calls=[dict(id='page',name='read_report',args=dict(job_id=job,
                question='定位应用窗口',filters=dict(contains='synthetic',after=-1)))]),
             AI(content='',tool_calls=[dict(id='states',name='scan_frame_states',args=selected)]),
             AI(content='',tool_calls=[dict(id='point',name='scan_frame_functions',args=dict(selected,functions=['frame_start'])),
                                       dict(id='resource',name='inspect_frame_window',args=dict(selected,family='system_cpu'))]),
             AI(content='原报告帧 [1]。Trace 补查仅覆盖该窗口。')])
    reply=client.post(API+'/chat?stream=false',json=dict(message='看看 synthetic 的执行情况',selected_job_id=job))
    assert reply.status_code==200,reply.text
    assert len(requests)==3,reply.text
    frames=[query['operation_resource_windows'][0]['frames'][0] for query in requests]
    assert all((f['thread_id'],f['start_ns'],f['end_ns'])==(123,1000000000,1040000000) for f in frames)
    assert any(f.get('scan_functions')==['frame_start'] for f in frames)
    assert any(f.get('scheduler_only') for f in frames)
    assert any(f.get('runnable_detail') for f in frames)
    assert 'path' not in json.dumps(receipts)
    page=receipts['scan_frame_functions']['groups'][0]['measurements']
    assert page['results'][0]['evidence']['summed_clipped_wall_ns']==40000000
    details=receipts['inspect_frame_window']['groups'][0]['measurements'][0]
    assert details['window']['evidence']['window_ns']==40000000
    assert not investigation['record'].exists()


def test_scan_retains_separate_candidate_scopes_and_sides(client,service,investigation,fake_model,monkeypatch):
    import hashlib
    from test_agent_trace_sources import admitted_trace
    from perfsage.vnext.result_store import ResultReader,write_result
    from perfsage.workbench import frame_trace_queries
    from perfsage.workbench.report_index import backfill

    job,store,path=(investigation[k] for k in ('job','store','analysis'))
    raw=investigation['trace'].read_bytes().replace(b'frame_start',b'other_marker')
    _,baseline,trace,_=admitted_trace(service,raw)
    data=ResultReader(path).read()
    data['sources'].append(dict(source_id='source-b',side='baseline',path=str(trace),
                                sha256=hashlib.sha256(raw).hexdigest()))
    first=data['findings'][0]
    first['scope']['operation']='show_list'
    data['findings'].append(dict(first,observation_id='another',side='baseline',source_id='source-b'))
    write_result(path,data)
    with store.db(write=True) as db:
        request=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(job,)).fetchone()[0])
        request['dataset_ids'].append(baseline['id'])
        request['frame_platform_by_side']=dict(target='harmony',baseline='guest')
        db.execute('UPDATE jobs SET request=? WHERE id=?',(json.dumps(request),job))
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(path.read_bytes()).hexdigest(),job))
    backfill(store,job)
    original=frame_trace_queries.query_windows
    calls=[]
    async def observe(*args):
        result=await original(*args)
        calls.append(result)
        return result
    monkeypatch.setattr(frame_trace_queries,'query_windows',observe)
    install,AI=fake_model
    def read(side):
        return dict(id=side,name='read_report',args=dict(job_id=job,question='查看列表',
                    filters=dict(after=-1,contains='show_list',side=side)))
    def scan(*ids):
        return dict(id=ids[-1],name='scan_frame_functions',
                    args=dict(observation_ids=list(ids),functions=['frame_start'],reason='核验事件出现情况'))
    install([AI(content='',tool_calls=[read('target')]),
             AI(content='',tool_calls=[scan('observation-500','another')]),
             AI(content='',tool_calls=[read('baseline')]),
             AI(content='',tool_calls=[scan('observation-500','another')]),
             AI(content='两个窗口分别核验，无法确认对应关系。[1][2]')])
    response=client.post(API+'/chat?stream=false',json=dict(message='核验展开列表的事件',selected_job_id=job))
    assert response.status_code==200,response.text
    assert len(calls)==1,response.text
    assert not calls[0]['gaps']
    groups=calls[0]['groups']
    assert [(g['side'],g['platform']) for g in groups]==[('target','harmony'),('baseline','guest')]
    results=[g['measurements']['results'][0] for g in groups]
    assert results[0]['evidence']['observed_calls']==1
    assert results[1].get('evidence',results[1])['source_id']=='source-b'
    assert not results[1].get('evidence',{}).get('observed_calls')
    assert not investigation['record'].exists()


def test_agent_selects_scope_resolves_embedded_peer_and_follows_evidence(client,service,investigation,fake_model,monkeypatch):
    import hashlib
    from test_agent_trace_sources import admitted_trace
    from perfsage.vnext.result_store import ResultReader,write_result
    from perfsage.workbench.report_index import backfill
    from perfsage.workbench import frame_trace_queries
    from perfsage.vnext import operation_summary_tools, operation_series

    job,store,path=(investigation[k] for k in ('job','store','analysis'))
    raw=investigation['trace'].read_bytes().replace(b'frame_start',b'other_event')
    _,baseline,trace,_=admitted_trace(service,raw)
    data=ResultReader(path).read()
    data['sources'].append(dict(source_id='b',side='baseline',path=str(trace),sha256=hashlib.sha256(raw).hexdigest()))
    row=data['findings'][0]
    row['scope'].update(operation_name='expand',test_case_execution_id='run',platform='aosp')
    peer=dict(observation_id='normal',source_id='b',thread_id=123,vsync_id=230,frame_status='normal',
              start_ns=1000000000,end_ns=1040000000,scope=dict(row['scope'],vsync_id=230))
    row['frame_card']=dict(frame_key=row['observation_id'],app_name='synthetic',atom_scene_operation='expand',
        target=dict(vsync_id=500,observation_id=row['observation_id']),baseline=peer,
        baseline_match=dict(matched=True,reason='已确认'))
    write_result(path,data)
    with store.db(write=True) as db:
        request=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(job,)).fetchone()[0])
        request['dataset_ids'].append(baseline['id'])
        db.execute('UPDATE jobs SET request=? WHERE id=?',(json.dumps(request),job))
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(path.read_bytes()).hexdigest(),job))
    backfill(store,job)
    observed={}
    query=frame_trace_queries.query_windows
    async def capture(*args,**kwargs):
        result=await query(*args,**kwargs)
        if args[6]=='inspect_frame_window':
            observed.setdefault('windows',[]).append(result['groups'][0])
        observed[args[6]]=result
        return result
    monkeypatch.setattr(frame_trace_queries,'query_windows',capture)
    factory=operation_summary_tools.evidence_tools
    def shared(*args,**kwargs):
        observed['shared']=True
        return factory(*args,**kwargs)
    monkeypatch.setattr(operation_summary_tools,'evidence_tools',shared)
    # The short fixture has raw slices but no native vsync catalogue. Supply an extra normal
    # frame there, keeping the actual series, resource measurement and downstream lookup.
    def catalogue(inputs,app,ranges,catalogues,check):
        for key in ranges:
            catalogues[key]=dict(scan_complete=True,sequences=[dict(thread_id=123,
                frames=[[500,1000000000,1010000000,1,0,0,1],[501,1010000000,1030000000,0,0,0,1]])])
    monkeypatch.setattr(operation_series,'load_frame_catalogues',catalogue)
    def measure(inputs,app,by_source,check):
        windows={q['id']:dict(frames=[dict(points={'frame_start':dict(scan_complete=True,
                 observed_calls=int(q['start_ns']==1010000000),exclusive_running_ns=1000000)})])
                 for q in by_source['source-inquiry']}
        return {'source-inquiry':windows},{'source-inquiry':{}}
    monkeypatch.setattr(operation_series,'_measure_windows',measure)
    install,AI=fake_model
    def call(name,**args):
        return AI(content='',tool_calls=[dict(id=name,name=name,args=args)])
    install([call('read_report',job_id=job,question='展开',filters=dict(after=-1,contains='expand')),
             call('read_frame_match',scope_ids=['S1']),
             call('scan_difference_scope',scope_ids=['S1'],include_matched=True,functions=['frame_start'],reason='核实业务点位'),
             call('summarize_trace_samples',group_by='test_case',functions=['frame_start'],reason='核实同用例的完整窗口'),
             call('inspect_frame_window',observation_ids=['observation-500/baseline'],family='system_cpu',reason='核对调度覆盖'),
             call('scan_operation_issues',scope_ids=['S1'],include_matched=True,reason='对照已观测的基线区间'),
             call('compare_frame_series',scope_ids=['S1'],functions=['frame_start'],reason='查看相邻正常帧'),
             call('inspect_frame_window',observation_ids=['series/target/run/None/source-inquiry/123/1010000000/1030000000'],
                  family='memory',reason='追查新发现窗口的资源覆盖'),
             AI(content='目标窗口 [1]。Trace 补查仅覆盖选中样本。\n{{M4}}')])
    reply=client.post(API+'/chat?stream=false',json=dict(message='展开阶段有什么差异',selected_job_id=job))
    assert reply.status_code==200,reply.text
    assert observed.get('shared'),reply.text
    assert len(reply.json()['tool_calls'])==8
    assert 'test_case=' in reply.json()['reply'] and '累计墙钟' in reply.json()['reply'],reply.text
    assert '_scan_rows' not in observed['scan_difference_scope']['groups'][0]['measurements']
    baseline,example=observed['windows']
    assert baseline['side']=='baseline' and baseline['measurements'][0]['window']['evidence']['source_id']=='b'
    scan=observed['scan_difference_scope']['groups'][0]['measurements']['sides']
    assert scan['target']['frames'][0]['observed_calls']==1
    assert scan['baseline']['frames'][0]['vsync']==230
    assert observed['scan_difference_scope']['groups'][0]['confirmed_pairs']=={'observation-500/baseline':'observation-500'}
    assert observed['scan_operation_issues']['groups'][0]['measurements'].get('results') is not None
    series=observed['compare_frame_series']['groups'][0]['measurements']['results'][0]['evidence']
    assert series['examples'][0]['vsync']==501
    detail=example['measurements'][0]['window']['evidence']
    assert detail['source_id']=='source-inquiry' and detail['vsync']==501 and detail['window_ns']==20000000
    assert not investigation['record'].exists()


def test_frame_scope_honors_review_and_never_promotes_references(investigation,monkeypatch):
    import hashlib
    from perfsage.vnext.result_store import ResultReader,write_result
    from perfsage.workbench.report_index import backfill
    from perfsage.workbench.report_query_session import ReportQuerySession
    from perfsage.workbench.frame_trace_queries import TraceScope
    job,store,path=(investigation[k] for k in ('job','store','analysis'))
    data=ResultReader(path).read()
    row=data['findings'][0]
    records=[]
    for key,match in [('ref',dict(reference_only=True)),('weak',dict(matched=True,reason='兜底')),
                      ('withdrawn',dict(matched=True)),('none',dict(matched=False))]:
        card=dict(frame_key=key,app_name='synthetic',target=dict(vsync_id=500),
                  baseline=dict(vsync_id=500,observation_id='base'),baseline_match=match)
        records.append(dict(row,observation_id=key,frame_card=card))
    data['findings']=records
    data['overview']=dict(operation_comparison=dict(rows=[dict(app_name='synthetic',agent_analysis=dict(
        frame_comparisons=[dict(method='standard_request',target_frame=dict(observation_id='withdrawn'),
            matching_review=dict(target_observation_id='withdrawn',decision='no_correspondence'))]))]))
    write_result(path,data)
    with store.db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(path.read_bytes()).hexdigest(),job))
    backfill(store,job)
    grants=[]
    session=ReportQuerySession(store,lambda project,capability:grants.append(capability),job)
    try:
        scope=TraceScope()
        page=session.read(job,'比较候选',filters=dict(after=-1))
        scope.admit(page)
        selection=scope.select(session,job,'比较候选',[],[page['scope_id']],True)
        assert {i:f['match']['grade'] for i,f in selection['frames'].items()}=={
            'ref':'reference_only','weak':'fallback','withdrawn':'reference_only','none':'unconfirmed'}
        assert not scope.derived and 'raw_trace.read' not in grants
        assert scope.select(session,job,'伪造', ['ref/baseline'],[],False)['status']=='not_admitted'
    finally:
        session.close()

    from perfsage.vnext.result_store import ResultReadBudgetExceeded
    session=ReportQuerySession(store,lambda *args:None,job)
    try:
        scope=TraceScope()
        scope.admit(session.read(job,'比较候选',filters=dict(after=-1)))
        read=ResultReader.read
        def no_overview(reader,fields,*args,**kwargs):
            if fields==('overview',):
                raise ResultReadBudgetExceeded('复核超出预算')
            return read(reader,fields,*args,**kwargs)
        monkeypatch.setattr(ResultReader,'read',no_overview)
        selected=scope.select(session,job,'读取独立窗口',['withdrawn'],[],True)
        assert selected['status']=='ready' and list(selected['frames'])==['withdrawn']
        assert selected['frames']['withdrawn']['match']['grade']=='unconfirmed'
        assert not scope.derived
    finally:
        session.close()


def test_trace_scope_recovers_only_exact_legacy_shared_keys(service,investigation,tmp_path,client,fake_model):
    import hashlib
    from perfsage.vnext.result_store import ResultReader,write_result
    from perfsage.workbench.codrax_inquiry import authorize_frame
    from perfsage.workbench.frame_trace_queries import TraceScope
    from perfsage.workbench.inputs import prepare_dataset
    from perfsage.workbench.report_index import backfill
    from perfsage.workbench.report_query_session import ReportQuerySession
    from perfsage.workbench.shared_directories import configure
    from perfsage.workbench.contracts import WorkbenchError
    _,browser,headers,project,_=service
    job,store,path=(investigation[k] for k in ('job','store','analysis'))
    mount=tmp_path/'hitrace'
    mount.mkdir()
    trace=mount/'original.ftrace'
    trace.write_bytes(investigation['trace'].read_bytes())
    configure(store,[dict(id='lab',label='Lab',path=str(mount))])
    response=browser.post(API+'/projects/'+project['id']+'/datasets',headers=headers,
        json=dict(sources=[dict(root_id='mounted-lab',relative_path='.',kind='trace',side='target')]))
    assert response.status_code==202,response.text
    dataset=response.json()['id']
    manifest=prepare_dataset(store,dataset)
    assert manifest['entries'],manifest['errors']
    entry=manifest['entries'][0]
    key=entry['file_identity']['key']
    data=ResultReader(path).read()
    row=data['findings'][0]
    row['scope']['platform']='aosp'
    data['sources']=[]
    data['findings']=[]
    for name,stored_path in [('same',trace),('different',mount/'other.ftrace')]:
        data['sources'].append(dict(source_id=name,side='target',path=str(stored_path),sha256=key,
            test_case_execution_id='round1',application_platform_detection=dict(
                android_runtime_observed=True,android_application_environment='guest')))
        data['findings'].append(dict(row,observation_id=name,source_id=name,
            scope=dict(row['scope'],vsync_id=500 if name=='same' else 501)))
    write_result(path,data)
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET dataset_id=?,request=? WHERE id=?',
                   (dataset,json.dumps(dict(dataset_ids=[dataset],frame_platform='auto',profile_id=investigation['profile'])),job))
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(path.read_bytes()).hexdigest(),job))
        saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job,)).fetchone())
    backfill(store,job)
    grants=[]
    def authorize(project,capability):
        grants.append(capability)
    session=ReportQuerySession(store,authorize,job)
    try:
        scope=TraceScope()
        scope.admit(session.read(job,'候选',filters=dict(after=-1)))
        frames=scope.select(session,job,'来源',[],['S1'],False)['frames']
        assert 'raw_trace.read' not in grants
        assert frames['same']['platform']=='guest' and frames['same']['execution']=='round1'
        assert frames['same']['source_sha256'] is None
        source=authorize_frame(store,authorize,saved,frames['same'],lambda:False)['source']
        assert source['asset_id']==entry['asset_id'] and 'raw_trace.read' in grants
        with pytest.raises(WorkbenchError) as error:
            authorize_frame(store,authorize,saved,frames['different'],lambda:False)
        assert error.value.code=='source_changed'
    finally:
        session.close()
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='trace',name='inspect_saved_frame',args=dict(vsync_id=500))])])
    response=client.post(API+'/chat?stream=false',json=dict(
        message=f'请深入分析报告 {job[-8:]}，帧号 500'))
    assert response.status_code==200 and investigation['record'].exists(),response.text
    call=json.loads(investigation['record'].read_text('utf-8').splitlines()[0])
    handoff=json.loads(call['prompt'].rsplit('\n',1)[1])
    assert handoff['trace']['identity']==source['source_identity']
    assert handoff['trace']['frame_platform']=='guest'
    assert handoff['frame']['observation_id']=='same'


def test_cause_candidate_pages_keep_each_frame_and_its_evidence(investigation):
    import hashlib
    from perfsage.vnext.result_store import ResultReader,write_result
    from perfsage.workbench.report_index import backfill
    from perfsage.workbench.report_query_session import ReportQuerySession
    job,store,path=(investigation[k] for k in ('job','store','analysis'))
    data=ResultReader(path).read()
    frame=data['findings'][0]
    data['findings']=[dict(frame,observation_id=f'sample-{i}',scope=dict(frame['scope'],vsync_id=i))
                      for i in range(15)]
    write_result(path,data)
    with store.db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(path.read_bytes()).hexdigest(),job))
    backfill(store,job)
    query=ReportQuerySession(store,lambda *args:None,job)
    try:
        previous=query.read(job,'供给不足',filters=dict(cause='供给不足'))
        assert previous['frame_selection']['method']=='max_saved_cause_impact'
        first=query.read(job,'供给不足',filters=dict(cause='供给不足',after=-1))
        rest=query.read(job,'继续',filters=dict(cause='供给不足',after=first['next_after']))
        assert first['truncated'] and not rest['truncated']
        assert len(first['excerpts'])==24 and len(rest['excerpts'])==6
        assert [f['observation_id'] for page in (first,rest) for f in page['frame_candidates']]==[
            f'sample-{i}' for i in range(15)]
    finally:
        query.close()


def test_cancel_window_scan_releases_reader(monkeypatch):
    import asyncio
    import time
    from threading import Event
    from perfsage.workbench import frame_trace_queries
    started,finished=Event(),Event()
    class Dispatcher:
        async def prepare(self,callback,deadline,check_session,cancelled):
            return await asyncio.to_thread(callback)
    def prepare(store,authorize,job,frame,cancelled,*,batch_sources):
        started.set()
        while not cancelled():
            time.sleep(.01)
        finished.set()
        raise asyncio.TimeoutError
    monkeypatch.setattr(frame_trace_queries,'authorize_frame',prepare)
    async def run():
        task=asyncio.create_task(frame_trace_queries.query_windows(None,None,None,Dispatcher(),{},
            [dict(observation_id='sample',frame={})],'scan_frame_states',{}, {},time.monotonic()+15))
        assert await asyncio.to_thread(started.wait,10)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert finished.is_set()
    asyncio.run(run())


def test_report_gap_uses_one_native_window_for_multiple_questions(client,request,fake_model,monkeypatch):
    import test_codrax_inquiry
    from perfsage.workbench import frame_trace_queries
    original=test_codrax_inquiry.admitted_trace
    def with_events(service,content):
        content=('# tracer: nop\n'
            'demo-123 (123) [000] .... 0.990000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=demo next_pid=123 next_prio=120\n'
            'demo-123 (123) [000] .... 1.000000: tracing_mark_write: B|123|Choreographer#doFrame 500\n'
            'demo-123 (123) [000] .... 1.002000: sched_switch: prev_comm=demo prev_pid=123 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n'
            'timer-44 (44) [000] .... 1.030000: sched_wakeup: comm=demo pid=123 prio=120 target_cpu=000\n'
            'idle-0 (0) [000] .... 1.035000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=demo next_pid=123 next_prio=120\n'
            'demo-123 (123) [000] .... 1.040000: tracing_mark_write: E\n'
            'demo-123 (123) [000] .... 1.050000: sched_switch: prev_comm=demo prev_pid=123 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n')
        return original(service,content.encode())
    monkeypatch.setattr(test_codrax_inquiry,'admitted_trace',with_events)
    case=request.getfixturevalue('investigation')
    with case['store'].db(write=True) as db:
        db.execute("UPDATE jobs SET status='running' WHERE id=?",(case['job'],))
    exports=[]
    results=[]
    export=frame_trace_queries._export_trace
    query=frame_trace_queries.query_frame
    async def capture_export(prepared,target,*args,**kwargs):
        exports.append(target)
        return await export(prepared,target,*args,**kwargs)
    async def capture_query(*args,**kwargs):
        result=await query(*args,**kwargs)
        results.append(result)
        return result
    monkeypatch.setattr(frame_trace_queries,'_export_trace',capture_export)
    monkeypatch.setattr(frame_trace_queries,'query_frame',capture_query)
    install,AI=fake_model
    selection=dict(observation_id='observation-500',reason='报告未给出唤醒者和调用耗时')
    install([AI(content='',tool_calls=[dict(id='frame',name='read_report',
                args=dict(job_id=case['job'],question='帧号 500',filters={'vsync_id':500,'after':-1}))]),
             AI(content='',tool_calls=[dict(id='window',name='trace_frame_context',args=dict(selection,call_name='doFrame'))]),
             AI(content='',tool_calls=[dict(id='other',name='trace_frame_context',args=dict(selection,call_name='not-in-clip'))]),
             AI(content='报告帧 500[1]。Trace 补查发现直接唤醒线程为 timer（TID 44）。')])
    response=client.post(API+'/chat?stream=false',json=dict(message='帧 500 等谁唤醒，doFrame 执行多久？',selected_job_id=case['job']))
    assert response.status_code==200,response.text
    assert len(exports)==1 and not exports[0].exists() and not case['record'].exists()
    result,missing=results
    assert result['window']==dict(side='target',platform='aosp',vsync_id=500,thread_id=123,start_ns=1000000000,end_ns=1040000000)
    assert '44' in result['detail']['waiting'] and result['matched_names']==1
    assert result['calls'][0]['running_ns']==7000000 and result['calls'][0]['sleep_ns']==28000000
    assert missing['matched_names']==0 and not missing['calls']
    assert str(case['trace']) not in str(results)


def test_saved_diagnosis_tool_never_opens_trace(client,investigation,fake_model,monkeypatch):
    case=investigation
    install,AI=fake_model
    seen=[]
    def saved(store,job,frame,cancelled):
        seen.append(frame['observation_id'])
        return '已发布的诊断正文'
    monkeypatch.setattr('perfsage.workbench.codrax_inquiry._published_diagnosis',saved)
    monkeypatch.setattr('perfsage.workbench.agent_trace_sources.trace_grants',
                        lambda *a,**kw:pytest.fail('report-only tool requested raw data'))
    install([AI(content='',tool_calls=[dict(id='page',name='read_report',
                args=dict(job_id=case['job'],question='帧',filters={'after':-1}))]),
             AI(content='',tool_calls=[dict(id='saved',name='read_frame_diagnosis',
                args=dict(observation_id='observation-500',reason='查看已发布结论'))]),
             AI(content='读取已发布诊断[1]。')])
    result=client.post(API+'/chat?stream=false',json=dict(message='只读已发布诊断',selected_job_id=case['job'])).json()
    assert result.get('reply')=='读取已发布诊断[1]。',result
    assert seen==['observation-500'] and not case['record'].exists()


def test_explicit_report_replaces_previous_context(client,reports,fake_model):
    _,_,_,_,a,b,_=reports
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='report',name='read_report',args=dict(job_id=b,question='绘制'))]),
             AI(content='ShaderCompile 35ms[1]。')])
    result=client.post(API+'/chat?stream=false',json=dict(message='改看 '+b+' 的绘制问题',selected_job_id=a,
                       inquiry_context=dict(job_ids=[a],question='布局'))).json()
    assert result['inquiry_context']['job_ids']==[b]
    assert [c['tool'] for c in result['tool_calls']]==['read_report']
    assert 'ShaderCompile' in result['sources'][0]['text']


@pytest.mark.parametrize('action',['prepare','edit'])
def test_focus_from_original_message_reaches_confirmation_only(client,fake_model,action):
    install,AI=fake_model
    focus='核实首次滑动的布局耗时变化'
    install([AI(content='',tool_calls=[dict(id='draft',name='prepare_analysis',
             args=dict(draft_action=action,analysis_intent=focus))])])
    message=('修改当前分析草案，' if action=='edit' else '新建双版本丢帧分析，')+focus
    response=client.post(API+'/chat?stream=false',json=dict(message=message,has_analysis_draft=action=='edit'))
    result=response.json()
    assert result.get('execution')=='confirm',result
    assert result['plan']['parameters']['analysis_intent']==focus


def test_draft_actions_require_existing_form(client,fake_model):
    install,AI=fake_model
    for has_draft in (False,True):
        install([AI(content='',tool_calls=[dict(id='draft',name='prepare_analysis',args=dict(draft_action='submit'))])])
        result=client.post(API+'/chat?stream=false',json=dict(message='提交当前草案',has_analysis_draft=has_draft)).json()
        if has_draft:
            assert result['execution']=='confirm' and result['plan']['operation']=='submit'
        else:
            assert result['error_code']=='invalid_agent_query'


def test_recent_jobs_progress_and_statistics_share_one_turn(client,investigation,fake_model):
    job=investigation['job']
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='jobs',name='list_jobs',args=dict(status='completed'))]),
             AI(content='',tool_calls=[dict(id='current',name='get_job',args=dict(job_id=job)),
                 dict(id='chart',name='query_statistics',args=dict(job_id=job,group='operation'))]),
             AI(content='任务已完成，目标侧共一条记录[1]。'),
             AI(content='任务已完成，目标侧共一条记录。')])
    response=client.post(API+'/chat',json=dict(message='最近完成的任务进度如何？按操作统计丢帧数量。'))
    events=[json.loads(line) for line in response.text.splitlines()]
    assert events[-1]['type']=='result',events[-1]
    result=events[-1]['result']
    assert result['reply']=='任务已完成，目标侧共一条记录。'
    assert 'plan' not in result and 'sources' not in result
    assert result['report_job_id']==job and result['inquiry_context']['job_ids']==[job]
    assert {c['tool'] for c in result['tool_calls']}=={'list_jobs','get_job','query_statistics'}
    actual=client.get(f'{API}/jobs/{job}/statistics?group=operation').json()
    assert result['statistics']==[actual]
    assert actual['observation_count']==1
    findings=[e for e in events if e.get('phase')=='finding']
    assert len(findings)==1 and '目标' in findings[0]['message'] and '1 条' in findings[0]['message']


def test_stage_findings_preserve_scope_and_unknowns():
    from perfsage.workbench.agent_chat import _stage_findings
    data=dict(query=dict(metric='impact_ms'),group_label='主要根因',metric_label='影响时长',unit='ms',
              rows=[dict(side='target',name='绘制',count=3,impact_known_count=2,impact_ms=10),
                    dict(side='baseline',name='绘制',count=1,impact_known_count=0,impact_ms=0)])
    [(_,text,ref)]=list(_stage_findings('query_statistics',data))
    assert ref is None
    assert text=='目标 · 绘制 10 ms（已量化 2/3 条），基线 · 绘制 未量化'
    assert not list(_stage_findings('read_analysis',dict(status='unavailable')))
    assert not list(_stage_findings('read_frame_diagnosis',dict(answer='未选帧')))
    assert not list(_stage_findings('list_resources',[]))
    assert list(_stage_findings('trace_scheduler',dict(report_frame_reference=1,scheduler='VSync 99 调度覆盖不足')))==[
        ('Trace 调度实测','VSync 99 调度覆盖不足',None)]


def test_operation_ranking_citations_survive_followup(client,investigation,fake_model):
    from perfsage.workbench.report_references import validate_context,validate_sources
    job=investigation['job']
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='rank',name='regressed_operations',args=dict(job_id=job))]),
             AI(content='未提供操作对比[1]。')])
    response=client.post(API+'/chat?stream=false',json=dict(message='劣化操作有哪些？',selected_job_id=job)).json()
    source,=validate_sources(response['sources'])
    context=validate_context(response['inquiry_context'])
    assert '未提供' in source['text']
    install([AI(content='',tool_calls=[dict(id='again',name='read_report',
                args=dict(job_id=job,question='原文',excerpt_id=source['excerpt_id']))]),
             AI(content='未提供目标与基线的操作对比[1]。')])
    follow=client.post(API+'/chat?stream=false',json=dict(message='再看一下[1]',selected_job_id=job,inquiry_context=context))
    assert follow.json()['sources']==[source],follow.text


@pytest.mark.parametrize('case',['rewrite','shortened','customer','stale','different','off_topic'])
def test_rewrite_rechecks_only_selected_citations(client,reports,fake_model,monkeypatch,case):
    from perfsage.workbench.report_query_session import ReportQuerySession
    _,_,_,_,a,b,_=reports
    seen=[]
    def read(self,job_id,question,excerpt_id='',filters=None,**kwargs):
        seen.append((job_id,excerpt_id))
        if case=='stale':return dict(status='stale_reference',job_id=job_id,excerpts=[])
        return dict(status='ready',job_id=job_id,sha256='a'*64,
                    excerpts=[dict(text='布局影响 16 帧',excerpt_id=excerpt_id)])
    monkeypatch.setattr(ReportQuerySession,'read',read)
    install,AI=fake_model
    context=dict(job_ids=[a],question='看一下报告',references=[
        dict(reference=n,job_id=a,excerpt_id='a'*64+':'+str(n)) for n in (2,7)])
    rewrite='先查布局，影响 16 帧[7]。'
    if case=='customer':
        rewrite='有些画面显示得慢了些，建议先排查页面显示过程[7]。'
        install([AI(content='UI组件构建耗时上升，建议研发排查[7]。'),AI(content=rewrite)])
    elif case=='shortened':
        install([AI(content='本次建议首先排查布局，此外还有很多不必要的说明。'),AI(content=rewrite)])
    else:
        install([AI(content='三点半，糖分补给站' if case=='off_topic' else rewrite),
                 AI(content='目前无法确认，需要核对原报告。')])
    body=dict(message='给我取个群名' if case=='off_topic' else '改成一句话',
              history=[dict(role='user',content='看一下报告'),dict(role='assistant',content='布局 16 帧[7]，绘制 2 帧[2]。')],
              selected_job_id=b if case=='different' else a,inquiry_context=context)
    if case=='shortened':body['message']='改成一句话，最多20个字'
    if case=='customer':body['message']='写一条给客户的话，最多40字'
    result=client.post(API+'/chat?stream=false',json=body).json()
    if case=='different':
        assert not seen and not result.get('sources')
        return
    assert seen==([] if case=='off_topic' else [(a,'a'*64+':7')])
    if case in ('rewrite','shortened','customer'):
        assert result['reply']==rewrite and result['sources'][0]['reference']==7
        assert result['inquiry_context']['references']==context['references'][1:]
        assert [c['tool'] for c in result['tool_calls']]==['read_report']
    elif case=='stale':
        assert not result.get('sources') and '无法确认' in result['reply']
    else:
        assert result['reply']=='三点半，糖分补给站' and not result.get('sources')


def test_statistics_stay_in_selected_report(client,investigation,fake_model):
    job=investigation['job']
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='wrong',name='query_statistics',
        args=dict(job_id='job-'+'a'*32,group='cause'))])])
    result=client.post(API+'/chat?stream=false',json=dict(message='仅统计当前报告',selected_job_id=job))
    assert result.json()['error_code']=='invalid_agent_query',result.text


def test_startup_saved_medians_and_missing_data(client,service,fake_model):
    job=publish_startup(service,saved_startup_result(),indexed=True)[0]['id']
    install,AI=fake_model
    query=dict(group='startup_cohort',metric='complete_ms',side='all')
    install([AI(content='',tool_calls=[dict(id='chart',name='query_statistics',args=dict(job_id=job,**query))]),
             AI(content='目标侧未观测，基线中位数 200ms。')])
    result=client.post(API+'/chat?stream=false',json=dict(message='统计启动完成耗时',selected_job_id=job)).json()
    chart,=result['statistics']
    assert chart==client.get(f'{API}/jobs/{job}/statistics',params=query).json()
    assert chart['total'] is None
    assert {row['side']:row['complete_ms'] for row in chart['rows']}=={'target':None,'baseline':200}


@pytest.mark.parametrize('verb,action',[('重新分析','rerun'),('取消','cancel')])
def test_job_mutation_is_only_a_confirmable_plan(client,investigation,fake_model,verb,action):
    job=investigation['job']
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='prepare',name='prepare_task',args={})])])
    def jobs():
        with investigation['store'].db() as db:
            return [tuple(row) for row in db.execute('SELECT id,status,cancel_requested FROM jobs ORDER BY id')]
    before=jobs()
    result=client.post(API+'/chat?stream=false',json=dict(message=verb+'任务 '+job,selected_job_id=job)).json()
    assert result['execution']=='confirm',result
    assert result['plan']['action']==action and result['plan']['job_id']==job
    assert jobs()==before
