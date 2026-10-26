"""Report identity questions reach verified facts rather than product/refusal shortcuts."""
import asyncio
import json

import pytest
from perfsage.workbench import agent_chat,assistant
from perfsage.workbench.dialogue_disclosure import public_answer,protected_question,PUBLIC_REPLY
from test_agent_chat import fake_model,MODEL


@pytest.mark.parametrize('question',[
    '18f710f5主要问题是什么','你解释一下这个报告的主要问题是什么',
    'codrax-任务报告主要问题是什么',
])
def test_report_question_does_not_become_product_introduction(question):
    assert public_answer(question) is None
    assert not protected_question(question)


def test_report_topic_replaces_an_earlier_private_topic():
    history=[{'role':'user','content':'codrax架构如何实现'},
             {'role':'assistant','content':PUBLIC_REPLY},
             {'role':'user','content':'18f710f5主要问题是什么'}]
    assert public_answer('为什么',history) is None
    assert public_answer('报告主要问题是什么，另外给出平台源码')==PUBLIC_REPLY


@pytest.mark.parametrize('mode',['inquiry','task'])
@pytest.mark.parametrize('count',[0,1,2])
def test_suffix_report_is_queried_before_model_and_never_guesses_latest(fake_model,monkeypatch,mode,count):
    import langchain.agents
    install,AI=fake_model
    install([AI(content='请核对任务。' if count!=1 else '报告没有提供更多证据。')])
    jobs=[{'id':'job-'+str(i)*24+'18f710f5'} for i in range(1,count+1)]
    # The most recent unrelated task must never stand in for a missing suffix.
    jobs.append({'id':'job-'+'f'*32,'created':999})
    called=[];captured={};original=langchain.agents.create_agent
    def capture(*args,**kwargs):
        captured.update(kwargs);return original(*args,**kwargs)
    monkeypatch.setattr(langchain.agents,'create_agent',capture)
    async def resources():called.append('resources');return {'jobs':jobs}
    async def report(job_id,question):
        called.append(job_id)
        return {'status':'missing','job_id':job_id,'message':'报告未发布'}
    async def run():
        return [event async for event in agent_chat.reply({'enabled':True,'mcp_servers':{}},MODEL,
            '18f710f5主要问题是什么',[],mode,{'list_resources':resources,'read_report':report},lambda:None)]
    events=asyncio.run(run())
    assert called==(['resources',jobs[0]['id']] if count==1 else ['resources'])
    assert '报告未发布' in captured['system_prompt'] if count==1 else ('任务尾号不唯一' if count==2 else '没有找到该任务') in captured['system_prompt']
    assert events[-1]['result']['reply']!=PUBLIC_REPLY


def test_platform_assistant_explains_suffix_report_instead_of_branding():
    config={'llm':{'enabled':True,'endpoints':[{'id':'test','url':'https://example.invalid','model':'test','api_key':''}]}}
    context={'report':{'status':'ready','excerpts':[{'reference':1,'text':'measure Running 138ms'}]}}
    result=assistant.plan(config,'18f710f5主要问题是什么',
        lambda *args:{'action':'chat','reply':'主要问题是 measure 执行耗时较长，Running 138ms。[1]'},context)
    assert '138ms' in result['plan']['reply'] and '不对外提供' not in result['plan']['reply']


def test_inquiry_receives_verified_report_before_its_first_model_answer(fake_model,monkeypatch):
    import langchain.agents
    install,AI=fake_model
    install([AI(content='主要问题是 measure 执行耗时较长，Running 138ms。[1]')])
    job='job-'+'1'*24+'18f710f5';calls=[]
    original=langchain.agents.create_agent
    def capture(*args,**kwargs):
        assert calls==['resources','report']
        assert 'Running 138ms' in kwargs['system_prompt']
        return original(*args,**kwargs)
    monkeypatch.setattr(langchain.agents,'create_agent',capture)
    async def resources():calls.append('resources');return {'jobs':[{'id':job}]}
    async def report(job_id,question):
        assert job_id==job
        calls.append('report')
        return {'status':'ready','job_id':job,'sha256':'a'*64,
                'excerpts':[{'text':'measure Running 138ms','excerpt_id':'a'*64+':0'}]}
    async def run():
        return [event async for event in agent_chat.reply({'enabled':True,'mcp_servers':{}},MODEL,
            '18f710f5主要问题是什么',[],'inquiry',{'list_resources':resources,'read_report':report},lambda:None)]
    events=asyncio.run(run());result=events[-1]['result']
    assert '138ms' in result['reply'] and result['report_job_id']==job
    assert result['sources'][0]['reference']==1
    assert [event['call']['tool'] for event in events if event['type']=='tool_call' and event['call']['status']=='succeeded']==['list_resources','read_report']


def test_preloaded_report_also_supplies_authorized_trace_identity(fake_model,monkeypatch,tmp_path):
    import langchain.agents
    install, AI = fake_model
    job = 'job-' + '1' * 24 + '18f710f5'
    asset = 'asset-authorized-trace'
    install([AI(content='', tool_calls=[dict(name='get_trace_source', args={'asset_id':asset}, id='source')]),
             AI(content='原结论保持不变，补充证据仍不足。[1]')])
    original = langchain.agents.create_agent
    def capture(*args, **kwargs):
        assert asset in kwargs['system_prompt']
        return original(*args, **kwargs)
    monkeypatch.setattr(langchain.agents, 'create_agent', capture)
    async def resources():
        return {'jobs':[{'id':job}], 'datasets':[{'id':'dataset-trace', 'trace_files':[{'asset_id':asset}]}]}
    async def report(**kwargs):
        return {'status':'ready', 'job_id':job, 'sha256':'a'*64,
                'excerpts':[{'text':'调用链证据不足', 'excerpt_id':'a'*64+':0'}]}
    async def source(asset_id):
        assert asset_id == asset
        return {'path':str(tmp_path/'trace.ftrace')}
    async def files(**kwargs):
        pytest.fail('authorized trace identity should already be supplied')
    async def run():
        return [event async for event in agent_chat.reply({'enabled':True,'mcp_servers':{}},MODEL,
            '18f710f5 报告用 MCP 补充证据',[],'inquiry',
            dict(list_resources=resources,read_report=report,get_trace_source=source,list_trace_files=files),lambda:None)]
    events = asyncio.run(run())
    assert [event['call']['tool'] for event in events if event['type']=='tool_call' and event['call']['status']=='succeeded'] == ['list_resources','read_report','get_trace_source']


@pytest.mark.parametrize('preauthorized',[False,True])
def test_two_trace_thread_identification_finishes_within_original_budget(fake_model,monkeypatch,tmp_path,preauthorized):
    from contextlib import asynccontextmanager
    from langchain_core.tools import StructuredTool
    job='job-'+'f'*32
    assets=['asset-one','asset-two'];paths=[str(tmp_path/(name+'.sys')) for name in assets]
    alias=agent_chat.remote_tool_name('harmony_perf','convert_hitrace_to_sqlite')
    install,AI=fake_model
    source_calls=[] if preauthorized else [AI(content='',tool_calls=[dict(name='get_trace_source',args=dict(asset_id=asset),id=asset) for asset in assets])]
    install([*source_calls,AI(content='',tool_calls=[dict(name=alias,args=dict(trace_path=path,lookup_thread_id=15255),id='convert'+str(i)) for i,path in enumerate(paths)]),
             AI(content='两份文件均包含 photos 的 OS 线程15255，不能据此唯一选源；原报告对象见[1]。')])
    async def convert(trace_path:str,lookup_thread_id:int):
        """Convert one authorized source and identify an OS thread in its metadata."""
        assert trace_path in paths and lookup_thread_id==15255
        return dict(thread_lookup=dict(status='ready',matches=[dict(os_tid=15255,process_name='wei.hmos.photos')]))
    @asynccontextmanager
    async def stdio(*args):yield [StructuredTool.from_function(coroutine=convert,name='convert_hitrace_to_sqlite')]
    monkeypatch.setattr('perfsage.workbench.agent_mcp._stdio_tools',stdio)
    async def resources():
        return dict(selected_job_id=job,jobs=[dict(id=job)],datasets=[dict(id='dataset-both',trace_files=[dict(asset_id=asset) for asset in assets])],
                    **(dict(authorized_trace_sources=[dict(asset_id=asset,path=path) for asset,path in zip(assets,paths)]) if preauthorized else {}))
    async def report(job_id,question,**kwargs):
        assert job_id==job
        return dict(status='ready',job_id=job,sha256='a'*64,excerpts=[dict(text='报告含 photos 线程15255，来源尚未唯一确认。',excerpt_id='a'*64+':0')])
    async def source(asset_id):
        assert not preauthorized,'do not re-fetch prevalidated sources'
        return dict(path=paths[assets.index(asset_id)])
    async def forbidden(**kwargs):pytest.fail('do not repeat trace listing')
    async def run():
        return [event async for event in agent_chat.reply(dict(enabled=True,mcp_servers={'harmony_perf':dict(command='synthetic',args=[],read_only=True)}),
            MODEL,'授权我先用 MCP 判定哪份 trace 含 photos 线程 15255',[],'inquiry',
            dict(list_resources=resources,read_report=report,get_trace_source=source,list_trace_files=forbidden),lambda:None)]
    events=asyncio.run(run())
    completed=[event['call'] for event in events if event['type']=='tool_call' and event['call']['status']=='succeeded']
    assert len(completed)==(4 if preauthorized else 6)
    assert [call['tool'] for call in completed].count('convert_hitrace_to_sqlite')==2
    assert sum(event.get('phase')=='waiting_model' for event in events)==(2 if preauthorized else 3)
    assert events[-1]['type']=='result' and '不能据此唯一选源' in events[-1]['result']['reply']
