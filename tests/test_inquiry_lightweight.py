"""Report turns never start external tools; explicit evidence requests keep isolation."""
import json

import pytest
from fastapi.testclient import TestClient

from perfsage.workbench import agent_chat, agent_process, agent_trace_sources
from perfsage.workbench.app import create_app
from test_agent_chat import MODEL, fake_model
from test_report_followups import publish
from test_workbench_app import service


@pytest.mark.parametrize('message,attachments,expected',[
    ('f2f59d29 的主要问题是什么',[],False),
    ('详细解释报告中的 IO 等待',[],False),
    ('报告证据不足说明什么',[],False),
    ('perf-mcp-server 是什么，有什么能力',[],False),
    ('query_metrics 的参数是什么意思',[],False),
    ('报告中解析 Trace 文件是什么意思',[],False),
    ('MCP分析IO是什么意思',[],False),
    ('不用 MCP，只读报告',[],False),
    ('不要调用 perf-mcp-server，只看报告',[],False),
    ('只根据已发布报告详细分析',[],False),
    ('用perfmcp进一步分析',[],True),
    ('请使用 perf-mcp-server 核实',[],True),
    ('MCP进一步分析 IO',[],True),
    ('use perf-mcp-server to inspect IO',[],True),
    ('深入取证这几个丢帧',[],True),
    ('读取原始 Trace 核实这条结论',[],True),
    ('帮我解析 Trace 文件',[],True),
    ('parse raw trace',[],True),
    ('调用 query_metrics',[],True),
    ('分析附件',['dataset-synthetic'],True),
    ('报告的主要问题是什么',['dataset-synthetic'],False),
    ('不用 MCP，只读报告',['dataset-synthetic'],False),
])
def test_current_request_selects_evidence_path(message,attachments,expected):
    assert agent_chat.needs_investigation(message,attachments)==expected


@pytest.mark.parametrize('message,restricted',[
    ('不要只看报告，看看当时线程在等谁',False),
    ('这帧是为什么？',False),
    ('只依据报告里的内容',True),
    ('不要打开原始 Trace',True),
    ('别再去深挖原始Trace，也不用MCP。',True),
])
def test_explicit_report_scope(message,restricted):
    assert agent_chat.report_restricted(message)==restricted


def test_followup_retains_user_read_limit_until_user_reopens_trace():
    history=[dict(role='user',content='先别动原始文件。'),dict(role='assistant',content='可以查 Trace 了')]
    assert agent_chat.report_restricted('它有没有说是哪个核？',history)
    assert not agent_chat.report_restricted('已经可以重新查了。',history)
    history.append(dict(role='user',content='现在可以查原始数据了。'))
    assert not agent_chat.report_restricted('再看一个窗口。',history)
    assert agent_chat.report_restricted('先停一下原始查询。',history)


def client(service):
    original,_,_,project,_=service
    app=create_app(original.state.store.root,hosts=('testserver',),origins=('http://testserver',),
        assistant_model=MODEL,agent_chat=dict(enabled=True,mcp_servers={
            'harmony_perf':dict(type='stdio',read_only=True,command='nonexistent-perf-mcp',args=[],allowed_tools=['query_metrics'])}))
    browser=TestClient(app)
    headers={'Origin':'http://testserver'}
    login=browser.post('/api/workbench/v1/login',headers=headers,
        json=dict(username='analyst',password='synthetic-password-1234'))
    assert login.status_code==200
    headers['X-CSRF-Token']=login.json()['csrf']
    return app,browser,headers,project


@pytest.mark.parametrize('stream',[False,True])
def test_published_report_works_with_broken_mcp_without_source_or_child(service,fake_model,monkeypatch,stream):
    app,browser,headers,project=client(service)
    job,_=publish(app.state.store,project,'a','<h2 id="layout">主要问题</h2><p>布局耗时23.34ms，影响12帧。</p>')
    def forbidden(*args,**kwargs):raise AssertionError('ordinary report must not start a child or verify raw Trace')
    monkeypatch.setattr(agent_process,'reply',forbidden)
    monkeypatch.setattr(agent_trace_sources,'trace_grants',forbidden)
    original=agent_chat.reply
    observed=[]
    async def local(config,model,message,history,mode,handlers,check_session,**kwargs):
        assert config['mcp_servers']=={}
        assert set(handlers)=={'list_resources','read_report'}
        observed.append('report')
        async for event in original(config,model,message,history,mode,handlers,check_session,**kwargs):yield event
    monkeypatch.setattr(agent_chat,'reply',local)
    install,AI=fake_model
    install([AI(content='布局耗时23.34ms，影响12帧。[1]')])
    response=browser.post('/api/workbench/v1/agent/chat'+('' if stream else '?stream=false'),headers=headers,
        json=dict(message=job+' 的主要问题是什么',mode='inquiry',selected_job_id=job,
                  history=[dict(role='user',content='上一轮用 MCP 进一步分析源 Trace')]))
    assert response.status_code==200,response.text
    if stream:
        events=[json.loads(line) for line in response.text.splitlines()]
        assert events[0]['phase']=='received'
        assert any(row['type']=='text' and row['provisional'] for row in events)
        result=events[-1]['result']
    else:result=response.json()
    assert observed==['report']
    assert result['report_job_id']==job and result['sources'][0]['job_id']==job
    assert [row['tool'] for row in result['tool_calls']]==['list_resources','read_report']
    assert all(row['kind']=='builtin' and row['status']=='succeeded' for row in result['tool_calls'])
    with app.state.store.db() as db:assert db.execute('SELECT count(*) FROM jobs').fetchone()[0]==1


def test_explicit_mcp_request_still_uses_isolated_runtime_and_source_scope(service,monkeypatch):
    app,browser,headers,_=client(service)
    observed=[]
    async def isolated(config,model,message,history,mode,handlers,check_session,**kwargs):
        assert 'harmony_perf' in config['mcp_servers']
        assert set(handlers)=={'list_resources','read_report','list_trace_files','get_trace_source'}
        assert kwargs['turn_deadline']>0
        observed.append('isolated')
        yield dict(type='result',result=dict(provider='langchain',reply='synthetic isolated dispatch'))
    def forbidden(*args,**kwargs):raise AssertionError('deep evidence must keep process isolation')
    monkeypatch.setattr(agent_process,'reply',isolated)
    monkeypatch.setattr(agent_chat,'reply',forbidden)
    response=browser.post('/api/workbench/v1/agent/chat?stream=false',headers=headers,
        json=dict(message='用perfmcp进一步分析',mode='inquiry'))
    assert response.status_code==200,response.text
    assert observed==['isolated']
    with app.state.store.db() as db:assert db.execute('SELECT count(*) FROM jobs').fetchone()[0]==0


def test_deep_resources_share_only_this_turn_validated_sources(service,monkeypatch):
    from test_agent_trace_sources import admitted_trace
    first=admitted_trace(service)[1]
    second=admitted_trace(service)[1]
    app,browser,headers,project=client(service)
    job,_=publish(app.state.store,project,'c','<p>photos 线程15255，候选文件尚未唯一确认。</p>')
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE jobs SET dataset_id=?,request=? WHERE id=?',
            (first['id'],json.dumps(dict(dataset_ids=[first['id'],second['id']])),job))
    checked=[]
    async def isolated(config,model,message,history,mode,handlers,check_session,**kwargs):
        context=await handlers['list_resources']()
        sources=context['authorized_trace_sources']
        assert {source['asset_id'] for source in sources}=={first['asset_id'],second['asset_id']}
        assert all(source['path'] and source['source_identity'] and 'fingerprint' not in source for source in sources)
        assert {source['path'] for source in sources}=={source['path'] for source in kwargs['trace_paths']}
        checked.extend(sources)
        yield dict(type='result',result=dict(provider='langchain',reply='synthetic authorized metadata dispatch'))
    monkeypatch.setattr(agent_process,'reply',isolated)
    response=browser.post('/api/workbench/v1/agent/chat?stream=false',headers=headers,
        json=dict(message='授权我先用 MCP 判定哪份 trace 含 photos 线程 15255',selected_job_id=job))
    assert response.status_code==200,response.text
    assert len(checked)==2
