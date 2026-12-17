"""Published report details stay available independently of summary/index versions."""
import base64
import gzip
import json

import pytest

from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.report_answers import ReportExcerpts
from perfsage.workbench.report_query_session import ReportQuerySession
from perfsage.workbench.report_references import ReportReferences, validate_context, validate_sources
from test_agent_chat import MODEL, fake_model
from test_report_followups import reports, publish
from test_workbench_app import service


def embedded(data):
    return '<script>const REPORT_DATA = '+json.dumps(data,ensure_ascii=False)+';</script>'


def test_legacy_priority_document_search_and_citation(reports):
    import hashlib
    from perfsage.vnext.result_store import write_result
    app,_,_,project,*_=reports
    store=app.state.store
    old='worker（TID 42，等待结束处唤醒推导）：CPU调度延迟；优先级 0，Runnable 2.00 ms'
    job,path=publish(store,project,'e',embedded(dict(frame=dict(evidence=old),overview=dict(text='摘要'+old))))
    root=dict(thread_id=42,status='supported',observed_ns=2000000,priority_detail=dict(selected_priority=27))
    cause=dict(evidence=old,blocking_chain=[dict(thread_id=42,root_cause=root)])
    source=path.with_suffix('.json')
    write_result(source,dict(findings=[dict(observation_id='obs',frame_card=dict(target=dict(analysis_results=[cause])))]))
    with store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?)',
                   ('artifact-analysis',job,project['id'],'analysis.json',str(source),'application/json','report',
                    hashlib.sha256(source.read_bytes()).hexdigest()))
    query=ReportQuerySession(store,lambda *_:None)
    try:
        hits=query.read(job,'worker',document=dict(search='worker'))['excerpts']
        assert len(hits)==2
        for item in hits:
            assert '优先级 27，Runnable' in item['text']
            assert query.read(job,'引用',item['excerpt_id'])['excerpts']==[item]
    finally:query.close()


def test_document_search_table_new_fields_and_reference(reports):
    app,_,_,project,*_=reports
    table='<table><tr><th>执行</th><th>已观测丢帧（目标 / 基线）</th></tr><tr><td>1.1.1.1</td><td>5 / 2</td></tr></table>'
    job,path=publish(app.state.store,project,'d',embedded(dict(overview=dict(details_html=table),
        future_field={'nested.key':[False,None,{'new_measure':1234567890123456789}]})))
    auth=[]
    query=ReportQuerySession(app.state.store,lambda *args:auth.append(args))
    try:
        assert not ReportExcerpts('1.1.1.1').terms
        result=query.read(job,'明细',document=dict(search='1.1.1.1'))
        refs=ReportReferences()
        first=refs.register(result,'明细')['excerpts'][0]
        assert '已观测丢帧' in first['text'] and '5 / 2' in first['text']
        assert '1.1.1.1' in first['text'] and '<td>' not in first['text']
        answer=refs.finish('已观测 5 / 2 [1]')
        validate_context(answer['inquiry_context'])
        validate_sources(answer['sources'])
        values=query.read(job,'新数据',document=dict(path='report.future_field.nested~1key'))
        assert [e['text'].split('=')[-1] for e in values['excerpts']]==['false','null','1234567890123456789']
        assert query.read(job,'精确查',document={'search':'1.1.1.2'})['status']=='no_match'
        assert query.read(job,'1.1.1.1')['excerpts']==result['excerpts']
        assert auth==[(project['id'],'report.read')]*4
    finally:query.close()
    query=ReportQuerySession(app.state.store,lambda *_:None)
    try:
        assert query.read(job,'上次引用',first['excerpt_id'])['excerpts']==result['excerpts']
        assert query.read(job,'旧引用','a'*64+first['excerpt_id'][64:])['status']=='stale_reference'
        path.write_text('changed',encoding='utf-8')
        with pytest.raises(WorkbenchError,match='artifact_changed'):
            query.read(job,'上次引用',first['excerpt_id'])
    finally:query.close()


def test_platform_frames_and_lazy_evidence(reports):
    app,_,_,project,*_=reports
    body=''
    for platform,score in [('harmony',None),('guest',0.6183),('aosp',0.8777)]:
        frame=dict(target=dict(vsync_id=1689),baseline_match=dict(score=score,reference_only=platform=='guest'))
        data=json.dumps(dict(frame=dict(items=[frame])))
        blob=base64.b64encode(gzip.compress(json.dumps({'event':platform+' HotMethod'}).encode())).decode()
        body+=(f'<template data-platform-report="{platform}"><script type="application/json" data-platform-payload>{data}</script>'
               f'<script type="application/gzip" id="codrax-trace-window-0">{blob}</script></template>')
    job,_=publish(app.state.store,project,'d',body)
    query=ReportQuerySession(app.state.store,lambda *_:None)
    try:
        rows=query.read(job,'帧',document=dict(search='vsync_id=1689'))['excerpts']
        assert len(rows)==3
        assert len(query.read(job,'匹配',document=dict(path='*.frame.items.0.baseline_match'))['excerpts'])==6
        match=query.read(job,'匹配',document=dict(path='guest.frame.items.0.baseline_match'))['excerpts']
        assert match[0]['text'].endswith('score=0.6183') and match[1]['text'].endswith('reference_only=true')
        hit=query.read(job,'调用',document=dict(path='guest.codrax-trace-window-0',search='hotmethod'))['excerpts']
        assert len(hit)==1 and 'guest HotMethod' in hit[0]['text']
        assert query.read(job,'再查',hit[0]['excerpt_id'])['excerpts']==hit
        roots=query.read(job,'目录',document=dict(browse=True))['excerpts']
        assert [r['text'].split('.')[0] for r in roots]==['harmony','guest','aosp']
        children=query.read(job,'目录',document=dict(path='guest.frame.items.0',browse=True))['excerpts']
        assert len(children)==2 and 'baseline_match' in children[1]['text']
    finally:query.close()


def test_paging_long_value_redaction_and_startup(reports):
    app,_,_,project,*_=reports
    data={'rows':list(range(41)), 'long':'前'*1578+'BoundaryMatch'+'后'*66500+'最后',
          'url':'https://example.invalid/private','file':r'C:\secret\file.txt'}
    body='<h1>问题</h1><p>private-request</p><h1>回答</h1><p>启动回答</p>'+embedded(data)
    body+='<script>const startupViews={"duration_ms":23.4};document.querySelectorAll("x");</script>'
    job,_=publish(app.state.store,project,'d',body)
    query=ReportQuerySession(app.state.store,lambda *_:None)
    try:
        page=query.read(job,'列表',document=dict(path='report.rows'))
        assert page['next_offset']==24 and page['truncated']
        rest=query.read(job,'列表',document=dict(path='report.rows',offset=page['next_offset']))
        assert not rest['truncated'] and len(rest['excerpts'])==17
        assert rest['excerpts'][0]['text']=='report.rows.24=24'
        for word in ('BoundaryMatch','最后','启动回答','duration_ms=23.4'):
            hits=query.read(job,'查找',document=dict(search=word))['excerpts']
            assert hits and all(len(e['text'])<=1600 and word in e['text'] for e in hits)
        for word in ('private-request','secret','example.invalid','querySelectorAll'):
            assert query.read(job,'查找',document=dict(search=word))['status']=='no_match'
    finally:query.close()


def test_chat_uses_document_then_reopens_citation(reports,fake_model):
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    original,_,_,project,*_=reports
    job,_=publish(original.state.store,project,'d',embedded(dict(frame=dict(items=[
        dict(target=dict(vsync_id=1689),baseline_match=dict(score=0.6183))]))))
    app=create_app(original.state.store.root,hosts=('testserver',),origins=('http://testserver',),
                   assistant_model=MODEL,agent_chat=dict(enabled=True,report_harness='langchain'))
    install,AI=fake_model
    with TestClient(app) as client:
        origin={'Origin':'http://testserver'}
        login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers=origin).json()
        headers=dict(origin,**{'X-CSRF-Token':login['csrf']})
        def call(**args):
            return AI(content='',tool_calls=[dict(name='read_report',args=dict(job_id=job,question='匹配分数',**args),id='lookup'+str(len(args)))])
        install([call(search='vsync_id=1689'),call(path='report.frame.items.0.baseline_match',browse=True),AI(content='匹配分数 0.6183 [2]')])
        body=dict(message='报告中 1689 帧匹配分数是多少',selected_job_id=job)
        result=client.post('/api/workbench/v1/chat?stream=false',json=body,headers=headers)
        assert result.status_code==200,result.text
        saved=result.json()
        assert 'score=0.6183' in saved['sources'][0]['text']
        install([call(excerpt_id=saved['sources'][0]['excerpt_id']),AI(content='匹配分数 0.6183 [1]')])
        again=client.post('/api/workbench/v1/chat?stream=false',headers=headers,json=dict(
            body,message='再核对一下[2]',inquiry_context=saved['inquiry_context']))
        assert again.status_code==200,again.text
        assert again.json()['sources'][0]['text']==saved['sources'][0]['text']


def test_missing_index_term_is_not_overview_and_incomplete_is_not_missing(reports):
    from perfsage.workbench.report_index import backfill
    app,_,_,project,*_=reports
    store=app.state.store
    body=embedded(dict(overview=dict(version_comparison=dict(target_frame_count=23)),new_section='FutureMetric'))
    job,_=publish(store,project,'d',body)
    for indexed in (False,True):
        if indexed:backfill(store,job)
        session=ReportQuerySession(store,lambda *_:None)
        try:
            assert session.read(job,'FutureMetric')['status']=='no_match'
            assert session.read(job,'查询',document=dict(search='FutureMetric'))['status']=='ready'
        finally:session.close()
    job,_=publish(store,project,'e','<script>const REPORT_DATA = {"unfinished": [</script>')
    session=ReportQuerySession(store,lambda *_:None)
    try:
        assert session.read(job,'查询',document=dict(search='anything'))['status']=='incomplete'
    finally:session.close()
