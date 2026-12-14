import asyncio
import copy
import hashlib
import json

import psutil
import pytest
from fastapi.testclient import TestClient

from perfsage.vnext.result_store import read_result,write_result
from perfsage.workbench import codrax_inquiry
from perfsage.workbench.app import create_app
from perfsage.workbench.chat_intent import Decision
from perfsage.workbench.inquiry_log import InquiryLog
from perfsage.workbench.report_index import backfill
from test_agent_chat import MODEL,fake_model
from test_codrax_inquiry import behavior,investigation
from test_workbench_app import service


API='/api/workbench/v1'


def test_mechanism_samples_only_authorized_saved_frames(investigation):
    from perfsage.workbench.report_query_session import ReportQuerySession
    case=investigation
    result=read_result(case['analysis'])
    first=result['findings'][0]
    other=dict(result['sources'][0],source_id='unavailable',sha256='7'*64)
    result['sources'].append(other)
    for i in range(1,7):
        row=copy.deepcopy(first)
        row.update(observation_id=f'candidate-{i}',result=dict(thread_name='LockContention' if i>=5 else 'UI'))
        row['end_ns']+=10_000_000 if i<=2 else 90_000_000
        if i in (3,4):row['result']['thread_name']='Mutex' if i==3 else 'Mutex Mutex Mutex'
        if i==5:
            row['source_id']=other['source_id']
        result['findings'].append(row)
    write_result(case['analysis'],result)
    with case['store'].db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(case['analysis'].read_bytes()).hexdigest(),case['job']))
    backfill(case['store'],case['job'])
    query=ReportQuerySession(case['store'],lambda *args:None)
    try:
        for terms,basis,ids in [
                ('LockContention','indexed_terms',['candidate-6']),
                ('AbsentMarker','exploratory',[first['observation_id'],'candidate-1','candidate-2'])]:
            page=query.read(case['job'],terms,filters=dict(sample_terms=terms,after=-1))
            assert page['sample_basis']==basis and page['next_after'] is None
            assert [row['observation_id'] for row in page['frame_candidates']]==ids
            if basis=='exploratory':
                assert page['exploratory_frame']==dict(observation_id='candidate-1',duration_ns=50_000_000)
            else:
                assert 'exploratory_frame' not in page
        empty=query.read(case['job'],'AbsentMarker',filters=dict(sample_terms='AbsentMarker',after=-1,side='baseline'))
        assert empty['frame_candidates']==[] and 'exploratory_frame' not in empty
        window=query.read(case['job'],'AbsentMarker',filters=dict(sample_terms='AbsentMarker',after=-1,
            source_id=first['source_id'],start_ns=first['start_ns'],end_ns=first['end_ns']))
        assert window['exploratory_frame']['observation_id']==first['observation_id']
        ranked=query.read(case['job'],'Mutex',filters=dict(sample_terms='Mutex',after=-1))
        assert [row['observation_id'] for row in ranked['frame_candidates']]==['candidate-4','candidate-3']
        assert query.bytes_read==0
    finally:
        query.close()


def test_direct_lock_sample_preserves_literal_filters():
    from perfsage.workbench.agent_frame_scope import lock_sample_filters
    assert lock_sample_filters('查目标侧 TID 888 的 [100,900) ns 样本','com.example')==dict(
        side='target',thread_id=888,start_ns=100,end_ns=900,application='com.example')
    assert lock_sample_filters('在基线的 trace 时间轴 5 至 10 ms 抽查一帧',None)==dict(
        side='baseline',start_ns=5_000_000,end_ns=10_000_000)
    assert lock_sample_filters('从启动后第 1 至 3 秒选一帧',None) is None


def test_mechanism_read_report_dispatches_one_exploratory_frame(investigation,fake_model,monkeypatch):
    case=investigation
    app=create_app(case['store'].root,hosts=('testserver',),origins=('http://testserver',),
                   assistant_model=MODEL,agent_chat={'enabled':True})
    client=TestClient(app,cookies=case['client'].cookies)
    message='主线程遇到其他线程持有的锁会阻塞，看看这个机制是否影响当前操作。'
    async def classify(model,message,history,context):
        return Decision('verify_mechanism',message,case['job'])
    monkeypatch.setattr('perfsage.workbench.chat_intent.classify',classify)
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(name='read_report',id='read',
             args=dict(job_id=case['job'],question='LockContention futex'))])])
    response=client.post(API+'/chat?stream=false',headers=case['headers'],json=dict(message=message,selected_job_id=case['job']))
    assert response.status_code==200,response.text
    answer=response.json()
    assert answer['provider']=='codrax',answer
    assert [call['tool'] for call in answer['tool_calls'] if call['tool']=='read_report']==['read_report']
    [record]=case['record'].read_text(encoding='utf8').splitlines()
    prompt=json.loads(record)['prompt']
    handoff=json.loads(prompt.rsplit('\n',1)[1])
    assert handoff['frame']['observation_id']=='observation-500' and handoff['frame']['thread_id']==123
    assert handoff['question']==message and '40.000 ms' in handoff['selection']['reason']
    assert all(word in prompt for word in ('证据支持','证据反驳','证据不足','持锁方','帧影响'))


def test_upgrade_from_version_nine_preserves_accounts(service):
    from perfsage.workbench.storage import Store,SCHEMA_VERSION
    app,_,_,_,_=service
    store=app.state.store
    with store.db(write=True) as db:
        owners=list(db.execute('SELECT id FROM users ORDER BY id'))
        db.execute('DROP TABLE inquiry_methods')
        db.execute('DROP TABLE personal_skills')
        db.execute('PRAGMA user_version=9')
    Store(store.root).initialize()
    with store.db() as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==SCHEMA_VERSION
        assert list(db.execute('SELECT id FROM users ORDER BY id'))==owners
        assert not list(db.execute('SELECT * FROM personal_skills'))


def test_private_skill_crud_and_revision(service):
    app,client,headers,_,_=service
    url=API+'/skills'
    saved=client.post(url,headers=headers,json=dict(name='选帧',body='查看 Runnable')).json()
    path=url+'/'+saved['id']
    outsider=TestClient(app)
    session=outsider.post(API+'/login',headers={'Origin':'http://testserver'},
        json=dict(username='outsider',password='synthetic-password-1234')).json()
    other={'Origin':'http://testserver','X-CSRF-Token':session['csrf']}
    assert outsider.get(url).json()==dict(items=[])
    assert outsider.get(path).status_code==404
    update=dict(name='选帧',body='查看 Running',version=1)
    assert outsider.put(path,headers=other,json=update).status_code==404
    assert outsider.post(API+'/chat',headers=other,json=dict(message='按此分析',skill=dict(id=saved['id'],version=1))).status_code==404
    assert outsider.request('DELETE',path,headers=other,json=dict(version=1)).status_code==409
    assert client.get(path).json()==saved
    assert client.put(path,headers=headers,json=update).json()['version']==2
    assert client.put(path,headers=headers,json=update).status_code==409
    assert client.request('DELETE',path,headers=headers,json=dict(version=2)).status_code==200
    assert client.get(path).status_code==404


def test_generated_skill_remains_unsaved_until_review(service, monkeypatch):
    import httpx
    _,client,headers,_,_=service
    app=create_app(service[0].state.store.root,hosts=('testserver',),origins=('http://testserver',),
                   assistant_model=MODEL)
    browser=TestClient(app,cookies=client.cookies)
    description='选一帧核对主线程调度等待'
    draft=dict(name='调度等待核验',body='先定位帧与线程，再核对调度切换和等待时长。')
    original=httpx.AsyncClient
    calls=[]
    def model(request):
        payload=json.loads(request.content)
        assert 'Skill Creator' in payload['messages'][0]['content']
        calls.append(payload['messages'][-1]['content'])
        result={'question':'只查主线程还是也核对渲染线程？'} if len(calls)==2 else draft
        return httpx.Response(200,json=dict(choices=[dict(message=dict(content=json.dumps(result)))]))
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:original(transport=httpx.MockTransport(model),**kwargs))
    response=browser.post(API+'/skills/draft',headers=headers,json=dict(description=description))
    assert response.status_code==200,response.text
    assert response.json()==draft
    assert calls==[description]
    revision='增加线程范围'
    response=browser.post(API+'/skills/draft',headers=headers,json=dict(description=revision,draft=draft))
    assert response.json()=={'question':'只查主线程还是也核对渲染线程？'}
    assert json.loads(calls[-1])==dict(request=revision,draft=draft)
    assert browser.get(API+'/skills').json()==dict(items=[])


def test_plugin_catalogue_and_enablement_are_scoped_to_account(service,monkeypatch):
    from perfsage.workbench import agent_chat,agent_process
    existing,client,headers,_,_=service
    app=create_app(existing.state.store.root,hosts=('testserver',),origins=('http://testserver',),
        agent_chat=dict(enabled=True,mcp_servers={
            'harmony_perf':dict(command='node',args=['scripts/perf_mcp_stdio.mjs'],read_only=True),
            'trace_tools':dict(name='Trace 工具',url='http://internal.test/mcp',
                               headers_env={'Authorization':'TEST_MCP_TOKEN'},read_only=True),
        }))
    url=API+'/agent/plugins'
    assert TestClient(app).get(url).status_code==401
    browser=TestClient(app,cookies=client.cookies)
    result=browser.get(url)
    assert result.status_code==200,result.text
    assert result.json()==dict(enabled=True,items=[
        dict(name='harmony_perf',display_name='Perf MCP（鸿蒙性能分析）',enabled=True),
        dict(name='trace_tools',display_name='Trace 工具',enabled=True),
    ])
    outsider=TestClient(app)
    outsider.post(API+'/login',headers={'Origin':'http://testserver'},
                  json=dict(username='outsider',password='synthetic-password-1234')).raise_for_status()
    assert browser.put(url+'/trace_tools',headers=headers,json=dict(enabled=False)).json()==dict(name='trace_tools',enabled=False)
    assert browser.get(url).json()['items'][1]['enabled'] is False
    assert outsider.get(url).json()['items'][1]['enabled'] is True
    assert browser.put(url+'/missing',headers=headers,json=dict(enabled=True)).status_code==404
    assert browser.put(url+'/harmony_perf',headers=headers,json=dict(enabled='yes')).status_code==422
    calls=[]
    async def reply(config,*args,**kwargs):
        calls.append(tuple(config['mcp_servers']))
        yield dict(type='result',result=dict(reply='测试回复'))
    monkeypatch.setattr(agent_chat,'available',lambda:True)
    monkeypatch.setattr(agent_process,'reply',reply)
    for enabled in (False,True):
        response=browser.post(API+'/agent/chat?stream=false',headers=headers,json=dict(message='测试插件设置',mode='task'))
        assert response.status_code==200,response.text
        assert calls[-1]==(('harmony_perf','trace_tools') if enabled else ('harmony_perf',))
        if not enabled:
            assert browser.put(url+'/trace_tools',headers=headers,json=dict(enabled=True)).json()==dict(name='trace_tools',enabled=True)


def test_terminal_tail_only_publishes_complete_public_lines(tmp_path):
    path=tmp_path/'process.log'
    tail=InquiryLog(path)
    assert list(tail.read(final=False))==[]
    raw='→ 正在收集证据'.encode()
    path.write_bytes(raw[:-2])
    assert list(tail.read(final=False))==[]
    with path.open('ab') as f:
        f.write(raw[-2:]+b'\n'+('❯ private question\n⋯ private reasoning\n⇢ trace_query token=private\n✓ Evidence collected').encode())
    assert list(tail.read(final=False))==['→ 正在收集证据','⇢ trace_query']
    assert list(tail.read(final=True))==['✓ Evidence collected']
    assert list(tail.read(final=True))==[]


def test_real_process_progress_reaches_stream_before_exit(investigation):
    case=investigation
    behavior(case,'progress-handshake')
    async def run():
        response=await codrax_inquiry.response(case['store'],lambda *args:None,lambda:dict(id='test-user'),
            dict(selected_job_id=case['job'],message='为什么供给不足？'),True,case['app'].state.codrax_dispatch)
        lines=[]
        async for raw in response.body_iterator:
            event=json.loads(raw)
            if event['type']=='investigation_log':
                if not lines:
                    process=json.loads(case['record'].read_text('utf-8').splitlines()[0])
                    assert psutil.pid_exists(process['pid'])
                    case['record'].with_suffix('.ack').touch()
                assert event['endpoint']=='configured-test'
                lines.append(event['message'])
        assert event['type']=='result'
        assert lines==['→ Understanding the request','→ Collecting evidence','✓ Evidence collected']
    asyncio.run(run())


def frame_selection_client(case,monkeypatch,platform,harness=None,frame_limit=1):
    result=read_result(case['analysis'])
    first=result['findings'][0]
    second=copy.deepcopy(first)
    second.update(observation_id='observation-501',thread_id=124,start_ns=1010000000,end_ns=1030000000)
    second['scope']['vsync_id']=501
    for row,running,runnable in [(first,8000000,1000000),(second,1000000,9000000)]:
        row['result']=dict(states_ns=dict(Running=running,Runnable=runnable))
    result['findings'].append(second)
    write_result(case['analysis'],result)
    with case['store'].db(write=True) as db:
        request=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(case['job'],)).fetchone()[0])
        request['frame_platform_by_side']={'target':platform}
        db.execute('UPDATE jobs SET request=? WHERE id=?',(json.dumps(request),case['job']))
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(case['analysis'].read_bytes()).hexdigest(),case['job']))
    backfill(case['store'],case['job'])
    app=create_app(case['store'].root,hosts=('testserver',),origins=('http://testserver',),
                   assistant_model=MODEL,agent_chat={'enabled':True,'report_harness':harness})
    client=TestClient(app,cookies=case['client'].cookies)
    async def classify(model,message,history,context):
        return Decision('select_frame',message,case['job'],frame_limit=frame_limit)
    monkeypatch.setattr('perfsage.workbench.chat_intent.classify',classify)
    return client


@pytest.mark.parametrize('platform',['aosp','guest','harmony'])
@pytest.mark.parametrize('harness',['langchain','deepagents'])
def test_two_investigations_return_to_same_report_agent(investigation,fake_model,monkeypatch,platform,harness):
    if harness=='deepagents':
        pytest.importorskip('deepagents')
    case=investigation
    client=frame_selection_client(case,monkeypatch,platform,harness,frame_limit=2)
    install,AI=fake_model
    model=install([])
    from langchain_core.outputs import ChatGeneration,ChatResult
    value=dict(selected_job_id=case['job'],message='选出两帧分别核验调度问题并比较')
    def compare(self,messages,stop=None,run_manager=None,**kwargs):
        results=[json.loads(m.content) for m in messages if m.type=='tool']
        if not results:
            call=dict(name='read_report',id='read',args=dict(job_id=case['job'],question='比较帧',filters={'after':-1}))
        else:
            candidates=[row['observation_id'] for row in results[0]['frame_candidates']]
            windows={row['observation_id']:row['window_ms'] for row in results[0]['frame_candidates']}
            assert windows=={'observation-500':40,'observation-501':20}
            shares={row['observation_id']:row['percent_of_full_window'] for row in results[0]['frame_candidates']}
            assert shares=={'observation-500':{'Running':20,'Runnable':2.5},
                            'observation-501':{'Running':5,'Runnable':45}}
            for index,data in enumerate(results[1:]):
                assert data['source']=='工作台单帧核验'
                assert 'CPU' in data['answer'] and data['observation_id']==candidates[index]
            if len(results)==3:
                return ChatResult(generations=[ChatGeneration(message=AI(content='已核验两帧，原因仍未知[1]。'))])
            target=candidates[len(results)-1]
            call=dict(name='investigate_frame',id=target,args=dict(observation_id=target,question='核实调度',reason='对比两帧'))
        return ChatResult(generations=[ChatGeneration(message=AI(content='',tool_calls=[call]))])
    monkeypatch.setattr(type(model),'_generate',compare)
    response=client.post(API+'/chat?stream=false',headers=case['headers'],json=value)
    assert response.status_code==200,response.text
    answer=response.json()
    assert answer['reply']=='已核验两帧，原因仍未知[1]。'
    assert [row['tool'] for row in answer['tool_calls']]==['read_report','investigate_frame','investigate_frame']
    records=[json.loads(json.loads(line)['prompt'].rsplit('\n',1)[1]) for line in case['record'].read_text('utf-8').splitlines()]
    assert {r['frame']['observation_id'] for r in records}=={'observation-500','observation-501'}
    assert all(r['trace']['frame_platform']==platform for r in records)


def test_single_frame_request_prevents_second_dispatch(investigation,fake_model,monkeypatch):
    case=investigation
    client=frame_selection_client(case,monkeypatch,'aosp','langchain')
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(name='read_report',id='read',
                args=dict(job_id=case['job'],question='比较帧',filters={'after':-1}))]),
             *[AI(content='',tool_calls=[dict(name='investigate_frame',id=str(frame),
                args=dict(observation_id=f'observation-{frame}',question='核实调度',reason='按时长选取'))])
               for frame in (500,501)]])
    response=client.post(API+'/chat',headers=case['headers'],
                         json=dict(selected_job_id=case['job'],message='选择一帧调查调度问题'))
    events=[json.loads(line) for line in response.text.splitlines()]
    assert events[-1]['error_code']=='frame_selection_ambiguous',events[-1]
    assert not any(event['type']=='result' for event in events)
    assert len(case['record'].read_text('utf-8').splitlines())==1


@pytest.mark.parametrize('metric,frame,platform',[('Running','observation-500','aosp'),
    ('Runnable','observation-501','harmony'),('Running','observation-500','guest')])
def test_skill_or_prompt_selects_verified_frame_and_dispatches(investigation,fake_model,monkeypatch,metric,frame,platform):
    case=investigation
    client=frame_selection_client(case,monkeypatch,platform)
    question='查找 '+metric+' 最长的一帧并调查原因'
    value=dict(selected_job_id=case['job'],message=question)
    if metric=='Runnable':
        skill=client.post(API+'/skills',headers=case['headers'],json=dict(name='调度等待',body=question)).json()
        value.update(message='按所选方法调查',skill=dict(id=skill['id'],version=skill['version']))
    install,AI=fake_model
    model=install([])
    from langchain_core.outputs import ChatGeneration,ChatResult
    def choose(self,messages,stop=None,run_manager=None,**kwargs):
        # The deterministic model double sees the actual graph input. Its choice
        # depends only on the supplied method and the measurements in the report.
        metric_name='Runnable' if 'Runnable' in messages[-1].content else 'Running'
        indexed=messages[0].content.split('不猜测结论：\n',1)[1]
        report=json.JSONDecoder().raw_decode(indexed)[0]
        rows=[json.loads(row['text']) for row in report['excerpts']]
        winner=max(rows,key=lambda row:row['saved_thread']['states_ns'][metric_name])
        call=dict(name='request_frame_investigation',id='choose',args=dict(observation_id=winner['observation_id'],
                  question='取证 '+metric_name,reason=metric_name+' 保存时长最大'))
        return ChatResult(generations=[ChatGeneration(message=AI(content='',tool_calls=[call]))])
    monkeypatch.setattr(type(model),'_generate',choose)
    response=client.post(API+'/chat?stream=false',headers=case['headers'],json=value)
    assert response.status_code==200,response.text
    answer=response.json()
    assert answer['provider']=='codrax' and frame in answer['reply']
    receipt=json.loads(case['record'].read_text('utf-8'))
    handoff=json.loads(receipt['prompt'].rsplit('\n',1)[1])
    assert handoff['frame']['observation_id']==frame
    assert handoff['frame']['thread_id']==(123 if metric=='Running' else 124)
    assert handoff['trace']['frame_platform']==platform
    assert handoff['selection']['question']=='取证 '+metric
    assert handoff['question']=='取证 '+metric and handoff['user_request']==value['message']
    if platform=='aosp':
        # Bypass the deterministic model above and submit a non-existent frame
        # through a real LangChain tool call. The CLI must not run again.
        bad_model=install([AI(content='',tool_calls=[dict(name='request_frame_investigation',id='unknown',
            args=dict(observation_id='observation-other',question='检查窗口',reason='未知帧'))])])
        from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
        monkeypatch.setattr(type(bad_model),'_generate',FakeMessagesListChatModel._generate)
        rejected=client.post(API+'/chat?stream=false',headers=case['headers'],json=value)
        assert rejected.json()['error_code']=='frame_selection_incomplete',rejected.text
        assert len(case['record'].read_text('utf-8').splitlines())==1
    if metric=='Runnable':
        method_id=answer['inquiry_context']['method_id']
        assert handoff['analysis_method']['skill']['body']==question
        assert client.request('DELETE',API+'/skills/'+skill['id'],headers=case['headers'],json=dict(version=1)).status_code==200
        async def followup(model,message,history,context):
            return Decision('saved_trace',message,case['job'])
        monkeypatch.setattr('perfsage.workbench.chat_intent.classify',followup)
        continued=client.post(API+'/chat?stream=false',headers=case['headers'],json=dict(message='继续调查刚才的帧',
            selected_job_id=case['job'],inquiry_context=answer['inquiry_context']))
        assert continued.json()['inquiry_context']['method_id']==method_id,continued.text
        last=json.loads(case['record'].read_text('utf-8').splitlines()[-1])
        assert json.loads(last['prompt'].rsplit('\n',1)[1])['analysis_method']==handoff['analysis_method']
