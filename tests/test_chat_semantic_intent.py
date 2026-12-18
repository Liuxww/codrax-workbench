"""Structured model interpretation is authoritative; rules cannot reclassify it."""
import asyncio
import json

import httpx
import pytest

from perfsage.workbench import chat_intent
from perfsage.workbench.chat_intent import Decision, classify as real_classify
from perfsage.workbench.contracts import WorkbenchError
from test_codrax_inquiry import investigation
from test_inquiry_lightweight import client
from test_workbench_app import service

MODEL = dict(enabled=True, timeout_seconds=2,
    endpoints=[dict(url='https://model.invalid/v1/chat/completions', model='test', api_key='synthetic')])


@pytest.mark.parametrize('message,focus,create,expected', [
    ('看一下 demo.trace 的安卓启动分析进度',None,False,'job'),
    ('把 demo.trace 改为安卓启动分析',None,False,'chat'),
    ('用 demo.trace 做安卓启动分析，并删除该数据','用 demo.trace 做安卓启动分析',True,'chat'),
    ('只分析指定原子操作：登录，对 demo.trace 做安卓启动分析','对 demo.trace 做安卓启动分析',True,'chat'),
    ('别解释旧报告，只分析指定原子操作：登录，对 demo.trace 做安卓启动分析','对 demo.trace 做安卓启动分析',True,'chat'),
    ('用 demo.trace 做安卓启动分析，然后列出所有任务',None,True,'chat'),
    ('用 demo.trace 做安卓启动分析',None,True,'submit_analysis'),
    ('用 demo.trace 做鸿蒙启动分析',None,True,'submit_analysis'),
    ('用 demo.trace 做卓易通启动分析',None,True,'submit_analysis'),
])
def test_creation_admission_keeps_original_business_controls(message,focus,create,expected):
    from perfsage.workbench.assistant import plan
    job='job-'+'c'*32
    dataset=dict(id='dataset-'+'a'*32,files=['demo.trace'])
    ctx=dict(current_message=message,datasets=[dataset],attachments=[dataset],jobs=[dict(id=job,trace_names=['demo.trace'])],
             semantic_intent=dict(intent='operation',create_analysis=create))
    result=plan({},focus or message,context=ctx)
    assert result['plan']['action']==expected
    if expected=='job':assert result['plan']['job_id']==job
    if expected=='submit_analysis':
        assert result['execution']=='auto'
        platform='harmony' if '鸿蒙' in message else 'guest' if '卓易通' in message else 'aosp'
        assert result['plan']['parameters']['frame_platform']==platform


def test_draft_actions_require_current_draft_and_only_literal_submission_runs():
    from perfsage.workbench.assistant import plan
    for action,focus,mode in [('edit','把平台改为卓易通','review'),('submit','按这个提交','auto'),
                              ('submit','不要提交','review'),('discard','舍弃草案','review')]:
        value=dict(response('operation',focus),draft_action=action)
        packet=dict(message=focus,allowed_job_ids=[],history=[])
        with pytest.raises(ValueError):chat_intent.validate(value,packet)
        assert chat_intent.validate(value,dict(packet,has_analysis_draft=True)).draft_action==action
        result=plan({},focus,context=dict(semantic_intent=value))
        assert result['plan']['action']=='analysis_draft' and result['execution']==mode
        if action=='edit':assert result['plan']['parameters']==dict(frame_platform='guest')


def test_same_source_progress_needs_one_job_and_cross_platform_edit_preserves_sides():
    from perfsage.workbench.assistant import plan
    ctx=dict(jobs=[dict(id='job-'+c*32,trace_names=['demo.trace']) for c in 'ab'],
             semantic_intent=dict(intent='operation',create_analysis=False))
    result=plan({},'看一下 demo.trace 的分析进度',context=ctx)
    assert result['plan']['action']=='jobs' and result['plan']['query']=='demo.trace'
    ctx['semantic_intent']['draft_action']='edit'
    result=plan({},'改成卓易通对比安卓的丢帧分析',context=ctx)
    assert result['execution']=='review'
    assert result['plan']['parameters']['frame_platform_by_side']==dict(target='guest',baseline='aosp')


def test_prepare_only_and_source_analysis_are_independently_gated():
    from perfsage.workbench.assistant import plan
    dataset=dict(id='dataset-'+'a'*32,files=['demo.trace'])
    ctx=dict(datasets=[dataset],attachments=[dataset],semantic_intent=dict(intent='operation',create_analysis=True,draft_action='prepare'))
    result=plan({},'用 demo.trace 做安卓启动分析',context=ctx)
    assert result['plan']['action']=='submit_analysis' and result['execution']=='review'
    for create in (True,False):
        ctx=dict(roots=[dict(id='root',label='样本')],semantic_intent=dict(intent='operation',create_analysis=create))
        result=plan({},'导入样本目录下的 run 并做安卓启动分析',context=ctx)
        assert result['plan']['action']=='import_directory'
        assert ('analysis_kind' in result['plan']['parameters'])==create
    for semantic in ({},dict(intent='operation',create_analysis=False)):
        result=plan({},'只导入版本 1.2.3',context=dict(semantic_intent=semantic))
        assert result['plan']['action']=='import_version'
        assert result['plan']['parameters']==dict(version_name='1.2.3')


def test_draft_http_chain_and_legacy_planners_do_not_enqueue_until_submit(service,monkeypatch):
    from perfsage.workbench.inputs import prepare_dataset
    app,browser,headers,project,_=service
    base='/api/workbench/v1'
    url=base+'/projects/'+project['id']
    profile=browser.get(url+'/profiles').json()['items'][0]['id']
    asset=browser.post(url+'/uploads',params={'name':'demo.ftrace'},content=b'# tracer: nop\n',headers=headers).json()
    prepare_dataset(app.state.store,asset['id'])
    def counts():
        with app.state.store.db() as db:
            return (db.execute("SELECT count(*) FROM jobs WHERE kind='analysis'").fetchone()[0],
                    db.execute("SELECT count(*) FROM job_intents WHERE action='start'").fetchone()[0])
    initial=counts()
    async def classify(model,message,history,context):
        assert context['has_analysis_draft']
        return Decision('operation',message,draft_action='submit' if '提交' in message else 'edit')
    monkeypatch.setattr(chat_intent,'classify',classify)
    payload=dict(message='把当前草案改为卓易通',profile_id=profile,has_analysis_draft=True)
    for message,mode in [(payload['message'],'review'),('按这个提交','auto')]:
        reply=browser.post(base+'/chat?stream=false',headers=headers,json=dict(payload,message=message))
        assert reply.status_code==200,reply.text
        assert reply.json()['plan']['action']=='analysis_draft' and reply.json()['execution']==mode
    for endpoint in ('plan','stream'):
        result=browser.post(base+'/assistant/'+endpoint,headers=headers,json=dict(
            profile_id=profile,message='看一下 demo.ftrace 的安卓启动分析进度',attachment_ids=[asset['id']]))
        assert result.status_code==200,result.text
        answer=result.json() if endpoint=='plan' else next(row['result'] for row in map(json.loads,result.text.splitlines()) if row['type']=='result')
        assert answer['plan']['action'] in ('chat','job')
    assert counts()==initial
    request=dict(request_key='confirmed-draft',dataset_ids=[asset['id']],profile_id=profile,kind='startup',frame_platform='guest')
    # A rules-only profile cannot supply the required medium-intensity startup agent.
    rejected=browser.post(url+'/jobs',headers=headers,json=request)
    assert rejected.status_code==422 and 'invalid_startup_codrax_profile' in rejected.text
    assert counts()==initial
    import sys
    with app.state.store.db(write=True) as db:
        config=json.loads(db.execute('SELECT config FROM profiles WHERE id=?',(profile,)).fetchone()[0])
        config['codrax']=dict(enabled=True,semantic_version='test-startup/1',executables=[dict(path=sys.executable)])
        db.execute('UPDATE profiles SET config=?,revision=revision+1 WHERE id=?',(json.dumps(config),profile))
    first=browser.post(url+'/jobs',headers=headers,json=request)
    assert first.status_code==202,first.text
    assert browser.post(url+'/jobs',headers=headers,json=request).json()['id']==first.json()['id']
    assert counts()==(initial[0]+1,initial[1]+1)


def response(intent='report', focus='解释依据', target=None, question=''):
    return dict(intent=intent, focus=focus, target_job_id=target, clarification=question, create_analysis=False,application_name=None)


def test_saved_frame_coordinates_are_grounded_in_current_request(monkeypatch):
    job='job-'+'a'*32
    message='换个看，基线里的 501 号，帮我查清它的问题'
    context=dict(selected_job_id=job)
    args=dict(response('saved_trace',message,job),vsync_id=501,side='baseline')
    install_model(monkeypatch,args)
    decision=asyncio.run(real_classify(MODEL,message,[],context))
    assert decision==Decision('saved_trace',message,job,vsync_id=501,side='baseline')
    packet=chat_intent.packet(message,[],context)
    for invalid in (dict(args,vsync_id=50),dict(args,intent='report'),dict(args,target_job_id=None),
                    dict(response('saved_trace',message,job),side='baseline')):
        with pytest.raises(ValueError,match='ungrounded saved frame'):
            chat_intent.validate(invalid,packet)
    numeric='job-'+'b'*24+'12345678'
    question='请深入调查报告 12345678'
    with pytest.raises(ValueError,match='ungrounded saved frame'):
        chat_intent.validate(dict(response('saved_trace',question,numeric),vsync_id=12345678),
                             chat_intent.packet(question,[],dict(selected_job_id=numeric)))


def test_only_autonomous_report_intent_can_request_more_than_one_frame():
    message='在当前报告选出两帧分别核验'
    job='job-'+'a'*32
    context=dict(selected_job_id=job)
    standard=chat_intent.packet(message,[],context)
    autonomous=chat_intent.packet(message,[],dict(context,autonomous_report=True))
    assert 'frame_limit' not in standard['schema']['properties']
    assert 'frame_limit' in autonomous['schema']['properties']
    value=response('select_frame',message,job)
    assert chat_intent.validate(value,autonomous).frame_limit==1
    assert chat_intent.validate(dict(value,frame_limit=2),autonomous).frame_limit==2
    with pytest.raises(chat_intent.ValidationError):
        chat_intent.validate(dict(value,frame_limit=2),standard)
    with pytest.raises(chat_intent.ValidationError):
        chat_intent.validate(dict(value,frame_limit=0),autonomous)


def install_model(monkeypatch, value, *, status=200, delay=0):
    original = httpx.AsyncClient
    seen = []
    async def handle(request):
        seen.append(json.loads(request.content))
        if delay:
            await asyncio.sleep(delay)
        return httpx.Response(status, json=dict(choices=[dict(finish_reason='stop', message=dict(content=json.dumps(value, ensure_ascii=False)))]))
    def client(**kwargs):
        assert kwargs['trust_env'] is False
        return original(transport=httpx.MockTransport(handle), **kwargs)
    monkeypatch.setattr(chat_intent.httpx, 'AsyncClient', client)
    return seen


def test_real_protocol_uses_current_turn_history_and_only_selected_metadata(monkeypatch):
    job = 'job-' + 'a' * 32
    seen = install_model(monkeypatch, response(target=job))
    context = dict(selected_job_id=job, jobs=[dict(id=job, status='completed', kind='analysis'),
        dict(id='job-'+'b'*32, status='completed', private='hidden')], attachments=[], roots=['private'], profiles=['private'])
    result = asyncio.run(real_classify(MODEL, '不是重跑，解释依据', [dict(role='user', content='刚才的报告')], context))
    assert result == Decision('report', '解释依据', job)
    packet = json.loads(seen[0]['messages'][1]['content'])
    assert packet['history'][0]['content'] == '刚才的报告'
    assert packet['jobs'] == [dict(id=job, status='completed', kind='analysis')]
    assert 'roots' not in packet and 'profiles' not in packet and 'private' not in json.dumps(packet)
    assert 'tools' not in seen[0] and seen[0]['response_format'] == dict(type='json_object')


@pytest.mark.parametrize('value', [
    response(intent='invented'), response(focus='不是用户说的话'),
    response(target='job-'+'f'*32), dict(response(), extra='execute'),
    response(intent='clarify', focus='', question=''),
    response(intent='mcp'), dict(response(),create_analysis=True),
    dict(response(),application_name='虚构的应用'),
])
def test_invalid_intents_clarify_and_never_fall_back_to_keyword_dispatch(monkeypatch, value):
    install_model(monkeypatch, value)
    result = asyncio.run(real_classify(MODEL, '解释依据', [], {}))
    assert result.intent == 'clarify' and not result.target_job_id


@pytest.mark.parametrize('status,delay,timeout', [(500, 0, 2), (200, .2, .01)])
def test_model_failure_and_total_timeout_are_fail_closed(monkeypatch, status, delay, timeout):
    install_model(monkeypatch, response(), status=status, delay=delay)
    with pytest.raises(WorkbenchError) as error:
        asyncio.run(real_classify(dict(MODEL, timeout_seconds=timeout), '解释依据', [], {}))
    assert error.value.code == 'intent_unavailable'


def test_missing_model_never_uses_legacy_router():
    with pytest.raises(WorkbenchError):
        asyncio.run(real_classify(None, '分析性能问题', [], {}))


def test_one_model_correction_repairs_negated_scope_without_rule_rewriting(monkeypatch):
    message='不要采用内核绝对时间，按相对Trace起点后1000-2000ms查微信的性能异常。'
    positive='按相对Trace起点后1000-2000ms查微信的性能异常。'
    original=httpx.AsyncClient;calls=[]
    async def handle(request):
        calls.append(json.loads(request.content))
        focus=message if len(calls)==1 else positive
        value=dict(response(intent='performance',focus=focus),application_name='微信')
        return httpx.Response(200,json=dict(choices=[dict(finish_reason='stop',message=dict(content=json.dumps(value,ensure_ascii=False)))]))
    monkeypatch.setattr(chat_intent.httpx,'AsyncClient',lambda **kwargs:original(transport=httpx.MockTransport(handle),**kwargs))
    result=asyncio.run(real_classify(MODEL,message,[],{}))
    assert result.intent=='performance' and result.focus==positive and len(calls)==2
    assert len(calls[1]['messages'])==4


@pytest.mark.parametrize('stream', [False, True])
def test_report_lists_regressed_operations_from_published_counts(service, monkeypatch, stream):
    import hashlib
    from test_report_followups import publish

    app, browser, headers, project = client(service)
    job, report = publish(app.state.store, project, 'b', '<h2>操作丢帧数量对比</h2>')
    def row(name, baseline, target, **extra):
        return dict(app_name='测试应用', test_scene_name='测试用例', atom_scene_operation=name,
                    baseline_count=baseline, target_count=target, frame_count_delta=target-baseline, **extra)
    comparison = dict(status='available', count_comparison_available=True, rows=[
        row('下拉刷新', 1, 4), row('返回首页', 7, 2),
        row('打开详情', 5, 19, operation_statistics=dict(comparison_coverage=dict(
            common_executions=3, comparable_frame_count_delta=10, excluded_test_execution_frames=4))),
    ])
    path = report.with_name('analysis.json')
    path.write_text(json.dumps(dict(report_layout=dict(has_baseline=True),
        overview=dict(operation_comparison=comparison))), encoding='utf-8')
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
                   ('saved-counts',job,project['id'],'analysis.json',str(path),'application/json','report',
                    hashlib.sha256(path.read_bytes()).hexdigest()))
    message = '主要劣化的操作有哪些'
    async def classify(*args):
        return Decision('report', message, job)
    def forbidden(*args, **kwargs):
        pytest.fail('saved comparison counts should answer this question directly')
    monkeypatch.setattr(chat_intent, 'classify', classify)
    monkeypatch.setattr('perfsage.workbench.agent_chat.reply', forbidden)
    response = browser.post('/api/workbench/v1/chat?stream='+str(stream).lower(), headers=headers,
                            json=dict(message=message, selected_job_id=job))
    assert response.status_code == 200, response.text
    result = json.loads(response.text.splitlines()[-1])['result'] if stream else response.json()
    answer = result['plan']['reply']
    assert result['plan']['report_job_id'] == job
    assert answer.index('打开详情') < answer.index('下拉刷新')
    assert all(text in answer for text in ('基线 5 帧', '目标 19 帧', '+14 帧', '同次操作 +10 帧', '+3 帧'))
    assert '返回首页' not in answer


@pytest.mark.parametrize('stream', [False, True])
def test_report_intent_cannot_be_overridden_by_trace_keywords(service, monkeypatch, stream):
    from test_report_followups import publish
    app, browser, headers, project = client(service)
    job, _ = publish(app.state.store, project, 'b', '<p>已有判定证据。</p>')
    message = '别再去深挖原始Trace，也不用MCP。我要知道这份结果为何如此判定。'
    async def classify(*args):
        return Decision('report', '我要知道这份结果为何如此判定。', job)
    def forbidden(*args, **kwargs):pytest.fail('model report intent was overridden downstream')
    async def report(config, model, current, history, mode, handlers, check, **kwargs):
        assert kwargs['report_only'] and config['mcp_servers'] == {}
        assert set(handlers) == {'list_resources', 'read_report'}
        assert current == message
        yield dict(type='result', result=dict(provider='langchain', reply='只解释已保存依据。'))
    monkeypatch.setattr(chat_intent, 'classify', classify)
    monkeypatch.setattr('perfsage.workbench.codrax_inquiry.response', forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_trace_sources.trace_grants', forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_process.reply', forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_chat.reply', report)
    result = browser.post('/api/workbench/v1/chat?stream='+str(stream).lower(), headers=headers,
        json=dict(message=message, selected_job_id=job, history=[dict(role='user', content='深入取证')]))
    assert result.status_code == 200, result.text
    answer = next(x['result'] for x in map(json.loads, result.text.splitlines()) if x['type']=='result') if stream else result.json()
    assert answer['reply'] == '只解释已保存依据。'


@pytest.mark.parametrize('focus,application', [
    ('1000-1040ms区间内微信应用性能不对劲，看看轨迹能说明什么。', '微信'),
    ('1000-1040ms内com.example.demo有CPU异常，看看轨迹能说明什么。', 'com.example.demo'),
])
@pytest.mark.parametrize('bind_target',[True,False])
def test_semantic_performance_dispatch_preserves_literal_scope_and_original_question(investigation, monkeypatch, focus, application, bind_target):
    case = investigation
    message = '不用给我开新任务。'+focus
    async def classify(*args):return Decision('performance', focus, case['job'] if bind_target else None, application_name=application)
    monkeypatch.setattr(chat_intent, 'classify', classify)
    result = case['client'].post('/api/workbench/v1/chat?stream=false', headers=case['headers'],
        json=dict(message=message, selected_job_id=case['job'], profile_id=case['profile']))
    assert result.status_code == 200, result.text
    assert result.json()['provider'] == 'codrax'
    call = json.loads(case['record'].read_text('utf-8').splitlines()[0])
    handoff = json.loads(call['prompt'].rsplit('\n', 1)[1])
    assert handoff['question'] == message and handoff['scope']['application_name'] == application
    assert handoff['scope']['time_range']['start_ns'] == '1000000000'
    assert handoff['scope']['time_range']['end_ns'] == '1040000000'


def test_semantic_operation_uses_positive_focus_and_reviewed_context_target(service, monkeypatch):
    from test_report_followups import publish
    app, browser, headers, project = client(service)
    job, _ = publish(app.state.store, project, 'c', '<p>已有报告。</p>')
    async def classify(*args):return Decision('operation', '重跑它', job)
    monkeypatch.setattr(chat_intent, 'classify', classify)
    monkeypatch.setattr('perfsage.workbench.codrax_inquiry.response', lambda *a, **k: pytest.fail('operation reached codrax'))
    result = browser.post('/api/workbench/v1/chat?stream=false', headers=headers,
        json=dict(message='报告解释到此为止，现在重跑它', selected_job_id=job))
    assert result.status_code == 200, result.text
    assert result.json()['plan']['action'] == 'rerun' and result.json()['plan']['job_id'] == job
    assert result.json()['execution'] == 'review'


def test_clarification_and_model_errors_never_dispatch(service, monkeypatch):
    _, browser, headers, _ = client(service)
    def forbidden(*args, **kwargs):pytest.fail('unclear intent reached a handler')
    monkeypatch.setattr('perfsage.workbench.assistant.plan', forbidden)
    monkeypatch.setattr('perfsage.workbench.codrax_inquiry.response', forbidden)
    async def classify(*args):return Decision('clarify', '', clarification='请明确先创建任务还是解释报告？')
    monkeypatch.setattr(chat_intent, 'classify', classify)
    answer = browser.post('/api/workbench/v1/chat?stream=false', headers=headers, json=dict(message='两个都做一下吧'))
    assert answer.status_code == 200 and '明确' in answer.json()['plan']['reply']
    async def fail(*args):raise WorkbenchError('intent_unavailable', 503)
    monkeypatch.setattr(chat_intent, 'classify', fail)
    assert browser.post('/api/workbench/v1/chat?stream=false', headers=headers, json=dict(message='分析性能问题')).status_code == 503
    assert browser.post('/api/workbench/v1/chat?stream=false', headers=headers,
        json=dict(message='分析性能问题', intent='performance')).status_code == 422


def test_semantic_creation_does_not_need_creation_keywords(investigation, monkeypatch):
    case = investigation
    focus = '给当前附件起个启动分析作业'
    async def classify(*args):return Decision('operation', focus, create_analysis=True)
    monkeypatch.setattr(chat_intent, 'classify', classify)
    monkeypatch.setattr('perfsage.workbench.assistant.ask_action', lambda *a, **k: pytest.fail('clear semantic creation reached model planning'))
    with case['store'].db() as db:
        dataset = db.execute('SELECT dataset_id FROM jobs WHERE id=?', (case['job'],)).fetchone()[0]
    result = case['client'].post('/api/workbench/v1/chat?stream=false', headers=case['headers'],
        json=dict(message='别再解读旧报告了，'+focus, profile_id=case['profile'], attachment_ids=[dataset]))
    assert result.status_code == 200, result.text
    assert result.json()['source'] == 'builtin' and result.json()['execution'] == 'review'
    assert result.json()['plan']['parameters']['analysis_kind'] == 'startup'
    assert not case['record'].exists()


def test_unprefixed_historical_report_and_its_next_followup(service):
    from perfsage.workbench.assistant_actions import resource_context
    app,_,_,project,_ = service
    store = app.state.store
    jobs = ['job-20261208_120000_'+f'{i:012x}' for i in range(22)]
    with store.db(write=True) as db:
        db.executemany("INSERT INTO jobs(id,project_id,kind,request_key,request_digest,request,status,created,updated) VALUES(?,?,'analysis',?,'x','{}','completed',?,?)",
                       [(job,project['id'],job,i,i) for i,job in enumerate(jobs)])
    old,current = jobs[0],jobs[-1]
    for message,selected in [(f'换到 {old[4:]} 这个任务',current),('继续解释',old)]:
        context = resource_context(store,selected,message=message,report_only=True)
        assert old in {row['id'] for row in context['jobs']}
        request = chat_intent.packet(message,[],context)
        assert old in request['allowed_job_ids']


@pytest.mark.parametrize('handle_kind',['full','number','suffix'])
def test_report_switch_with_previous_task_selected(service, monkeypatch, handle_kind):
    from test_report_followups import publish
    app,browser,headers,project = client(service)
    first,_ = publish(app.state.store,project,'a','<p>第一份报告</p>')
    second,_ = publish(app.state.store,project,'b','<p>第二份报告</p>')
    handle = {'full':second,'number':second[4:],'suffix':second[-8:]}[handle_kind]
    message = f'换到 {handle} 这个任务，解释报告细节'
    async def classify(model,current,history,context):
        request = chat_intent.packet(current,history,context)
        assert second in request['allowed_job_ids']
        with pytest.raises(ValueError):
            chat_intent.validate(response('report',current,first),request)
        return chat_intent.validate(response('report',current,second),request)
    async def report(config,model,current,history,mode,handlers,check,**kwargs):
        resources = await handlers['list_resources']()
        assert [row['id'] for row in resources['jobs']] == [second]
        assert 'inquiry_context' not in resources
        assert (await handlers['read_report'](first,'报告'))['status']=='clarification_required'
        saved = await handlers['read_report'](second,'报告')
        assert saved['status']=='ready' and saved['job_id']==second
        yield dict(type='result',result=dict(provider='langchain',reply='第二份报告'))
    monkeypatch.setattr(chat_intent,'classify',classify)
    monkeypatch.setattr('perfsage.workbench.agent_chat.reply',report)
    result = browser.post('/api/workbench/v1/chat?stream=false', headers=headers,json=dict(
        message=message,selected_job_id=first,inquiry_context=dict(job_ids=[first],question='解释第一份报告')))
    assert result.status_code==200,result.text
    assert result.json()['reply']=='第二份报告'


def test_semantic_report_pair_preserves_only_explicit_read_targets(service, monkeypatch):
    from test_report_followups import publish
    app, browser, headers, project = client(service)
    first, _ = publish(app.state.store, project, 'a', '<p>第一份报告。</p>')
    second, _ = publish(app.state.store, project, 'b', '<p>第二份报告。</p>')
    other, _ = publish(app.state.store, project, 'c', '<p>未选择报告。</p>')
    focus = f'比较报告{first}和{second}的结论依据'
    async def classify(*args):return Decision('report', focus)
    async def report(config, model, current, history, mode, handlers, check, **kwargs):
        assert kwargs['report_only']
        resources = await handlers['list_resources']()
        assert {row['id'] for row in resources['jobs']} == {first, second}
        assert (await handlers['read_report'](other, '依据'))['status'] == 'clarification_required'
        for job in (first, second):
            assert (await handlers['read_report'](job, '报告'))['status'] != 'clarification_required'
        yield dict(type='result', result=dict(provider='langchain', reply='按两份已保存报告比较。'))
    monkeypatch.setattr(chat_intent, 'classify', classify)
    monkeypatch.setattr('perfsage.workbench.agent_chat.reply', report)
    result = browser.post('/api/workbench/v1/chat?stream=false', headers=headers, json=dict(message=focus))
    assert result.status_code == 200, result.text
    assert result.json()['reply'] == '按两份已保存报告比较。'


@pytest.mark.parametrize('action',['jobs','reports'])
def test_semantic_operations_project_actions_without_model_execution_claims(action):
    from perfsage.workbench.assistant import validate_plan
    job='job-'+'a'*32
    context=dict(semantic_intent=dict(intent='operation',target_job_id=job if action=='reports' else None))
    value=dict(action=action,reply='已为你执行完成。')
    if action=='reports':value['job_id']=job
    result=validate_plan(value,'打开当前报告' if action=='reports' else '列出已完成的任务',context)
    assert result['action']==action and 'reply' not in result
    with pytest.raises(ValueError):validate_plan(value,'操作',{})
    with pytest.raises(ValueError):validate_plan(dict(value,execute=True),'操作',context)
    if action=='reports':
        with pytest.raises(ValueError):validate_plan(dict(value,job_id='job-'+'b'*32),'操作',context)


def test_saved_trace_semantic_target_cannot_ignore_conflicting_new_attachment(investigation, monkeypatch):
    from perfsage.workbench.inputs import UploadSink
    case=investigation
    with case['store'].db() as db:
        actor=db.execute("SELECT id FROM users WHERE username='analyst'").fetchone()[0]
        before=[tuple(row) for row in db.execute('SELECT * FROM jobs')]
    sink=UploadSink(case['store'],case['project']['id'],actor,'conflicting.ftrace')
    sink.write(b'a different synthetic trace\n');new=sink.finish()
    async def classify(*args):return Decision('saved_trace','查清这帧在等谁',case['job'])
    monkeypatch.setattr(chat_intent,'classify',classify)
    result=case['client'].post('/api/workbench/v1/chat?stream=false',headers=case['headers'],
        json=dict(message='查清这帧在等谁',selected_job_id=case['job'],attachment_ids=[new['id']]))
    assert result.status_code==200 and '附件与所选任务不同' in result.json()['reply'],result.text
    assert not case['record'].exists()
    with case['store'].db() as db:assert before==[tuple(row) for row in db.execute('SELECT * FROM jobs')]
