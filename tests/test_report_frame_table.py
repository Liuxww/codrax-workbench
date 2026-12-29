import json
import re

import pytest

from perfsage.workbench.report_query_session import ReportQuerySession
from perfsage.workbench.report_references import ReportReferences, validate_context, validate_sources
from test_report_followups import publish, reports
from test_workbench_app import service
from test_agent_chat import fake_model
from test_inquiry_lightweight import client
from test_codrax_inquiry import investigation


def test_startup_endpoint_deltas_cannot_join_adjacent_excerpts():
    from perfsage.workbench.report_references import startup_endpoint_differences
    def block(n,x,y):
        return dict(reference=n,text=f'| 启动过程 | resume → QueuedBuffer | 10～{x} ms | 阶段\n'
            f'| 启动过程 | 启动区间整体取证（未按阶段分摊） | 0～{y} ms | 备注')
    a,b=block(2,'522.33','523.1'),block(4,'674.24','675.14')
    result=startup_endpoint_differences([a,b,b])
    assert '[4] 减 [2]' in result and '入队差 151.91 ms' in result and '尾段差 0.13 ms' in result
    assert not startup_endpoint_differences([a,*[dict(reference=i,text=t) for i,t in enumerate(b['text'].splitlines())]])


@pytest.mark.parametrize('binary',[False,True])
def test_report_bound_query_reads_native_rows(service,request,monkeypatch,tmp_path,binary):
    import asyncio,time
    from types import SimpleNamespace
    from perfsage.workbench.frame_trace_queries import TraceScope
    from perfsage.workbench.report_query_session import ReportQuerySession
    from test_sys_native_facts import capture,sw
    import test_codrax_inquiry

    original=test_codrax_inquiry.admitted_trace
    if binary:
        payload=capture(tmp_path/'input.sys',[
            (1_000_000,'sched_switch',123,sw(0,123)),
            (2_000_000,'print',123,dict(buf='B|123|work')),
            (9_000_000,'print',123,dict(buf='E')),
            (15_000_000,'sched_switch',123,sw(123,0,'S'))],
            names={123:'main'},processes={123:123}).read_bytes()
    else:
        payload=(
            'main-123 (123) [000] .... 1.001000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=main next_pid=123 next_prio=120\n'
            'main-123 (123) [000] .... 1.002000: print: B|123|work\n'
            'main-123 (123) [000] .... 1.009000: print: E\n'
            'main-123 (123) [000] .... 1.015000: sched_switch: prev_comm=main prev_pid=123 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n'
        ).encode()
    monkeypatch.setattr(test_codrax_inquiry,'admitted_trace',
        lambda service,_:original(service,payload,name='input.sys' if binary else 'input.ftrace'))
    case=request.getfixturevalue('investigation')
    store=case['store']
    with store.db() as db:
        job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(case['job'],)).fetchone())
    if binary:
        job['request']=json.dumps(dict(json.loads(job['request']),frame_platform='harmony'))
    permissions=set()
    def authorize(project,capability):
        assert project==job['project_id']
        permissions.add(capability)
    async def dispatch(fn,*args):
        return fn()
    session=ReportQuerySession(store,authorize,case['job'],bind_trace=True)
    try:
        scope=TraceScope()
        scope.admit(session.read(case['job'],'单帧',filters=dict(vsync_id=500,after=-1)))
        result=asyncio.run(scope.query(store,authorize,lambda:None,SimpleNamespace(prepare=dispatch),job,
            session,'单帧',1,time.monotonic()+120,'query_trace',['observation-500'],'实测调用',allow_intervals=False,
            thread_id=123,start_ns=None,end_ns=None,start_ms=4,end_ms=10,sql='SELECT name,running_ns FROM calls'))
        assert 'work | 5 ms' in result.get('selection',''),result
        assert result['window']['source_format']==('openharmony_sys' if binary else 'text_ftrace')
        system=asyncio.run(scope.query(store,authorize,lambda:None,SimpleNamespace(prepare=dispatch),job,
            session,'单帧',1,time.monotonic()+120,'query_trace',['observation-500'],'核对同核运行',allow_intervals=False,
            thread_id=123,start_ns=None,end_ns=None,start_ms=4,end_ms=10,
            sql='SELECT tid,cpu,sum(end_ns-start_ns) AS duration_ns FROM cpu_runs WHERE tid=123 GROUP BY tid,cpu'))
        assert '123 | 0 | 6 ms' in system.get('selection',''),system
        assert {'report.read','raw_trace.read'}<=permissions
    finally:
        session.close()


def card(number, value, *, match=True, name='布局', source='A'):
    def frame(vsync, load):
        return dict(vsync_id=vsync, platform='aosp', source_id=source,
                    analysis_results=[dict(root_cause=name, evidence=f'自定义负载 {load} ms')],
                    problem_causes=[dict(label=name, impact_ns=load*1000000)],
                    metrics=[dict(name='custom', value=load+2, unit=' ms')])
    return dict(target=frame(number,value),baseline=frame(number+1,5),
                baseline_match=dict(matched=match,reference_only=not match),
                atom_scene_operation='操作甲',app_name='测试')


def html(rows, section='report'):
    prefix='' if section=='report' else f'<template data-platform-report="{section}">'
    return prefix+'<script>const REPORT_DATA = '+json.dumps(dict(frame=dict(
        items=rows,baseline_items=[card(80,3)])),ensure_ascii=False)+';</script>'


def test_pinned_card_bills_only_selected_card_in_selected_section(tmp_path):
    from perfsage.workbench.report_frame_table import card_reference,query_cards
    large=html([dict(card(90,1),unused='x'*200000)],'harmony')
    path=tmp_path/'report.html'
    path.write_text(large+html([card(10,8),dict(card(11,3),unused='x'*200000)],'guest'),encoding='utf8')
    billed=[]
    report=dict(job_id='job-sample',sha256='a'*64)
    key=card_reference(report['sha256'],'guest','target',0)
    result=query_cards(path,report,{},key,lambda:None,billed.append)
    assert 'VSync 10' in result['excerpts'][0]['text']
    assert billed==[len(json.dumps(card(10,8),ensure_ascii=False).encode())]


def test_mixed_report_frame_identity_and_environment(tmp_path):
    from perfsage.workbench.report_frame_table import query_cards, validate_card
    from perfsage.workbench.report_references import EXCERPT_ID
    from perfsage.workbench.report_issues import _frame
    path=tmp_path/'report.html'
    report=dict(job_id='job-sample',sha256='a'*64)
    payload=[]
    for number,section in enumerate(('report','harmony','guest','unassigned')):
        item=dict(card(10+number,8),frame_key=section)
        item['target']['application_environment']='aosp'
        for code,side in enumerate(('target','baseline')):
            locator=dict(section=section,side=side,index=0)
            key=validate_card(dict(locator,revision=report['sha256']))
            assert key==report['sha256']+f':-5{code}{number}0000000000'
            assert EXCERPT_ID.fullmatch(key)['card']
        data=json.dumps(dict(frame=dict(items=[item],baseline_items=[item])))
        payload.append(f'<template data-platform-report="{section}"><script data-platform-payload>{data}</script></template>')
    path.write_text(''.join(payload),encoding='utf8')
    assert not EXCERPT_ID.fullmatch(report['sha256']+':-5040000000000')
    for side in ('target','baseline'):
        result=query_cards(path,report,dict(side=side,platform='安卓'),None,lambda:None,lambda _:None)
        assert [row['vsync'] for row in result['frame_page']['rows']]==[10,11,12,13]
        key=result['excerpts'][-1]['excerpt_id']
        pinned=query_cards(path,report,{},key,lambda:None,lambda _:None)
        assert pinned['vsync_id']==13 and pinned['card_path'].startswith('unassigned.frame.')
        issue=_frame(path,dict(section='unassigned',side=side,index=0,key='unassigned'))
        assert issue['platform']=='安卓'


def test_pinned_card_does_not_shift_past_a_broken_row_or_swallow_cancel(tmp_path):
    from perfsage.workbench.contracts import WorkbenchError
    from perfsage.workbench.report_frame_table import card_reference,query_cards
    path=tmp_path/'report.html'
    report=dict(job_id='job-sample',sha256='a'*64)
    key=card_reference(report['sha256'],'report','target',1)
    path.write_text(html([None,card(10,1),card(10,8)]),encoding='utf8')
    result=query_cards(path,report,{},key,lambda:None,lambda _:None)
    assert result['status']=='incomplete' and result['excerpts']==[]
    path.write_text(html([dict(card(10,1),unused='x'*200000),card(10,8)]),encoding='utf8')
    checks=0
    def cancel():
        nonlocal checks
        checks+=1
        if checks==3:
            raise WorkbenchError('cancelled',409)
    with pytest.raises(WorkbenchError,match='cancelled'):
        query_cards(path,report,{},key,cancel,lambda _:pytest.fail('read after cancellation'))


@pytest.mark.parametrize('section,side',[('report','target'),('harmony','baseline'),('guest','target')])
def test_frame_chat_skips_large_prefix_but_enforces_card_and_table_budget(service,fake_model,monkeypatch,section,side):
    import hashlib
    from contextlib import closing
    from perfsage.workbench import report_query_session
    from perfsage.workbench.report_frame_table import card_reference
    monkeypatch.setattr(report_query_session,'MAX_REPORT_BYTES',65536)
    app,browser,headers,project=client(service)
    other=dict(card(10,1),unused='x'*90000, nested=[card(10,2)],
               text='} , { "items": [ { "frame": { "baseline_items": [ \\')
    chosen=dict(card(10,8,source='selected'),frame_key='obs-selected')
    content=dict(before=dict(frame=dict(items=[chosen])),frame=dict(
        baseline_items=[other,chosen],items=[other,chosen]))
    prefix='' if section=='report' else f'<template data-platform-report="{section}">'
    job,path=publish(app.state.store,project,'e',prefix+'<script data-platform-payload>'+
                     json.dumps(content,ensure_ascii=False)+'</script>')
    sha=hashlib.sha256(path.read_bytes()).hexdigest()
    frame=dict(revision=sha,section=section,side=side,index=1)
    install,AI=fake_model
    install([AI(content='所选帧的布局负载为 8 ms [1]。')])
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,json=dict(
        message='只看报告，这帧为什么慢？',selected_job_id=job,report_frame=frame))
    assert response.status_code==200,response.text
    source,=response.json()['sources']
    assert source['excerpt_id']==card_reference(**frame)
    assert ('基线' if side=='baseline' else '目标')+' selected VSync 10' in source['text']
    with closing(ReportQuerySession(app.state.store,lambda *_:None)) as session:
        result=session.read(job,'定位',card_reference(**frame))
        assert result['frame_filters']==dict(observation_id='obs-selected',side=side)
        assert session.bytes_read==len(json.dumps(chosen,ensure_ascii=False).encode())
        for args in [dict(excerpt_id=card_reference(sha,section,side,0)),dict(document=dict(frames={}))]:
            result=session.read(job,'查帧',**args)
            assert result['status']=='incomplete' and not result['excerpts']
            assert '读取预算' in result['message'] and 'ResultReadBudgetExceeded' not in result['message']
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,json=dict(
        message='为什么这帧慢？',selected_job_id=job,report_frame=dict(frame,index=0)))
    assert response.status_code==409 and response.json()['error_code']=='frame_unavailable'
    assert '所选帧卡' in response.text and '读取预算' in response.text and 'ResultReadBudgetExceeded' not in response.text


def test_streamed_frame_chat_and_followup_beyond_default_budget(service,fake_model):
    """Exercise the actual chat route with baseline rows first, as in published JSON."""
    from perfsage.workbench.agent_queries import MAX_REPORT_BYTES
    from perfsage.workbench.artifacts import _digest
    from perfsage.workbench.report_frame_table import card_reference
    app,browser,headers,project=client(service)
    store=app.state.store
    job,path=publish(store,project,'e','')
    # Stream the fixture so the test never needs a second 64 MiB report in memory.
    filler=json.dumps(dict(card(10,1),detail='x'*(256*1024))).encode()+b','
    count=MAX_REPORT_BYTES//len(filler)+1
    with path.open('wb') as stream:
        stream.write(b'<script>const REPORT_DATA = {"frame":{"baseline_items":[')
        for _ in range(count):
            stream.write(filler)
        assert stream.tell()>64*1024*1024
        stream.write(json.dumps(card(10,5,source='old')).encode()+b'],"items":[')
        stream.write(json.dumps(card(10,8,source='new')).encode()+b']}};</script>')
    sha=_digest(path)
    with store.db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='report.html'",(sha,job))
    install,AI=fake_model
    install([AI(content='帧卡记录了布局负载[1]。')])
    history=[]
    for side,index,expected,question in [
        ('target',0,'目标 new VSync 10','这帧为什么慢？'),
        ('target',0,'目标 new VSync 10','还有什么证据？'),
        ('baseline',count,'基线 old VSync 10','这帧为什么慢？')]:
        frame=dict(revision=sha,section='report',side=side,index=index)
        response=browser.post('/api/workbench/v1/chat',headers=headers,json=dict(
            message=question,history=history if side=='target' else [],selected_job_id=job,report_frame=frame))
        assert response.status_code==200,response.text
        events=[json.loads(line) for line in response.text.splitlines()]
        assert events[-1]['type']=='result',events[-1]
        result=events[-1]['result']
        assert result['reply']=='帧卡记录了布局负载[1]。'
        source,=result['sources']
        assert source['excerpt_id']==card_reference(**frame) and expected in source['text']
        assert [(c['tool'],c['status']) for c in result['tool_calls']]==[('read_report','succeeded')]
        history=[dict(role='user',content=question),dict(role='assistant',content=result['reply'])]


def test_cached_location_rechecks_permission_revision_and_budget(reports,monkeypatch):
    from contextlib import closing
    from perfsage.workbench import report_frame_table,report_query_session
    from perfsage.workbench.artifacts import _digest
    app,_,_,project,*_=reports
    store=app.state.store
    job,path=publish(store,project,'e',html([card(10,8)]))
    key=report_frame_table.card_reference(_digest(path),'report','target',0)
    auth=[]
    def read():
        with closing(ReportQuerySession(store,lambda *args:auth.append(args))) as session:
            return session.read(job,'查帧',key),session.bytes_read
    first,size=read()
    assert first['status']=='ready' and size>0
    monkeypatch.setattr(report_frame_table,'_card_span',lambda *args:pytest.fail('rescanned a verified card'))
    assert read()==(first,size)
    monkeypatch.setattr(report_query_session,'MAX_REPORT_BYTES',size-1)
    result,billed=read()
    assert result['status']=='incomplete' and billed==0
    with store.db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='report.html'",('0'*64,job))
    assert read()[0]['status']=='stale_reference'
    assert auth==[(project['id'],'report.read')]*4


def test_invalid_report_filter_allows_correcting_the_same_turn(service,fake_model):
    app,browser,headers,project=client(service)
    job,path=publish(app.state.store,project,'e',html([card(10,3)]))
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='bad',name='read_report',args=dict(job_id=job,filters={'operation':'cold'}))]),
             AI(content='',tool_calls=[dict(id='good',name='read_report',args=dict(job_id=job,question='首因'))]),
             AI(content='已重新查阅报告。')])
    response=browser.post('/api/workbench/v1/chat',headers=headers,json=dict(message='查当前报告中的典型帧',selected_job_id=job))
    events=[json.loads(line) for line in response.text.splitlines()]
    assert events[-1]['type']=='result',events[-1]
    assert [e['call']['status'] for e in events if e['type']=='tool_call' and e['call']['status']!='running']==['failed','succeeded']


def test_recap_uses_two_report_slots_for_previous_topics(service,fake_model):
    import hashlib
    app,browser,headers,project=client(service)
    cards=[]
    for name in 'abc':
        job,path=publish(app.state.store,project,name,html([card(10,3,source=name)]))
        cards.append(dict(job_id=job,frame=dict(revision=hashlib.sha256(path.read_bytes()).hexdigest(),
            section='report',side='target',index=0)))
    install,AI=fake_model
    install([AI(content='第一件事请应用组核对 [1]。第二件事请绘制组复查 [2]。')])
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,json=dict(
        message='老板只要两句话，分别说前两件事。',selected_job_id=job,
        report_frame=cards[2]['frame'],related_frames=cards[:2]))
    assert response.status_code==200,response.text
    assert [s['job_id'] for s in response.json()['sources']]==[x['job_id'] for x in cards[:2]]


def test_reopen_previous_card_uses_its_revision_and_preserves_current_pin(service,fake_model):
    import hashlib
    app,browser,headers,project=client(service)
    job,path=publish(app.state.store,project,'e',html([card(10,3),card(10,8,source='B')]))
    current=dict(revision=hashlib.sha256(path.read_bytes()).hexdigest(),section='report',side='target',index=1)
    previous=dict(job_id=job,frame=dict(current,index=0))
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='a',name='read_report',args=dict(previous_frame=1))]),
             AI(content='之前是 A [2]，当前是 B [1]。')])
    payload=dict(message='只看报告，对比前后两张卡',selected_job_id=job,report_frame=current,related_frames=[previous])
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,json=payload)
    assert response.status_code==200,response.text
    sources=response.json()['sources']
    assert '目标 B' in sources[0]['text'] and '目标 A' in sources[1]['text']
    from perfsage.workbench.conversations import validate_snapshot
    snapshot=dict(selected_job_id=job,report_frame=current,related_frames=[previous])
    assert validate_snapshot(snapshot)[0]['related_frames']==[previous]
    previous['frame']['index']=True
    assert browser.post('/api/workbench/v1/chat',headers=headers,json=payload).status_code==422


@pytest.mark.parametrize('section,side,index,expected',[
    ('report','target',1,'目标 B VSync 10'), ('harmony','baseline',0,'基线 A VSync 80'),
    ('guest','target',1,'卓易通客体')])
def test_frame_chat_reopens_exact_card_on_each_turn(service,fake_model,monkeypatch,section,side,index,expected):
    import hashlib
    from perfsage.workbench import report_index
    app,browser,headers,project=client(service)
    report=html([card(10,3),dict(card(10,8,source='B',match=False),frame_key='legacy-b')],section)
    if section=='guest':
        report=html([card(10,1),card(10,2)],'harmony')+report
    job,path=publish(app.state.store,project,'e',report)
    if section=='guest':
        with monkeypatch.context() as patch:
            patch.setattr(report_index,'SCHEMA','codrax-report-query/0')
            report_index.backfill(app.state.store,job)
    frame=dict(revision=hashlib.sha256(path.read_bytes()).hexdigest(),section=section,side=side,index=index)
    payload=dict(message='为什么这帧慢？',selected_job_id=job,report_frame=frame)
    url='/api/workbench/v1/chat?stream=false'
    install,AI=fake_model
    install([AI(content='这帧有布局负载[1]。')])
    for question in ('为什么这帧慢？','还有别的证据吗？'):
        response=browser.post(url,headers=headers,json=dict(payload,message=question))
        assert response.status_code==200,response.text
        result=response.json()
        source,=result['sources']
        assert expected in source['text'] and source['job_id']==job
        if side=='target':
            assert '目标 B VSync 10' in source['text'] and '仅供参考的基线' in source['text']
        assert [call['tool'] for call in result['tool_calls']]==['read_report']
        payload['history']=[dict(role='user',content=question),dict(role='assistant',content=result['reply'])]
    for change,status in [({'index':True},422),({'index':99},409),({'revision':'0'*64},409)]:
        response=browser.post(url,headers=headers,json=dict(payload,report_frame=dict(frame,**change)))
        assert response.status_code==status,response.text
    assert browser.post(url,json=payload).status_code==403


def test_frame_chat_workspace_drills_into_selected_card(service,fake_model,monkeypatch):
    import hashlib
    from test_agent_chat import MODEL
    from perfsage.workbench.app import create_app
    from fastapi.testclient import TestClient
    original,_,_,project,_=service
    app=create_app(original.state.store.root,hosts=('testserver',),origins=('http://testserver',),
                   assistant_model=MODEL,agent_chat=dict(enabled=True,report_harness='langchain'))
    browser=TestClient(app,headers={'Origin':'http://testserver'})
    api='/api/workbench/v1'
    login=browser.post(api+'/login',json=dict(username='analyst',password='synthetic-password-1234'))
    browser.headers['X-CSRF-Token']=login.json()['csrf']
    row=card(10,8,source='B')
    row['target']['analysis_results'][0]['merged_explanations']=[dict(evidence='保存的调用路径',caller='loadView')]
    job,path=publish(app.state.store,project,'e',html([card(10,3),row],'guest'))
    install,AI=fake_model
    model=install([AI(content='',tool_calls=[dict(name='read_report',id='detail',args=dict(
        path='guest.frame.items.1.target.analysis_results.0.merged_explanations.0.caller'))]),
        AI(content='已保存的调用路径[1]包含 loadView[2]。')])
    bound=set()
    def bind(self,tools,**kwargs):
        bound.update(tool.name for tool in tools)
        return self
    monkeypatch.setattr(type(model),'bind_tools',bind)
    response=browser.post(api+'/chat?stream=false',json=dict(message='为什么会走到这里？',selected_job_id=job,
        report_frame=dict(revision=hashlib.sha256(path.read_bytes()).hexdigest(),section='guest',side='target',index=1)))
    assert response.status_code==200,response.text
    first,detail=response.json()['sources']
    assert '保存的调用路径' in first['text'] and 'loadView' in detail['text']
    assert 'read_report' in bound and not bound.intersection({'prepare_task','prepare_analysis','inspect_trace','investigate_frame'})


@pytest.mark.parametrize('action',['trace_frame_context','query_trace','query_trace_failure','no_dataset','investigate_frame','report_only','cause','details','no_measurement','recheck','contradiction'])
def test_frame_followup_binds_original_trace_before_model(service,investigation,fake_model,monkeypatch,action):
    import hashlib
    from perfsage.workbench.report_index import backfill
    app,browser,headers,_=client(service)
    case=investigation
    row=card(500,8,source='source-inquiry')
    row['frame_key']='observation-500'
    case['report'].write_text(html([card(500,3),row]),encoding='utf8')
    sha=hashlib.sha256(case['report'].read_bytes()).hexdigest()
    with case['store'].db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='report.html'",(sha,case['job']))
    index=backfill(case['store'],case['job'])
    if action=='report_only':
        import os
        stamp=index.stat()
        os.utime(index,ns=(stamp.st_atime_ns,stamp.st_mtime_ns+2_000_000_000))
    install,AI=fake_model
    question='这帧的根因还有哪些调用证据？'
    answer_mode=action
    if answer_mode in ('cause','details','no_measurement','recheck','contradiction'):
        question='这帧丢帧的原因是什么'+('，列出线程明细' if answer_mode=='details' else '')
        action='query_trace'
    expected_failure={'query_trace_failure':'选帧数据库查询失败，未打开 Trace',
                      'no_dataset':'报告未关联原始数据集'}.get(action)
    if action=='no_dataset':
        with case['store'].db(write=True) as db:
            db.execute("UPDATE jobs SET dataset_id=NULL,request=? WHERE id=?",
                       (json.dumps(dict(dataset_ids=[],frame_platform='aosp')),case['job']))
        action='query_trace'
    elif action=='query_trace_failure':
        import sqlite3
        from perfsage.workbench.report_query_session import ReportQuerySession
        read=ReportQuerySession.read
        def fail_selection(self,*args,**kwargs):
            if kwargs.get('trace_frames'):
                raise sqlite3.OperationalError('near ">>": syntax error')
            return read(self,*args,**kwargs)
        monkeypatch.setattr(ReportQuerySession,'read',fail_selection)
        action='query_trace'
    args=dict(observation_id='observation-500',reason='查帧卡没有的调用')
    calls=[]
    if action=='report_only':
        question='只看报告，'+question
    elif answer_mode!='no_measurement':
        if answer_mode=='recheck':
            calls.append(AI(content='报告判定为布局负载[1]。'))
        calls.append(AI(content='',tool_calls=[dict(id='wrong',name='read_report',
            args=dict(filters=dict(observation_id='observation-elsewhere')))]))
        if action=='investigate_frame':
            args.update(question=question)
        if action=='query_trace':
            args.update(thread_id=123,sql="SELECT name,end_ns-start_ns AS duration_ns FROM slices WHERE name='frame_start'")
        calls.append(AI(content='',tool_calls=[dict(id='trace',name=action,args=args)]))
    answer='当前帧的布局负载[1]。'
    measured='可见 frame_start 持续 40 ms{{M1}}。仅凭调用时长无法确定 CPU 负载。'
    if answer_mode=='cause':
        drafts=[AI(content=answer+'\n{{M1}}\n{{M1}}'),
                AI(content='可见调用时长不足以确认负载。\n\n| 对象 | 核实结果 |\n|---|---|\n| frame_start | 40 ms{{M1}} |')]
    elif answer_mode=='details':
        drafts=[AI(content='帧线程的调用明细如下。\n{{M1}}')]
    elif answer_mode=='recheck':
        drafts=[AI(content='报告将这帧归为布局负载[1]。{{M1}}'),AI(content=measured)]
    elif answer_mode=='contradiction':
        drafts=[AI(content='frame_start 持续 40 ms，所以可以排除供给不足{{M1}}。'),
                AI(content='frame_start 持续 40 ms{{M1}}。仅凭这一时长无法判断算力供给是否充足。')]
    elif answer_mode=='query_trace':
        drafts=[AI(content=measured)]
    elif answer_mode=='investigate_frame':
        drafts=[AI(content='需要进一步核实 CPU 频点和等待，具体原因尚无法确认{{M1}}。')]
    elif answer_mode=='trace_frame_context':
        drafts=[AI(content='该窗口没有足够的调度记录{{M1}}。')]
    else:
        drafts=[AI(content=answer)]
    model=install([*calls,*drafts])
    bound=[]
    if answer_mode in ('cause','contradiction'):
        prompts=[]
        reviews=[]
        generate=type(model)._generate
        def capture_prompt(self,messages,*args,**kwargs):
            prompts.append(messages[0].text)
            reviews.append(messages[-1].text)
            return generate(self,messages,*args,**kwargs)
        monkeypatch.setattr(type(model),'_generate',capture_prompt)
    def bind(self,tools,**kwargs):
        bound.append({t.name for t in tools})
        return self
    monkeypatch.setattr(type(model),'bind_tools',bind)
    result=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,json=dict(
        message=question,selected_job_id=case['job'],report_frame=dict(revision=sha,section='report',side='target',index=1)))
    assert result.status_code==200,result.text
    if answer_mode in ('cause','details','query_trace','recheck','contradiction'):
        reply=result.json()['reply']
        assert '40 ms' in reply and 'frame_start' in reply and '布局负载' not in reply
        assert ('Trace 快查实测' in reply)==(answer_mode=='details')
        if answer_mode=='contradiction':
            assert '可以排除' not in reply and '无法判断算力供给' in reply
            assert '已有调度供给记录' in prompts[0] and '布局负载' not in prompts[0]
            assert '同一指标' in reviews[-1]
            assert '已有调度供给记录' not in reply
        if answer_mode=='cause':
            assert '| frame_start | 40 ms[' in reply
            assert '答复和表格都用日常中文' in prompts[0]
            assert '不含它调用的其他函数' in prompts[-1]
            assert '不能当作完整耗时差的下限' in prompts[-1]
        assert '{{M' not in reply and 'query_trace' not in reply
        assert sum(c['tool']=='query_trace' for c in result.json()['tool_calls'])==1
    assert not bound[0].intersection({'prepare_task','prepare_analysis','inspect_trace','inspect_saved_frame'})
    if calls:
        assert action in bound[0]
        assert 'query_trace' in bound[0] and 'read_frame_diagnosis' not in bound[0]
        assert [c['tool'] for c in result.json()['tool_calls']].count('read_report')==2
        assert result.json()['tool_calls'][-2]['status']=='failed'
        assert result.json()['tool_calls'][-1]['tool']==action
        assert result.json()['tool_calls'][-1]['status']==('failed' if expected_failure else 'succeeded')
        if expected_failure:
            assert expected_failure in result.json()['reply'] and 'syntax error' not in result.text
            assert '布局负载' not in result.json()['reply'] and not result.json()['sources']
            from perfsage.workbench.agent_tool_calls import validate_tool_calls
            from perfsage.workbench.contracts import WorkbenchError
            call=validate_tool_calls(result.json()['tool_calls'])[-1]
            assert call['failure']==expected_failure
            assert validate_tool_calls([dict(call,tool='query_frame_set')])[0]['failure']==expected_failure
            for change in (dict(failure='raw SQL'),dict(tool='read_report'),dict(status='succeeded')):
                with pytest.raises(WorkbenchError):
                    validate_tool_calls([dict(call,**change)])
    elif answer_mode=='no_measurement':
        assert '无法独立确认' in result.json()['reply'] and '布局负载' not in result.json()['reply']
        assert not result.json()['sources'] and 'query_trace' in bound[0]
    else:
        assert not bound[0].intersection({'trace_frame_context','query_trace','investigate_frame','inspect_frame_window'})
    assert case['record'].exists()==(action=='investigate_frame')
    if answer_mode=='report_only':
        assert '目标 source-inquiry VSync 500' in result.json()['sources'][0]['text']
    elif not expected_failure and answer_mode!='no_measurement':
        assert '"observation_id":"observation-500"' in result.json()['sources'][0]['text']


@pytest.mark.parametrize('message,history',[
    ('挑一帧看看实际运行情况',[]),
    ('回到最早那个，挑一次典型的看看',[dict(role='user',content='新版哪个操作卡？'),
                                dict(role='assistant',content='终端重启后冷启动。'),
                                dict(role='user',content='另一个呢？'),
                                dict(role='assistant',content='容器重启后冷启动。')]),
    ('这个操作卡在哪里？',[]),
    ('老版本有没有同样的问题？',[dict(role='user',content='看一次典型执行'),
                               dict(role='assistant',content='Trace 快查实测 VSync 999')])])
def test_unpinned_chat_discovers_and_measures_without_report_loop(service,investigation,fake_model,monkeypatch,message,history):
    from perfsage.workbench import chat_intent
    async def classify(model,message,history,context):
        return chat_intent.Decision('report',message,investigation['job'])
    monkeypatch.setattr(chat_intent,'classify',classify)
    _,browser,headers,_=client(service)
    install,AI=fake_model
    model=install([AI(content='',tool_calls=[dict(id='find',name='find_trace_frames',args=dict(side='target'))]),
                   AI(content='',tool_calls=[dict(id='trace',name='query_trace',args=dict(
                       observation_id='observation-500',reason='实测',thread_id=200,sql='SELECT tid FROM threads'))]),
                   AI(content='{{M1}}')])
    bound=[]
    def bind(self,tools,**kwargs):
        bound.append({t.name for t in tools})
        return self
    monkeypatch.setattr(type(model),'bind_tools',bind)
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,json=dict(
        message=message,history=history,selected_job_id=investigation['job']))
    assert response.status_code==200,response.text
    result=response.json()
    assert 'find_trace_frames' in bound[0] and 'query_trace' not in bound[0]
    assert 'query_trace' in bound[1]
    assert [call['tool'] for call in result['tool_calls']]==['find_trace_frames','query_trace']
    assert 'Trace 快查实测' in result['reply'] and '200' in result['reply']


def test_frame_set_recovers_from_invalid_sql_and_displays_counts(service,investigation,fake_model,monkeypatch):
    from perfsage.workbench import chat_intent
    async def classify(model,message,history,context):
        return chat_intent.Decision('report',message,investigation['job'])
    monkeypatch.setattr(chat_intent,'classify',classify)
    _,browser,headers,_=client(service)
    install,AI=fake_model
    def query(key,sql):
        return AI(content='',tool_calls=[dict(id=key,name='query_frame_set',args=dict(
            observation_ids=['observation-500'],reason='按帧复核',sql=sql))])
    install([AI(content='',tool_calls=[dict(id='find',name='find_trace_frames',args=dict(side='target'))]),
             query('invalid','SELECT missing_ns FROM states'),
             query('fixed','SELECT count(*) AS segment_count, coalesce(sum(end_ns-start_ns),0) AS duration_ns FROM states'),
             AI(content='{{M1}}')])
    res=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,json=dict(
        message='各帧实际运行多久，查看调度段数',history=[],selected_job_id=investigation['job']))
    assert res.status_code==200,res.text
    result=res.json()
    assert [call['status'] for call in result['tool_calls']]==['succeeded','failed','succeeded']
    assert 'segment_count | duration' in result['reply']
    assert re.search(r'\) \| \d+ \| [\d.]+ ms',result['reply'])


def test_unpinned_report_only_excludes_source_tools(service,investigation,fake_model,monkeypatch):
    _,browser,headers,_=client(service)
    install,AI=fake_model
    model=install([AI(content='只根据已有报告作答。')])
    bound=[]
    def bind(self,tools,**kwargs):
        bound.append({t.name for t in tools})
        return self
    monkeypatch.setattr(type(model),'bind_tools',bind)
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,json=dict(
        message='只看报告，挑一帧说明',selected_job_id=investigation['job']))
    assert response.status_code==200,response.text
    assert bound and not set.union(*bound).intersection({'find_trace_frames','query_trace','verify_trace_sources'})


def test_single_report_question_can_verify_frame_without_explicit_trace_keyword(service,investigation,fake_model,monkeypatch):
    from perfsage.workbench import chat_intent
    _,browser,headers,_=client(service)
    job=investigation['job']
    async def classify(model,message,history,context):
        return chat_intent.Decision('report',message,job)
    monkeypatch.setattr(chat_intent,'classify',classify)
    install,AI=fake_model
    install([AI(content='',tool_calls=[dict(id='measure',name='trace_scheduler',
             args=dict(observation_id='observation-500',reason='核实调度覆盖'))]),
             AI(content='{{M1}}')])
    response=browser.post('/api/workbench/v1/chat?stream=false',headers=headers,json=dict(
        message='VSync 500 的调度覆盖如何？',selected_job_id=job))
    assert response.status_code==200,response.text
    result=response.json()
    assert 'Trace 快查实测' in result['reply'] and 'VSync 500' in result['reply']
    assert [call['tool'] for call in result['tool_calls']]==['read_report','trace_scheduler']


@pytest.mark.parametrize('finish',['length','empty'])
def test_card_recovers_incomplete_model_answer_without_repeating_tools(service,fake_model,finish):
    import hashlib
    app,browser,headers,project=client(service)
    job,path=publish(app.state.store,project,'e',html([card(10,3)]))
    install,AI=fake_model
    draft=AI(content='未完成的推测[1]',response_metadata=dict(finish_reason='length')) if finish=='length' else AI(content='')
    install([draft,AI(content='帧卡记录布局负载[1]。')])
    response=browser.post('/api/workbench/v1/chat',headers=headers,json=dict(
        message='原因呢？',selected_job_id=job,report_frame=dict(
        revision=hashlib.sha256(path.read_bytes()).hexdigest(),section='report',side='target',index=0)))
    events=[json.loads(line) for line in response.text.splitlines()]
    assert events[-1]['type']=='result',events[-1]
    result=events[-1]['result']
    assert result['reply']=='帧卡记录布局负载[1]。'
    assert [c['tool'] for c in result['tool_calls']]==['read_report']
    assert sum(e.get('phase')=='waiting_model' for e in events)==2


def test_saved_nested_lock_keeps_actual_wait_separate_from_owner_marker():
    from perfsage.workbench.report_index import _frame_causes
    detail=dict(evidence='锁等待',lock_events=[dict(start_ns=40,blocking_from='void A.load(int)',
        owner_reported_name='worker',owner_reported_id='17')],wait_intervals_ns=[dict(start_ns=45,end_ns=61)],
        blocking_chain=[dict(thread_id=31,owner_source='wakeup_edge',
            result=dict(thread_id=31,states_ns=dict(running=12000,runnable=1000)))])
    row=card(30,2)
    row['target']['analysis_results'][0]['merged_explanations']=[detail]
    text=_frame_causes(dict(frame_card=row,thread_id=20,side='target'),30)
    for fact in ['布局','[45, 61)','标记起点 40 ns','A.load','worker（原始 ID 17）',
                 '唤醒关联调度 TID 31','不证明','running 0.012 ms','runnable 0.001 ms']:
        assert fact in text


def test_excessive_citations_are_repairable_without_raising_the_limit():
    from perfsage.workbench.contracts import WorkbenchError
    refs=ReportReferences()
    refs.register(dict(status='ready',job_id='j',excerpts=[dict(text=str(i)) for i in range(25)]),'why')
    reply=''.join(f'[{i}]' for i in range(1,26))
    with pytest.raises(WorkbenchError,match='最多 24 条') as repair:
        refs.finish(reply,repair_scope=True)
    assert repair.value.code=='invalid_report_citation'
    with pytest.raises(WorkbenchError,match='最多 24 条') as final:
        refs.finish(reply)
    assert final.value.code=='agent_budget_exceeded'


@pytest.mark.parametrize('section,platform',[('report','aosp'),('harmony','鸿蒙'),('guest','卓易通客体')])
def test_rows_pairing_citations_and_followup(reports,section,platform):
    app,_,_,project,*_=reports
    store=app.state.store
    rows=[card(10,3),card(10,8,source='B'),card(20,12,match=False),card(30,7,name='其他')]
    job,_=publish(store,project,'e',html(rows,section))
    permissions=[]
    session=ReportQuerySession(store,lambda *args:permissions.append(args))
    try:
        refs=ReportReferences()
        result=session.read(job,'调查',document=dict(frames=dict(cause='布局',metric='自定义负载',side='target')))
        page=refs.register(result,'调查')['frame_page']
        assert page['changes']=={'增加':1,'减少':1}
        assert page['confirmed']==2
        assert page['groups']==[(platform,'操作甲',3)]
        assert [r['delta'] for r in page['rows']]==[None,'3','-2']
        answer=refs.finish('调查结果 {{F1}}')
        assert '| 20 | 12 | — | — | — | 操作甲 | [1]' in answer['reply']
        assert '仅供参考的基线' in answer['sources'][0]['text']
        assert f'10（{platform} B） | 8 | 11 | 5 | 3 | 操作甲 | [2]' in answer['reply']
        validate_sources(answer['sources'])
        validate_context(answer['inquiry_context'])
        assert '布局' in answer['inquiry_context']['question']
        for entry in answer['sources']:
            assert session.read(job,'复查',entry['excerpt_id'])['excerpts'][0]['text']==entry['text']
        baseline=session.read(job,'基线',document=dict(frames=dict(side='baseline',metric='custom')))
        assert baseline['frame_page']['rows'][0]['value']==5
        assert baseline['frame_page']['confirmed']==0
        assert session.read(job,'复查',baseline['excerpts'][0]['excerpt_id'])['excerpts']==baseline['excerpts']
        assert permissions==[(project['id'],'report.read')]*6
        billed=session.bytes_read
        repeated=session.read(job,'同轮复查',entry['excerpt_id'])
        repeated['excerpts'].clear()
        assert session.read(job,'并行复查',entry['excerpt_id'])['excerpts'][0]['text']==entry['text']
        assert session.bytes_read==billed and permissions==[(project['id'],'report.read')]*8
    finally:
        session.close()


def test_platform_and_cursor_do_not_join_by_vsync(reports):
    app,_,_,project,*_=reports
    store=app.state.store
    job,_=publish(store,project,'e',html([card(i,i) for i in range(25)],'guest')+html([card(1,42)],'harmony'))
    session=ReportQuerySession(store,lambda *_:None)
    try:
        page=session.read(job,'调查',document=dict(frames={}))['frame_page']
        assert page['total']==26 and page['next_offset']==20
        assert page['rows'][0]['platform']=='鸿蒙'
        last=session.read(job,'调查',document=dict(frames=dict(offset=20)))['frame_page']
        assert len(last['rows'])==6 and last['next_offset'] is None
        unknown=session.read(job,'调查',document=dict(frames=dict(platform='卓易通',metric='缺失')))
        assert unknown['status']=='invalid_query' and 'custom' in unknown['available']
        counts=session.read(job,'调查',document=dict(frames=dict(metric='count',group_by='cause',side='target')))
        refs=ReportReferences()
        refs.register(counts,'调查')
        answer=refs.finish('{{F1}}')
        assert '| 卓易通客体 | 布局 | 25 | [1]' in answer['reply']
        assert '| 鸿蒙 | 布局 | 1 | [2]' in answer['reply']
    finally:
        session.close()


def test_secondary_metric_keeps_original_order_and_scope(reports):
    app,_,_,project,*_=reports
    rows=[card(31,2),card(42,10)]
    rows[0]['target']['metrics'][0]['value']=99
    job,_=publish(app.state.store,project,'e',html(rows))
    session=ReportQuerySession(app.state.store,lambda *_:None)
    try:
        refs=ReportReferences()
        for metric in ('impact_ms','custom'):
            query=dict(side='target',cause='布局',metric=metric,sort='value')
            refs.register(session.read(job,'调查',document=dict(frames=query)),'按影响排序')
        answer=refs.finish('前一条 {{F1:1}}')
        assert '| 42 | 10 | 43 | 5 | 5 | 12 | 操作甲 | [1]' in answer['reply']
        assert '99' not in answer['reply']
        assert 'VSync 42' in answer['inquiry_context']['question']
        assert 'metric=impact_ms' in answer['inquiry_context']['question']
        assert '操作甲' in answer['inquiry_context']['question']
        assert len(answer['sources'])==1
    finally:
        session.close()
