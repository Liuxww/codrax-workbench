"""Provider control text never becomes public prose; final calls disable tools on wire."""
import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

import pytest

from perfsage.workbench import agent_chat
from perfsage.workbench.contracts import WorkbenchError
from test_agent_chat import fake_model,MODEL


@pytest.mark.parametrize('text,expected',[
    ('<',True),('<｜｜DSML｜｜ calls>',True),('<||DSML|| invoke>',True),
    ('普通报告正文',False),('<p>普通正文</p>',False),('',False),
])
def test_provider_control_prefix_is_held_without_interpreting_calls(text,expected):
    assert agent_chat._tool_protocol_text(text)==expected


@pytest.mark.parametrize('prefix,rest',[
    ('<','｜｜DSML｜｜ calls> sqlite_path G:\\codrax_test\\cache.db'),
    ('先检查 src/perfsage/','workbench/app.py，再查询。'),
])
def test_actual_http_final_round_sends_none_and_tool_markup_never_streams(monkeypatch,prefix,rest):
    requests=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            requests.append(body);index=len(requests)
            def packet(delta,finish=None):
                return 'data: '+json.dumps(dict(id='synthetic',object='chat.completion.chunk',model='synthetic',
                    choices=[dict(index=0,delta=delta,finish_reason=finish)]))+'\n\n'
            if index<4:
                # Real providers may mirror control markup before their native
                # tool-call delta. Never leak/cache paths as user-facing prose.
                data=packet({'role':'assistant','content':prefix})
                data+=packet({'content':rest})
                data+=packet({'tool_calls':[dict(index=0,id='call'+str(index),type='function',
                    function=dict(name='list_resources',arguments='{}'))]})
                data+=packet({},'tool_calls')
            else:
                data=packet({'role':'assistant','content':'本轮查询已完成，其他证据未知。'})+packet({},'stop')
            data=(data+'data: [DONE]\n\n').encode()
            self.send_response(200);self.send_header('Content-Type','text/event-stream')
            self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    model=dict(enabled=True,timeout_seconds=20,endpoints=[dict(id='synthetic',model='synthetic',api_key='synthetic',
        url='http://127.0.0.1:%d/v1/chat/completions'%server.server_port)])
    async def resources():return dict(jobs=[])
    async def run():return [event async for event in agent_chat.reply(dict(enabled=True,mcp_servers={}),model,
        'synthetic question',[],'inquiry',dict(list_resources=resources),lambda:None)]
    try:events=asyncio.run(run())
    finally:server.shutdown();server.server_close();thread.join()
    assert len(requests)==4 and requests[-1].get('tool_choice')=='none'
    assert not requests[-1].get('tools')
    assert all(not message.get('content') for body in requests for message in body['messages']
               if message['role']=='assistant' and message.get('tool_calls'))
    assert events[-1]['type']=='result'
    assert all('DSML' not in event.get('text','') and 'cache.db' not in event.get('text','')
               and 'src/perfsage/' not in event.get('text','') for event in events)
    assert sum(event['type']=='tool_call' and event['call']['status']=='succeeded' for event in events)==3


def test_protocol_only_final_is_not_published_as_a_verified_answer(fake_model):
    install,AI=fake_model
    install([AI(content='<｜｜DSML｜｜ calls><｜｜DSML｜｜ invoke name="not_executed">')])
    async def run():return [event async for event in agent_chat.reply(dict(enabled=True,mcp_servers={}),MODEL,
        'synthetic question',[],'inquiry',{},lambda:None)]
    with pytest.raises(WorkbenchError) as error:asyncio.run(run())
    assert error.value.code=='agent_incomplete'


@pytest.mark.parametrize('last',['','<｜｜DSML｜｜ calls>','有效答复[1]。'])
def test_cutoff_never_executes_tool_or_saves_draft(fake_model,last):
    install,AI=fake_model
    job='job-'+'a'*32
    key='b'*64+':-5000000000000'
    install([AI(content='未核实的推测',response_metadata={'finish_reason':'length'},
                tool_calls=[dict(id='cut',name='read_report',args=dict(job_id=job,question='越界查询'))]),
             AI(content=last)])
    reads=[]
    async def read(**kwargs):
        reads.append(kwargs)
        return dict(status='ready',job_id=job,excerpts=[dict(excerpt_id=key,text='已保存布局耗时')])
    async def run():
        return [e async for e in agent_chat.reply(dict(enabled=True,mcp_servers={},report_harness='langchain'),
            MODEL,'为何耗时',[],'task',dict(read_report=read,regressed_operations=read),lambda:None,
            report_frame=(job,key),workspace=dict(selected_job_id=job,attachment_count=0))]
    events=asyncio.run(run())
    result=events[-1]['result']
    assert len(reads)==1 and sum(e.get('phase')=='waiting_model' for e in events)==2
    assert '未核实' not in result['reply'] and 'DSML' not in result['reply']
    if last.startswith('有效'):
        assert result['reply']==last
    else:
        assert result['partial'] and '已保存布局耗时' in result['reply']
        assert result['sources'][0]['excerpt_id']==key


def test_held_private_final_still_fails_without_publishing(fake_model):
    install,AI=fake_model
    install([AI(content='先检查 src/perfsage/workbench/app.py，再查询。')])
    events=[]
    async def run():
        async for event in agent_chat.reply(dict(enabled=True,mcp_servers={}),MODEL,
                'synthetic question',[],'inquiry',{},lambda:None):events.append(event)
    with pytest.raises(WorkbenchError) as error:asyncio.run(run())
    assert error.value.code=='protected_platform_information'
    assert not any(event['type'] in ('text','result') for event in events)
