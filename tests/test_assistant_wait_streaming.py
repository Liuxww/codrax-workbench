import json
import time
from socket import timeout as SocketTimeout

import pytest

from test_assistant_scope_regressions import _published_job
from test_workbench_app import service


class SlowResponse:
    def __init__(self,content):self.content=content
    def __enter__(self):return self
    def __exit__(self,*args):pass
    def __iter__(self):
        for piece in self.content:
            time.sleep(.045)
            yield ('data: '+json.dumps({'choices':[{'delta':{'content':piece}}]})+'\n').encode()
        yield ('data: '+json.dumps({'choices':[{'delta':{},'finish_reason':'stop'}]})+'\n').encode()
        yield b'data: [DONE]\n'


def enable_model(store,profile):
    with store.db(write=True) as db:
        config=json.loads(db.execute('SELECT config FROM profiles WHERE id=?',(profile,)).fetchone()[0])
        config['llm']={'enabled':True,'timeout_seconds':20,'endpoints':[{'id':'synthetic','url':'https://example.invalid','model':'fake','api_key':''}]}
        db.execute('UPDATE profiles SET config=? WHERE id=?',(json.dumps(config),profile))


@pytest.mark.parametrize('plain',[False,True])
def test_http_report_stream_waits_then_previews_incrementally_without_actions(service,monkeypatch,plain):
    from perfsage.workbench import assistant
    app,client,headers,_,_=service
    _,profile,job=_published_job(service)
    enable_model(app.state.store,profile)
    requests=[]
    def provider(request,**kwargs):
        requests.append(json.loads(request.data))
        pieces=['RV CreateView','高负载，','23.34ms。','[1]']
        return SlowResponse(pieces if plain else ['{"reply":"']+pieces+['"}'])
    monkeypatch.setattr(assistant,'urlopen',provider)
    with app.state.store.db() as db:before=db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]
    response=client.post('/api/workbench/v1/assistant/stream',json=dict(message='如何解决这个高负载的问题',profile_id=profile,selected_job_id=job['id'],history=[dict(role='user',content='RV CreateView是什么意思')]),headers=headers)
    assert response.status_code==200,response.text
    events=[json.loads(line) for line in response.text.splitlines()]
    assert not [row for row in events if row['type']=='error']
    phases=[row.get('phase') for row in events if row['type']=='status']
    assert phases[0]=='received'
    assert phases.index('locating_data')<phases.index('reading_report')<phases.index('waiting_model')<phases.index('generating_answer')
    texts=[row for row in events if row['type']=='text']
    assert len(texts)>=3 and all(row['provisional'] for row in texts)
    assert texts[-1]['text']=='RV CreateView高负载，23.34ms。[1]'
    assert events.index(texts[-1])<next(i for i,row in enumerate(events) if row['type']=='result')
    result=next(row['result'] for row in events if row['type']=='result')
    assert result['plan']['report_job_id']==job['id']
    assert result['plan']['action']=='chat'
    assert '[1]' not in result['plan']['reply']  # Final grounding still runs.
    assert requests[0]['stream'] is True
    with app.state.store.db() as db:assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==before


def test_waiting_status_is_emitted_before_provider_wait(monkeypatch):
    from perfsage.workbench.assistant import ask_action
    from perfsage.workbench import assistant
    events=[]
    def provider(request,**kwargs):
        assert events[-1]['phase']=='waiting_model'
        return SlowResponse(['{"action":"chat","reply":"','中文','\\n尾部','"}'])
    monkeypatch.setattr(assistant,'urlopen',provider)
    result=ask_action(dict(url='https://example.invalid',model='fake',api_key=''),'hello',20,{},events.append)
    assert result['reply']=='中文\n尾部'
    assert any(row.get('phase')=='generating_answer' for row in events)


def test_http_timeout_clears_with_actionable_error_not_fake_generating(service,monkeypatch):
    from perfsage.workbench import assistant
    app,client,headers,_,_=service
    _,profile,job=_published_job(service)
    enable_model(app.state.store,profile)
    def timeout(*args,**kwargs):raise SocketTimeout('synthetic timeout')
    monkeypatch.setattr(assistant,'urlopen',timeout)
    response=client.post('/api/workbench/v1/assistant/stream',json=dict(message=job['id']+'的主要问题是什么',profile_id=profile),headers=headers)
    events=[json.loads(line) for line in response.text.splitlines()]
    assert any(row.get('phase')=='waiting_model' for row in events)
    assert not any(row.get('phase')=='generating_answer' for row in events)
    assert any(row['type']=='error' for row in events)
    assert not any(row['type']=='result' for row in events)


def test_http_keepalive_is_a_heartbeat_not_generated_text(service,monkeypatch):
    import asyncio
    from perfsage.workbench import assistant
    app,client,headers,_,_=service
    _,profile,job=_published_job(service)
    enable_model(app.state.store,profile)
    original=asyncio.wait_for
    async def fast_heartbeat(awaitable,timeout):
        return await original(awaitable,.02 if timeout==10 else timeout)
    monkeypatch.setattr(asyncio,'wait_for',fast_heartbeat)
    monkeypatch.setattr(assistant,'urlopen',lambda *a,**k:SlowResponse(['RV CreateView','高负载23.34ms。','[1]']))
    response=client.post('/api/workbench/v1/assistant/stream',json=dict(message=job['id']+'的主要问题是什么',profile_id=profile),headers=headers)
    events=[json.loads(line) for line in response.text.splitlines()]
    assert any(row['type']=='heartbeat' for row in events)
    assert all(set(row)=={'type'} for row in events if row['type']=='heartbeat')
    first_text=next(i for i,row in enumerate(events) if row['type']=='text')
    assert any(row['type']=='heartbeat' for row in events[:first_text])
    assert all(row.get('phase')!='generating_answer' for row in events[:first_text-1])
    assert any(row['type']=='result' for row in events)
