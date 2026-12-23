import json

import pytest

from perfsage.workbench.report_query_session import ReportQuerySession
from perfsage.workbench.report_references import ReportReferences, validate_context, validate_sources
from test_report_followups import publish, reports
from test_workbench_app import service
from test_agent_chat import fake_model
from test_inquiry_lightweight import client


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


@pytest.mark.parametrize('section,side,index,expected',[
    ('report','target',1,'目标 B VSync 10'), ('harmony','baseline',0,'基线 A VSync 80'),
    ('guest','target',1,'卓易通客体')])
def test_frame_chat_reopens_exact_card_on_each_turn(service,fake_model,section,side,index,expected):
    import hashlib
    app,browser,headers,project=client(service)
    report=html([card(10,3),card(10,8,source='B',match=False)],section)
    if section=='guest':
        report=html([card(10,1),card(10,2)],'harmony')+report
    job,path=publish(app.state.store,project,'e',report)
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
        assert page['changes']=={'增加':2,'减少':1}
        assert page['groups']==[(platform,'操作甲',3)]
        assert [r['delta'] for r in page['rows']]==['7','3','-2']
        answer=refs.finish('调查结果 {{F1}}')
        assert '| 20 | 12 | 21 | 5 | 7 | 操作甲 | [1]' in answer['reply']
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
