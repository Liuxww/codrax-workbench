import json
import pytest
from perfsage.workbench.performance_knowledge import knowledge_context,is_mechanism_question
from perfsage.workbench.report_answers import is_report_question
from perfsage.workbench import assistant


@pytest.mark.parametrize('question,topic',[
    ('AOSP doFrame 和 RenderThread 的 postAndWait 是什么关系？','aosp-pipeline'),
    ('鸿蒙 ReceiveVsync 和 RS 的帧有什么区别？','harmony-pipeline'),
    ('swapBuffers 是否代表物理上屏？','presentation'),
    ('为什么 Runnable 很长，应该提升优先级吗？','scheduling'),
    ('Binder 被阻塞如何找到服务端真正的问题？','blocking'),
    ('D状态能否直接认为磁盘IO？','blocking'),
    ('FFRT 等待是因为 worker 不够吗，如何判断？','ffrt'),
    ('卓易通里的应用启动如何判断首帧？','startup'),
    ('shader 编译与图片解码如何判断是主因？','resources'),
    ('如何分析性能瓶颈？','analysis-method'),
])
def test_specialist_topics_and_general_question_routing(question,topic):
    context=knowledge_context(question)
    assert topic in [card['id'] for card in context['cards']]
    assert len(context['cards'])<=5 and len(context['optimization_patterns'])<=4
    assert len(json.dumps(context,ensure_ascii=False))<14000
    assert is_mechanism_question(question)
    assert not is_report_question(question)


def test_platform_scope_and_reuse_existing_patterns():
    context=knowledge_context('安卓 Runnable 调度延迟与锁竞争如何分析？')
    assert all(card['platform']!='harmony' for card in context['cards'])
    assert context['optimization_patterns']==[]
    assert all('required_checks' in card and 'prohibited_claims' in card for card in context['optimization_patterns'])
    assert knowledge_context('你好') is None
    assert knowledge_context('describe birds') is None # rs must not match inside birds


def test_general_followups_do_not_require_task_but_report_followups_do():
    history=[dict(role='user',content='为什么Binder会阻塞主线程？')]
    assert not is_report_question('如何优化？',history)
    assert knowledge_context('如何优化？',history)['cards']
    assert is_report_question('这个任务为什么Binder阻塞？')
    assert is_report_question('18f710f5 的 Binder 问题是什么？')
    assert is_report_question('如何优化？',[dict(role='user',content='这个任务 Binder 问题是什么？')])
    assert not is_mechanism_question('如何上传 AOSP Trace？')
    assert is_report_question('为什么measure高负载',selected_job_id='selected')
    assert not is_report_question('AOSP渲染机制是什么？',selected_job_id='selected')


def test_builtin_explanation_does_not_load_disconnected_knowledge(monkeypatch):
    monkeypatch.setattr("perfsage.workbench.performance_knowledge.knowledge_context",lambda *a,**kw:pytest.fail("knowledge loaded"))
    result=assistant.plan(dict(llm=dict(enabled=False)),'swapBuffers 是否代表物理上屏？')
    assert '提交代理' not in result['plan'].get('reply','')


def test_domain_prompt_does_not_inject_knowledge_or_trace_facts(monkeypatch):
    captured=[]
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,*args):
            return json.dumps(dict(choices=[dict(message=dict(content=json.dumps(dict(action='chat',reply='提交不等于显示完成。'),ensure_ascii=False)),finish_reason='stop')])).encode()
    def request(value,**kwargs):captured.append(json.loads(value.data));return Response()
    monkeypatch.setattr(assistant,'urlopen',request)
    endpoint=dict(url='https://example.invalid',model='test',api_key='')
    result=assistant.ask_action(endpoint,'AOSP swapBuffers 是否就是送显完成？',10)
    assert result['action']=='chat'
    payload=captured[0];context=json.loads(payload['messages'][1]['content'])
    assert 'performance_knowledge' not in context
    assert 'No project documents or knowledge retrieval are connected' in payload['messages'][0]['content']
    assert 'not task navigation' in payload['messages'][0]['content']
    assert payload['max_tokens']==1024
    assert 'report' not in context['context']


def test_report_prompt_uses_report_without_knowledge_injection(monkeypatch):
    captured=[]
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,*args):
            return json.dumps(dict(choices=[dict(message=dict(content='{"reply":"Binder等待长。[1]"}'),finish_reason='stop')])).encode()
    monkeypatch.setattr(assistant,'urlopen',lambda request,**kwargs:captured.append(json.loads(request.data)) or Response())
    assistant.ask_action(dict(url='https://example.invalid',model='test',api_key=''),
        '这个报告的Binder为什么等待？',10,dict(report=dict(status='ready',excerpts=[dict(reference=1,text='Binder等待长')])) )
    payload=captured[0]
    assert 'using only the supplied excerpts' in payload['messages'][0]['content']
    assert 'performance_knowledge' not in json.loads(payload['messages'][1]['content'])
