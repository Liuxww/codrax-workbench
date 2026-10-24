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
