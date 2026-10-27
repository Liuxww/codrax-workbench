"""Named-cause investigations pick saved maximum impact, never frame wall duration."""
import asyncio
from contextlib import asynccontextmanager
import hashlib
import json

import pytest

from perfsage.vnext.result_store import ResultReader,write_result
from perfsage.workbench import agent_chat
from perfsage.workbench.agent_frame_scope import query_frame,resolve_frame,selection_notice
from perfsage.workbench.report_index import backfill
from perfsage.workbench.report_query_session import ReportQuerySession
from test_vsync_inquiry import frames
from test_report_followups import reports
from test_workbench_app import service
from test_agent_chat import fake_model,MODEL


@pytest.fixture
def view_frames(cause_frames):
    app,_,_,job,path=cause_frames
    value=ResultReader(path).read()
    row=value['findings'][0]
    row['scope']['do_frame_vsync_id']=641508
    row['native_frame_explanations'].append(dict(root_cause='视图创建/布局膨胀占用关键帧',
        root_cause_id='android_rv_create',impact_duration_ns=13,
        trace_markers=[dict(thread_id=row['thread_id'],start_ns=20,end_ns=40,name='RV CreateView')]))
    write_result(path,value)
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE artifacts SET sha256=? WHERE job_id=? AND name=?',
            (hashlib.sha256(path.read_bytes()).hexdigest(),job,'analysis.json'))
    backfill(app.state.store,job)
    return cause_frames


def test_natural_frame_and_component_name_select_saved_view_cause(view_frames):
    from perfsage.workbench.agent_frame_scope import requested_vsync
    app,_,_,job,_=view_frames
    message='用perf mcp深入分析一下641508这一帧的视图创建的原因'
    q=ReportQuerySession(app.state.store,lambda *a:None)
    async def read(*args,**kwargs):return q.read(*args,**kwargs)
    try:
        result=asyncio.run(query_frame(read,job,message,requested_vsync(message)))
        assert result['status']=='ready'
        assert result['observations'][0]['vsync_id']==641508
        assert result['observations'][0]['cause_scope']['cause_key']=='mechanism:android_rv_create'
        assert result['frame_selection']['method']=='explicit_frame'
    finally:q.close()


def test_component_alias_ambiguity_requires_clarification():
    import sqlite3
    from perfsage.workbench.report_cause_index import initialize,select
    with sqlite3.connect(':memory:') as db:
        initialize(db)
        db.executemany('INSERT INTO cause_aliases VALUES(?,?)',[
            ('视图创建/布局膨胀','mechanism:android_rv_create'),
            ('视图创建/另一机制','mechanism:other')])
        result,frames=select(db,'深入分析视图创建的原因','深入分析视图创建的原因',[],[],automatic=True)
        assert result['status']=='clarification_required' and frames is None


@pytest.fixture
def cause_frames(frames):
    app,_,_,job,path=frames
    value=ResultReader(path).read()
    for index,row in enumerate(value['findings']):
        row['native_frame_explanations']=[dict(root_cause='原始布局解释 '+str(index),root_cause_id='harmony_dirty_layout',
            impact_duration_ns=(index+1)*1000,evidence='保存的布局阶段证据',impact_admission='admitted',
            trace_markers=[dict(thread_id=row['thread_id'],start_ns=row['start_ns'],end_ns=row['end_ns'],name='布局')])]
    # A long frame is not automatically the most affected cause frame.
    value['findings'][0].update(end_ns=100000)
    # The final quantified candidate is in another Trace and has a valid ID.
    value['findings'][-1]['scope']['vsync_id']=999
    value['findings'][-1]['source_id']='source-b'
    write_result(path,value)
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE artifacts SET sha256=? WHERE job_id=? AND name=?',(hashlib.sha256(path.read_bytes()).hexdigest(),job,'analysis.json'))
    backfill(app.state.store,job)
    return frames


@pytest.mark.parametrize('message,deep',[
    ('进一步调查',False),('进一步分析',False),('解释脏节点刷新及布局',False),
    ('深度分析脏节点刷新及布局',True),('进一步调查根因“脏节点刷新及布局”',True),
    ('进一步分析脏节点刷新及布局 的问题',True),
    ('深度分析 vsync ID 2651',True),('不用MCP，只根据报告深度分析脏节点刷新及布局',False),
])
def test_only_scoped_deep_intent_enables_tools(message,deep):
    assert agent_chat.needs_investigation(message)==deep


def test_largest_saved_impact_across_sources_and_explicit_frame_override(cause_frames,monkeypatch):
    app,_,_,job,_=cause_frames
    monkeypatch.setattr(ResultReader,'iter_findings',lambda *a,**k:pytest.fail('request scanned raw saved findings'))
    q=ReportQuerySession(app.state.store,lambda *a:None)
    try:
        result=q.read(job,'深度分析脏节点刷新及布局',filters={'cause':'深度分析脏节点刷新及布局'})
        assert result['frame_selection']['candidate_count']==6
        assert result['frame_selection']['impact_ns']==6000
        assert result['observations'][0]['vsync_id']==999 and result['observations'][0]['source_id']=='source-b'
        assert len(result['excerpts'])==2 and '原始布局解释 5' in result['excerpts'][1]['text']
        assert 'vsync ID 999' in selection_notice(result) and '6 帧' in selection_notice(result)
        explicit=q.read(job,'指定较小帧',filters={'cause':'脏节点刷新及布局','vsync_id':2649})
        assert explicit['observations'][0]['vsync_id']==2649 and explicit['frame_selection']['method']=='explicit_frame'
        assert selection_notice(explicit)==''
        # Supplementary cause excerpts must not create duplicate frame records.
        assert len(q.read(job,'按线程查',filters={'thread_id':7})['excerpts'])==5
        same=q.read(job,'重取',result['excerpts'][1]['excerpt_id'])
        assert same['excerpts'][0]['text']==result['excerpts'][1]['text']
        assert q.bytes_read==0
    finally:q.close()


def test_named_cause_query_reuses_shared_frame_resolution(cause_frames):
    app,_,_,job,_=cause_frames;q=ReportQuerySession(app.state.store,lambda *a:None)
    async def read(*args,**kwargs):return q.read(*args,**kwargs)
    try:
        result=asyncio.run(query_frame(read,job,'深度分析根因“脏节点刷新及布局”',None))
        assert resolve_frame(result,{})['frame']['vsync_id']==999
        explicit=asyncio.run(query_frame(read,job,'深度分析根因“脏节点刷新及布局”，vsync ID 2649',2649))
        assert resolve_frame(explicit,{})['frame']['vsync_id']==2649
    finally:q.close()


def test_ambiguous_cause_or_unmeasured_impact_does_not_invent_selection(cause_frames):
    app,_,_,job,_=cause_frames;q=ReportQuerySession(app.state.store,lambda *a:None)
    try:
        assert q.read(job,'两条',filters={'cause':'脏节点刷新及布局与保存的布局结论'})['status']=='clarification_required'
        result=q.read(job,'原始首因未量化',filters={'cause':'保存的布局结论'})
        assert result['status']=='clarification_required' and '时长均未保存' in result['message']
    finally:q.close()


def test_final_answer_always_identifies_automatic_frame(cause_frames,fake_model,monkeypatch):
    app,_,_,job,_=cause_frames;q=ReportQuerySession(app.state.store,lambda *a:None)
    async def resources():return dict(selected_job_id=job,jobs=[dict(id=job)],authorized_trace_sources=[
        dict(asset_id='asset-b',path='G:/codrax_test/synthetic.sys',name='selected.sys',sha256='b'*64)])
    async def read(*args,**kwargs):return q.read(*args,**kwargs)
    @asynccontextmanager
    async def tools(*a,**k):yield []
    monkeypatch.setattr('perfsage.workbench.agent_mcp.tools_for_turn',tools)
    install,AI=fake_model;install([AI(content='{"status":"insufficient","event_ids":[],"notes":[]}')])
    config=agent_chat.validate_config(dict(enabled=True,mcp_servers={'perf':dict(type='stdio',command='synthetic',args=[],read_only=True,allowed_tools=['convert_hitrace_to_sqlite'])}))
    async def run():return [event async for event in agent_chat.reply(config,MODEL,'深度分析脏节点刷新及布局',[],'inquiry',
        dict(list_resources=resources,read_report=read,get_trace_source=lambda **k:None),lambda:None)]
    try:events=asyncio.run(run())
    finally:q.close()
    assert events[-1]['type']=='result'
    reply=events[-1]['result']['reply']
    assert reply.startswith('可指定vsync ID') and 'vsync ID 999' in reply and 'selected.sys' in reply
    assert any(event.get('phase')=='selecting_frame' for event in events)


@pytest.mark.parametrize('repair',[False,True])
@pytest.mark.parametrize('natural',[False,True])
def test_model_hitrace_query_reuses_selected_frame_and_inline_evidence(view_frames,fake_model,monkeypatch,repair,natural):
    from langchain_core.tools import StructuredTool
    app,_,_,job,_=view_frames;q=ReportQuerySession(app.state.store,lambda *a:None)
    message='用perf mcp深入分析一下641508这一帧的视图创建的原因' if natural else '进一步分析脏节点刷新及布局 的问题'
    filters={'vsync_id':641508,'cause':'视图创建/布局膨胀'} if natural else {'cause':'脏节点刷新及布局'}
    async def resources():return dict(selected_job_id=job,jobs=[dict(id=job)],authorized_trace_sources=[
        dict(asset_id='asset-b',path='G:/codrax_test/synthetic.sys',name='selected.sys',sha256=('a' if natural else 'b')*64)])
    async def read(*args,**kwargs):return q.read(*args,**kwargs)
    received=[]
    selected=q.read(job,'定位',filters=filters)['observations'][0]
    async def convert_hitrace_to_sqlite(trace_path:str):
        """Convert the authorized Trace."""
        return dict(sqlite_path='G:/codrax_test/source.db')
    async def query_metrics(sqlite_path:str,indicators:list,start_ms:float,end_ms:float,indicator_params:dict):
        """Query a selected HiTrace window."""
        received.append(dict(indicators=indicators,start_ms=start_ms,end_ms=end_ms,indicator_params=indicator_params))
        scope=indicator_params['cold_launch_hitrace_calltree']['_evidence_scope'];marker=scope['event_roots'][0]
        return dict(hitrace_evidence=dict(schema='cause-event-evidence/1',scope={k:v for k,v in scope.items() if k!='event_roots'},
            bindings=[dict(index=0,event_id='e1',start_ns=marker['start_ns'],end_ns=marker['end_ns'])],unbound=[],coverage='full',status='ready',events=[
                dict(event_id='e1',parent_id='e0',name='FlushLayoutTask > Measure',start_ns=marker['start_ns'],end_ns=marker['end_ns'],
                     wall_overlap_ns=str(int(marker['end_ns'])-int(marker['start_ns'])))]))
    @asynccontextmanager
    async def tools(*a,**k):yield [('perf',StructuredTool.from_function(coroutine=fn,name=fn.__name__),20)
        for fn in (convert_hitrace_to_sqlite,query_metrics)]
    monkeypatch.setattr('perfsage.workbench.agent_mcp.tools_for_turn',tools)
    install,AI=fake_model;indicator='cold_launch_hitrace_calltree'
    responses=[AI(content='',tool_calls=[dict(name=agent_chat.remote_tool_name('perf','convert_hitrace_to_sqlite'),id='convert',
        args=dict(trace_path='G:/codrax_test/synthetic.sys'))]),
        AI(content='',tool_calls=[dict(name=agent_chat.remote_tool_name('perf','query_metrics'),id='hitrace',
        args=dict(sqlite_path='G:/codrax_test/source.db',indicators=[indicator],start_ms=0,end_ms=1000000,
            indicator_params={indicator:dict(thread_id=999999,windows='[]')}))]),
        AI(content='{"status":"refined","event_ids":["e1"],"notes":[]}')]
    if repair:responses.insert(-1,AI(content='{"status":"refined","event_ids":["e999"],"notes":[],"root_cause":"IO"}'))
    install(responses)
    config=agent_chat.validate_config(dict(enabled=True,mcp_servers={'perf':dict(type='stdio',command='synthetic',
        args=[],read_only=True,allowed_tools=['query_metrics','convert_hitrace_to_sqlite'])}))
    async def run():return [event async for event in agent_chat.reply(config,MODEL,message,[],
        'inquiry',dict(list_resources=resources,read_report=read,get_trace_source=lambda **k:None),lambda:None)]
    try:
        selected=q.read(job,'定位',filters=filters)['observations'][0]
        events=asyncio.run(run())
    finally:q.close()
    assert len(received)==1
    assert received[0]['start_ms']==selected['start_ns']/1e6 and received[0]['end_ms']==selected['end_ns']/1e6
    assert received[0]['indicator_params'][indicator]['thread_id']==selected['thread_id']
    assert events[-1]['type']=='result'
    if not natural:assert 'vsync ID 999' in events[-1]['result']['reply']
    else:
        assert '视图创建/布局膨胀' in events[-1]['result']['reply']
        assert [e['call']['tool'] for e in events if e['type']=='tool_call' and e['call']['kind']=='mcp' and e['call']['status']=='succeeded']==['convert_hitrace_to_sqlite','query_metrics']
    assert 'FlushLayoutTask > Measure' in events[-1]['result']['reply']
    assert not any(event['type']=='text' for event in events)
    assert sum(event.get('phase')=='waiting_model' for event in events)==(4 if repair else 3)


def test_global_maximum_beyond_first_page_ties_and_unknowns(frames):
    app,_,_,job,path=frames
    value=ResultReader(path).read();template=value['findings'][0];rows=[]
    for i in range(40):
        row=dict(template,observation_id='many-'+str(i),start_ns=i*100,end_ns=i*100+50,
                 scope={'vsync_id':1000+i,'application':'synthetic'})
        row['native_frame_explanations']=[dict(root_cause='布局',root_cause_id='harmony_dirty_layout',impact_duration_ns=i*100)]
        rows.append(row)
    rows[-1]['native_frame_explanations'][0]['impact_duration_ns']=None
    # Same physical cause representation twice: take the greater saved value,
    # never sum overlapping explanations to invent a new maximum.
    rows[-3]['native_frame_explanations'].append(dict(root_cause='同一布局补充',root_cause_id='harmony_dirty_layout',impact_duration_ns=3800))
    value['findings']=rows;write_result(path,value)
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE artifacts SET sha256=? WHERE job_id=? AND name=?',(hashlib.sha256(path.read_bytes()).hexdigest(),job,'analysis.json'))
    backfill(app.state.store,job)
    q=ReportQuerySession(app.state.store,lambda *a:None)
    try:
        result=q.read(job,'深度分析脏节点刷新及布局',filters={'cause':'脏节点刷新及布局'})
        assert result['observations'][0]['vsync_id']==1037
        assert result['frame_selection']['candidate_count']==40 and result['frame_selection']['ties']==2
        assert result['frame_selection']['impact_ns']==3800 and result['frame_selection']['unknown_impact_count']==1
        assert '同值' not in selection_notice(result) or '相同' in selection_notice(result)
        assert '未保存影响时长' in selection_notice(result)
    finally:q.close()


@pytest.mark.parametrize('endpoint',['/agent/chat','/chat'])
@pytest.mark.parametrize('natural',[False,True])
def test_http_default_scope_is_resolved_before_raw_trace_grants(view_frames,monkeypatch,endpoint,natural):
    from test_vsync_inquiry import inquiry_client
    app,_,_,job,_=view_frames;browser,headers=inquiry_client(app);observed=[]
    sha=('a' if natural else 'b')*64
    def grants(store,authorize,attachments,job_id,cancelled,*,source_identity):
        assert source_identity=={'kind':'content_sha256','key':sha}
        observed.append(source_identity)
        return {'asset-b':dict(asset_id='asset-b',dataset_id='dataset-synthetic',path='G:/codrax_test/synthetic.sys',
            sha256=sha,source_identity=source_identity,fingerprint=[0,0,0,0],name='selected.sys')}
    # No model/MCP is started: this probe checks the actual HTTP preflight and
    # exact source grant arguments, then returns a synthetic dispatch receipt.
    async def isolated(config,model,message,history,mode,handlers,check,**kwargs):
        assert len(kwargs['trace_paths'])==1
        yield dict(type='result',result=dict(provider='langchain',reply='synthetic dispatch'))
    monkeypatch.setattr('perfsage.workbench.agent_trace_sources.trace_grants',grants)
    monkeypatch.setattr('perfsage.workbench.agent_process.reply',isolated)
    value=dict(message='用perf mcp深入分析一下641508这一帧的视图创建的原因' if natural else '深度分析脏节点刷新及布局',selected_job_id=job)
    if endpoint=='/agent/chat':value['mode']='inquiry'
    response=browser.post('/api/workbench/v1'+endpoint+'?stream=true',headers=headers,json=value)
    assert response.status_code==200,response.text
    events=[json.loads(line) for line in response.text.splitlines()]
    assert observed
    if not natural:assert any('vsync ID 999' in e.get('message','') for e in events)
    assert events[-1]['type']=='result'


def test_explicit_new_cause_never_falls_back_to_an_old_topic(cause_frames):
    app,_,_,job,_=cause_frames
    q=ReportQuerySession(app.state.store,lambda *a:None,job,'深度分析脏节点刷新及布局')
    try:
        text='进一步分析根因“未保存的新问题”'
        assert q.read(job,text,filters={'cause':text})['status']=='not_found'
        text='进一步分析这个根因'
        assert q.read(job,text,filters={'cause':text})['observations'][0]['vsync_id']==999
    finally:q.close()


def test_cause_excerpt_does_not_serialize_structured_trace_evidence():
    from perfsage.workbench.report_cause_index import saved_causes
    value=dict(hypotheses=[dict(cause='已保存首因',status='supported',evidence={'large_trace_population':[1]*10000})])
    assert list(saved_causes(value))[0]['evidence'] is None
