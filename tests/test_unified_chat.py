import json

import pytest

from perfsage.workbench.chat_router import route
from test_workbench_app import service
from test_agent_chat import MODEL,fake_model
from test_inquiry_lightweight import client


@pytest.mark.parametrize('message,selected,expected',[
    ('f2f59d29的主要问题是什么',None,'inquiry'),
    ('解释报告中的CPU耗时','job-a','inquiry'),
    ('进一步分析脏节点刷新及布局 的问题','job-a','inquiry'),
    ('深度分析 vsync ID 2858','job-a','inquiry'),
    ('进一步调查',None,'inquiry'),
    ('用MCP分析已上传的Trace',None,'inquiry'),
    ('用MCP深入分析“重跑.sys”报告中的布局根因',None,'inquiry'),
    ('不用MCP，只根据报告分析','job-a','inquiry'),
    ('查看正在运行的任务','job-a','platform'),
    ('新建分析','job-a','platform'),
    ('重新分析这个任务','job-a','platform'),
    ('打开报告','job-a','platform'),
    ('统计报告中的丢帧数量','job-a','platform'),
    ('这是个什么平台',None,'platform'),
    ('这是个什么平台','job-a','platform'),
    ('你是谁','job-a','platform'),
])
def test_route_reuses_intents_without_model_classification(message,selected,expected):
    assert route(message,[],selected,[],{},inquiry_available=True)==expected


def test_investigation_unavailable_never_becomes_task_submission():
    assert route('用perf MCP深入分析布局',[],None,[],{},inquiry_available=False)=='inquiry'
    assert route('解释报告',[],None,[],{},inquiry_available=False)=='platform'
    assert route('继续',[],None,['old-upload'],{},inquiry_available=True)=='platform'


@pytest.mark.parametrize('stream',[False,True])
def test_attached_trace_investigation_is_read_only_even_with_an_open_report(service,monkeypatch,stream):
    from test_report_followups import publish
    app,browser,headers,project=client(service)
    job,_=publish(app.state.store,project,'d','<p>与本轮附件无关的旧报告。</p>')
    ids=[]
    for name,side in [('baseline.systrace','target'),('target.systrace','baseline'),('other.systrace','target')]:
        uploaded=browser.post(f'/api/workbench/v1/projects/{project["id"]}/uploads',params=dict(name=name,side=side),
                              headers=headers,content=f'# synthetic {name}\n'.encode())
        assert uploaded.status_code<300,uploaded.text
        ids.append(uploaded.json()['id'])
    def forbidden(*args,**kwargs):pytest.fail('an explicit attachment pair reached intent classification')
    monkeypatch.setattr('perfsage.workbench.chat_intent.classify',forbidden)
    seen=[]
    focused=[]
    callback_count=1
    baseline_unavailable=False
    detector_supported=False
    def read(store,authorize,dataset,side,configuration,mode,cancelled,*,anchor=None,inspect_wait=False):
        from perfsage.vnext.configuration import load_configuration
        assert configuration['budgets']==load_configuration()['budgets']
        if anchor:
            assert not detector_supported
            focused.append((dataset['id'],anchor['thread_id'],anchor['start_ns'],anchor['end_ns']))
            result=dict(name=dataset['files'][0],operation_state_slices=[
                dict(name='GC: Wait For Completion Alloc',sleep_ns=19_000_000,blocked_ns=0)])
            if inspect_wait:
                result['operation_longest_observed_wait']=dict(waker_tid=80,waker_name='worker',
                                                               start_ns=1_000_000,end_ns=19_000_000)
            return result
        seen.append((dataset['id'],side,mode))
        if mode=='radar':
            assert configuration['jank_detection']['mode']=='jank_event_sync'
            return dict(name=dataset['files'][0],side=side,radar={},radar_frames=0)
        if baseline_unavailable and side=='baseline':
            return dict(name=dataset['files'][0],side=side,unavailable='没有可用 Trace 证据。')
        duration=44_000_000 if side=='target' else 33_000_000
        blocked=40_900_000 if side=='target' else 29_900_000
        result=dict(name=dataset['files'][0],side=side,trace_format='text_ftrace',callback_count=callback_count,callbacks=[dict(
            callback=dict(name='Choreographer#doFrame 901',layer='android',start_ns=0,end_ns=duration,thread_id=25),
            scheduler=dict(covered_ns=duration,running_ns=duration-blocked,runnable_ns=0,sleep_ns=blocked,blocked_ns=0),
            waits=[dict(holder_site='Holder.run()',wait_site='Main.refresh()',blocked_ns=blocked)])])
        if detector_supported:
            name='GC: Wait For Completion Alloc' if side=='target' else 'transact[android.app.IActivityManager:13]'
            groups=[dict(platform='aosp',state='waiting',count=1 if side=='target' else 2,
                         representative=dict(thread_id=25,start_ns=0,end_ns=duration,operation_state_slices=[
                             dict(name=name,sleep_ns=20_000_000,blocked_ns=0,running_ns=0)]))]
            if side=='target':
                groups.append(dict(platform='aosp',state='running',count=1,
                                   representative=dict(thread_id=25,start_ns=0,end_ns=duration,operation_state_slices=[
                                       dict(name='measure',sleep_ns=0,blocked_ns=0,running_ns=19_000_000)])))
            result['detector_evidence']=dict(mode='frame_duration',metric_count=3,window_count=3,
                unmeasured_window_count=1,groups=groups)
        return result
    monkeypatch.setattr('perfsage.workbench.trace_overview._read',read)
    with app.state.store.db(write=True) as db:
        db.executemany("UPDATE datasets SET status='ready' WHERE id=?",[(identity,) for identity in ids])
        before=db.execute('SELECT count(*) FROM jobs').fetchone()[0]
    url=f'/api/workbench/v1/chat?stream={str(stream).lower()}'
    def send(attachments,message='这两个Trace的性能问题差异是什么',**context):
        response=browser.post(url,headers=headers,json=dict(message=message,selected_job_id=job,
                              attachment_ids=attachments,**context))
        assert response.status_code==200,response.text
        if not stream:return response.json()
        events=list(map(json.loads,response.text.splitlines()))
        for call in events[-1]['result'].get('tool_calls',[]):
            assert dict(type='tool_call',call=call) in events
        return events[-1]['result']
    result=send(ids[:2]);reply=result['reply']
    assert result['provider']=='codrax'
    assert all(part in reply for part in ('目标 `target.systrace`','基线 `baseline.systrace`','更慢 11 ms','40.9 ms','29.9 ms'))
    assert seen==[(ids[1],'target','auto'),(ids[0],'baseline','auto')]
    assert [call['tool'] for call in result['tool_calls']]==['目标 · 故障预分析','基线 · 故障预分析']
    callback_count=4
    separate=send(ids[:2])['reply']
    assert separate.count('最长回调已测部分中')==2
    assert all(part in separate for part in ('等待位置 `Main.refresh()`','两侧总结','都以睡眠或不可中断等待为主','未对齐同一操作'))
    assert '更慢 11 ms' not in separate
    assert 'GC: Wait For Completion Alloc' in separate
    assert focused==[(ids[1],25,0,44_000_000),(ids[0],25,0,33_000_000)]
    baseline_unavailable=True
    partial=send(ids[:2])
    from perfsage.workbench.agent_tool_calls import validate_tool_calls
    assert [call['status'] for call in validate_tool_calls(partial['tool_calls'])]==['succeeded','failed','succeeded']
    assert '目标 `target.systrace`' in partial['reply'] and '最长回调已测部分中' in partial['reply']
    assert '至少一侧没有可用回调' in partial['reply']
    strict=send(ids[:2],'只按雷达对比这两份 Trace')['reply']
    assert strict.count('未发现雷达标记')==2 and '锁竞争' not in strict
    assert seen[-2:]==[(ids[1],'target','radar'),(ids[0],'baseline','radar')]
    assert '未发现雷达标记' in send(ids[:1],'按雷达分析')['reply']
    constrained=send(ids[:1],'只按雷达分析这份 Trace 第 3～5 秒')['plan']
    assert constrained['action']=='chat' and '严格雷达只支持本轮完整 Trace' in constrained['reply']
    assert seen[-1]==(ids[0],'target','radar')
    assert send(ids)['plan']['action']=='chat'
    assert '3 份文件' in send(ids)['plan']['reply']
    baseline_unavailable=False
    assert 'GC: Wait For Completion Alloc' in send(ids[:2])['reply']
    wake_question='这两个Trace的性能问题差异是什么，核对基线侧谁唤醒'
    root_question='这两个Trace的性能问题差异是什么，追查基线侧等待链'
    assert 'TID 80' in send(ids[:2],wake_question)['reply']
    with app.state.store.db(write=True) as db:
        profile=db.execute('SELECT id,config FROM profiles LIMIT 1').fetchone()
        config=json.loads(profile['config'])
        config['codrax']['enabled']=True
        db.execute('UPDATE profiles SET config=? WHERE id=?',(json.dumps(config),profile['id']))
    assert 'TID 80' in send(ids[:2],wake_question,profile_id=profile['id'])['reply']

    async def deep(store,authorize,session,value,stream,dispatcher,**kwargs):
        assert value['attachment_ids']==[ids[0]]
        assert kwargs['trace_anchor']['thread_id']==25
        assert kwargs['trace_anchor']['end_ns']==33_000_000
        assert kwargs['investigation_question']==root_question
        async def events():
            yield dict(type='result',result=dict(reply='已核对基线唤醒事件。'))
        return events()
    monkeypatch.setattr('perfsage.workbench.codrax_inquiry.response',deep)
    result=send(ids[:2],root_question,profile_id=profile['id'])
    assert '已核对基线唤醒事件' in result['reply']
    detector_supported=True
    result=send(ids[:2],profile_id=profile['id'])
    assert '检出 3 条故障记录' in result['reply'] and '调度覆盖不完整' in result['reply']
    answer,_,details=result['reply'].partition('帧长预分析')
    assert answer.startswith('**性能差异**') and '等待集中在不同调用中' in answer
    sleep_row=next(line for line in answer.splitlines() if line.startswith('| 睡眠'))
    assert 'GC: Wait For Completion Alloc' in sleep_row and 'transact[android.app.IActivityManager:13]' in sleep_row
    assert '| 线程执行 | 1 个窗口。代表窗内 `measure` 19 ms | 已测窗口中未观察到这一类 |' in answer
    assert '2/3 个窗口' in answer and 'Trace 时间' in details
    assert len(result['tool_calls'])==2
    with app.state.store.db() as db:
        assert db.execute('SELECT count(*) FROM jobs').fetchone()[0]==before


@pytest.mark.parametrize('message',['分析这两个文件','不要比较这两个Trace','解释已有报告里这两个Trace的性能差异'])
def test_explicit_attachment_pair_does_not_override_other_requests(message):
    from perfsage.workbench.assistant_intents import personal_trace_intent
    assert personal_trace_intent(message) is None


@pytest.mark.parametrize('negative', ['不重跑分析或创建任务', '无需重新分析或提交任务',
    '不再重跑，也不创建任务', '无须新建或重跑任务', '不必重新分析'])
def test_report_question_with_negated_actions_is_read_only(negative):
    from perfsage.workbench.assistant_intents import explicit_request
    message = '只根据已有报告回答任务job-' + 'd' * 32 + '的线程号和时间窗，' + negative + '。'
    assert not explicit_request(message)
    assert route(message, [], None, [], {}, inquiry_available=True) == 'inquiry'


@pytest.mark.parametrize('message', ['重跑这个任务', '新建分析任务', '不要再跑这个任务', '别再跑了'])
def test_explicit_controls_keep_original_intent_admission(message):
    from perfsage.workbench.assistant_intents import explicit_request
    assert explicit_request(message)


def test_negated_report_request_never_reaches_mutating_planner(service, monkeypatch):
    from test_report_followups import publish
    app, browser, headers, project = client(service)
    job, _ = publish(app.state.store, project, 'd', '<p>保存的窗口与线程说明。</p>')
    seen = []
    async def reply(config, model, message, history, mode, handlers, check, **kwargs):
        seen.append(mode)
        yield dict(type='result', result=dict(provider='langchain', reply='本轮仅查询已有报告，未执行任务操作。'))
    monkeypatch.setattr('perfsage.workbench.agent_chat.reply', reply)
    monkeypatch.setattr('perfsage.workbench.assistant.plan', lambda *a, **k: pytest.fail('read-only question reached task planner'))
    with app.state.store.db() as db:
        before = [tuple(row) for row in db.execute('SELECT * FROM jobs')]
    response = browser.post('/api/workbench/v1/chat?stream=false', headers=headers,
        json=dict(message='只根据已有报告回答：任务 ' + job + ' 的线程号与时间窗是什么？不重跑分析或创建任务。'))
    assert response.status_code == 200, response.text
    assert seen == ['inquiry']
    with app.state.store.db() as db:
        assert before == [tuple(row) for row in db.execute('SELECT * FROM jobs')]


@pytest.mark.parametrize('stream',[False,True])
@pytest.mark.parametrize('selected',[False,True])
def test_identity_in_unified_chat_is_one_final_answer_without_model_or_mcp(service,monkeypatch,stream,selected):
    from test_report_followups import publish
    from perfsage.workbench.dialogue_disclosure import PUBLIC_IDENTITY,PUBLIC_REPLY
    app,browser,headers,project=client(service)
    def forbidden(*args,**kwargs):pytest.fail('identity started model, report graph or MCP')
    monkeypatch.setattr('perfsage.workbench.assistant._plan',forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_chat.load_dependencies',forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_process.reply',forbidden)
    value=dict(message='你是谁',history=[dict(role='user',content='平台的内部架构是什么'),
        dict(role='assistant',content=PUBLIC_REPLY)])
    if selected:
        job,_=publish(app.state.store,project,'d','<p>布局问题，Running 8ms。</p>')
        value.update(selected_job_id=job,inquiry_context=dict(job_ids=[job],question='布局问题',references=[]))
    response=browser.post('/api/workbench/v1/chat?stream='+str(stream).lower(),headers=headers,json=value)
    assert response.status_code==200,response.text
    events=[json.loads(line) for line in response.text.splitlines()] if stream else []
    assert not any(e['type'] in ('text','tool_call') for e in events)
    assert not stream or sum(e['type']=='result' for e in events)==1
    result=next(e['result'] for e in events if e['type']=='result') if stream else response.json()
    assert result['source']=='builtin' and result['plan']==dict(action='chat',reply=PUBLIC_IDENTITY)


@pytest.mark.parametrize('stream',[False,True])
def test_unified_platform_request_reuses_planner_and_bounded_history(service,monkeypatch,stream):
    app,browser,headers,_=client(service)
    profile=browser.get('/api/workbench/v1/profiles').json()['items'][0]['id'];seen=[]
    def plan(config,message,**kwargs):
        seen.append(kwargs)
        return dict(plan=dict(action='jobs'),execution='auto')
    monkeypatch.setattr('perfsage.workbench.assistant.plan',plan)
    history=[dict(role='user' if i%2==0 else 'assistant',content='x'*5000) for i in range(12)]
    response=browser.post('/api/workbench/v1/chat?stream='+str(stream).lower(),headers=headers,
        json=dict(message='查看正在运行的任务',history=history,profile_id=profile))
    assert response.status_code==200,response.text
    result=([json.loads(line) for line in response.text.splitlines() if json.loads(line)['type']=='result'][0]['result']
            if stream else response.json())
    assert result['plan']['action']=='jobs'
    assert len(seen[0]['history'])==6 and all(len(row['content'])==4096 for row in seen[0]['history'])
    with app.state.store.db() as db:assert db.execute('select count(*) from jobs').fetchone()[0]==0


@pytest.mark.parametrize('stream',[False,True])
def test_unified_inquiry_reuses_existing_handler_and_history(service,monkeypatch,stream):
    from test_report_followups import publish
    app,browser,headers,project=client(service);seen=[]
    job,_=publish(app.state.store,project,'c','<p>已保存布局证据。</p>')
    async def reply(config,model,message,history,mode,handlers,check,**kwargs):
        seen.append(dict(config=config,history=history,mode=mode))
        yield dict(type='result',result=dict(provider='langchain',reply='原报告证据不足，尚未知。'))
    monkeypatch.setattr('perfsage.workbench.agent_chat.reply',reply)
    def forbidden(*a,**k):pytest.fail('ordinary inquiry started isolated worker')
    monkeypatch.setattr('perfsage.workbench.agent_process.reply',forbidden)
    history=[dict(role='user' if i%2==0 else 'assistant',content='报告内容') for i in range(12)]
    response=browser.post('/api/workbench/v1/chat?stream='+str(stream).lower(),headers=headers,
        json=dict(message='解释报告中的布局问题',history=history,selected_job_id=job))
    assert response.status_code==200,response.text
    assert len(seen)==1 and seen[0]['history']==history and seen[0]['mode']=='inquiry'
    assert seen[0]['config']['mcp_servers']=={}


def test_unified_endpoint_rejects_client_routing_override(service):
    app,browser,headers,_=client(service)
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,
        json=dict(message='进一步分析布局',mode='task'))
    assert response.status_code==422


def test_unified_deep_request_does_not_fall_back_when_inquiry_unavailable(service,monkeypatch):
    app,browser,headers,_=client(service)
    monkeypatch.setattr('perfsage.workbench.agent_chat.available',lambda:False)
    def forbidden(*a,**k):pytest.fail('MCP request fell back to task planner')
    monkeypatch.setattr('perfsage.workbench.assistant.plan',forbidden)
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,json=dict(message='用perf MCP深入分析布局根因'))
    assert response.status_code==503


def test_old_attachments_do_not_start_mcp_for_report_question(service,monkeypatch):
    from test_report_followups import publish
    app,browser,headers,project=client(service);seen=[]
    job,_=publish(app.state.store,project,'c','<p>已保存布局证据。</p>')
    def context(store,selected=None,attachments=None,message='',**kwargs):
        seen.append(attachments)
        return dict(jobs=[],datasets=[],attachments=[],roots=[],selected_job_id=selected)
    monkeypatch.setattr('perfsage.workbench.assistant_actions.resource_context',context)
    def forbidden(*a,**k):pytest.fail('old attachments started MCP or isolated worker')
    monkeypatch.setattr('perfsage.workbench.agent_process.reply',forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_trace_sources.trace_grants',forbidden)
    async def reply(config,model,message,history,mode,handlers,check,**kwargs):
        assert config['mcp_servers']=={}
        await handlers['list_resources']()
        yield dict(type='result',result=dict(provider='langchain',reply='报告证据不足，未知。'))
    monkeypatch.setattr('perfsage.workbench.agent_chat.reply',reply)
    attachments=['old-'+str(i) for i in range(10)]
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,
        json=dict(message='解释报告中的布局问题',attachment_ids=attachments,selected_job_id=job,
            history=[dict(role='user',content='用MCP深入分析')]))
    assert response.status_code==200,response.text
    assert seen and all(value==[] for value in seen)
