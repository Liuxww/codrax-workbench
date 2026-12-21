import json

import pytest

from perfsage.workbench.report_query_session import ReportQuerySession
from perfsage.workbench.report_references import ReportReferences, validate_context, validate_sources
from test_report_followups import publish, reports
from test_workbench_app import service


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
