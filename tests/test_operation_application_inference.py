import asyncio
import json

import pytest

from perfsage.vnext import operation_agent_summary as ops
from perfsage.vnext import summary_agent, version_summary
from perfsage.vnext.operation_behavior_report import application_mismatch_evidence, review_application_name
from test_operation_agent_summary import setup


def _captures():
    for side, app, component in (('target', 'com.example.video', 'VideoActivity'),
                                 ('baseline', 'com.tencent.mm', 'LauncherUI')):
        yield dict(side=side, start_ns=1_000_000, source_id='local-only',
            applications=[dict(application=app, layer='android', role='foreground_candidate',
                               package_evidence='local-only',
                               main_thread=dict(thread_id=10, name=app, private='local-only'))],
            events=[dict(application=app, layer='android', phase='callback', category='lifecycle',
                         kind='resume', name=component, timestamp_ns=1_000_500,
                         trace_point='local-only'), dict(application=app, layer='android', phase='request',
                         category='page', kind='loadContent', name='local-only', timestamp_ns=1_001_000)],
            coverage=[dict(layer='android', category='lifecycle', status='partial')])


@pytest.mark.parametrize('case,operation,answer,hint', [
    ('微信_冷启动', '打开微信', dict(application='com.tencent.mm', cue='微信'), True),
    ('test01', '启动', dict(application='com.tencent.mm', cue='test01'), False),
    ('test01', '启动', dict(application='com.tencent.mm', cue='启动'), False),
    ('微信_冷启动', '打开微信', dict(application='invented', cue='微信'), False),
    ('微信_冷启动', '打开微信', TimeoutError, False),
    ('微信_冷启动', '打开微信', None, False),
])
def test_operation_report_adds_only_evidence_bound_name_review(tmp_path, monkeypatch, case, operation, answer, hint):
    context, result = setup(tmp_path, [0])
    context.manifest['config']['summary_architecture'] = 'langchain-framewise-codrax/1'
    context.summary_model = dict(enabled=True, endpoints=[dict(url=summary_agent.OPERATION_APPLICATION_ENDPOINT)])
    if answer is None:
        context.summary_model = None
    row = result['overview']['operation_comparison']['rows'][0]
    row.update(test_scene_name=case, atom_scene_operation=operation)
    execution = dict(execution_id='local-only', behavior=dict(application_difference=True,
                     captures=list(_captures()), event_differences=[]))
    flow = dict(executions=[execution], windows={}, stages=[])
    first_summary = '<section><h2>操作总结</h2><p>两侧实际运行的应用不同</p></section>'

    def attach_statistics(context, result, *args, **kwargs):
        row = result['overview']['operation_comparison']['rows'][0]
        row['operation_evidence'] = dict(execution_flow=flow, summary_html=first_summary)
        return result

    publications, sent = [], []

    async def infer(settings, evidence, check):
        check()
        assert publications == [first_summary]
        sent.append(evidence)
        if answer is TimeoutError:
            raise TimeoutError('model timeout')
        return answer

    def publish(snapshot, **kwargs):
        publications.append(snapshot['overview']['operation_comparison']['rows'][0]['operation_evidence']['summary_html'])

    monkeypatch.setattr(version_summary, '_eligible', lambda *args: True)
    monkeypatch.setattr(version_summary, '_version_scope', lambda *args: False)
    monkeypatch.setattr(ops, '_prepare', lambda *args: {})
    monkeypatch.setattr(ops, '_attach_statistics', attach_statistics)
    monkeypatch.setattr(ops, '_run', lambda *args, **kwargs: pytest.fail('no comparable stages'))
    monkeypatch.setattr(summary_agent, 'infer_operation_application', infer)
    result = ops._add_summaries(context, result, on_progress=publish)
    evidence = result['overview']['operation_comparison']['rows'][0]['operation_evidence']
    assert evidence['execution_flow'] is flow and flow['windows'] == {}
    assert ('目标疑似跑错应用' in evidence['summary_html']) is hint
    assert ('application_name_inference' in evidence) is hint
    assert publications[0] == first_summary
    if answer is None:
        assert not sent
    else:
        [packet] = sent
        assert (packet['test_case_name'], packet['operation_name']) == (case, operation)
        assert 'local-only' not in json.dumps(packet)
        assert packet['executions'][0]['captures'][0]['events'][0]['offset_ns'] == 500


def test_name_review_only_uses_the_authorized_langchain_endpoint(monkeypatch):
    import httpx
    pytest.importorskip('langchain_openai')
    settings = dict(endpoints=[dict(url='https://other.example/v1/chat/completions',
                                    model='deepseek-flash', api_key='synthetic')])
    received = []

    def respond(request):
        received.append(request)
        return httpx.Response(200, json=dict(id='fixture', object='chat.completion', model='deepseek-flash',
            choices=[dict(index=0, finish_reason='stop', message=dict(role='assistant', content='{"application":"","cue":""}'))]))

    class MockClient(httpx.AsyncClient):
        def __init__(self, **kwargs):
            super().__init__(transport=httpx.MockTransport(respond), **kwargs)

    monkeypatch.setattr(httpx, 'AsyncClient', MockClient)
    evidence = dict(test_case_name='test01', operation_name='启动')
    assert asyncio.run(summary_agent.infer_operation_application(settings, evidence, lambda: None)) is None
    assert not received
    settings['endpoints'][0]['url'] = summary_agent.OPERATION_APPLICATION_ENDPOINT
    assert asyncio.run(summary_agent.infer_operation_application(settings, evidence, lambda: None)) == dict(application='', cue='')
    [request] = received
    assert str(request.url) == summary_agent.OPERATION_APPLICATION_ENDPOINT
    body = json.loads(request.content)
    assert body['response_format'] == {'type': 'json_object'}
    system_prompt = next(message['content'] for message in body['messages'] if message['role'] == 'system')
    assert '仅根据原始用例名和操作名推断待测应用' in system_prompt
    assert '帧匹配复核' not in system_prompt
    assert json.loads(body['messages'][-1]['content']) == evidence


def test_name_review_preserves_a_mid_operation_application_difference(monkeypatch):
    async def infer(*args):
        return dict(application='com.tencent.mm', cue='微信')

    monkeypatch.setattr(summary_agent, 'infer_operation_application', infer)
    gap = dict(position='between', actual_applications=dict(target='com.example.video', baseline='com.tencent.mm'))
    behavior = dict(application_difference=False, captures=list(_captures()), event_differences=[gap])
    item = dict(execution_id='shared', behavior=behavior)
    flow = dict(executions=[item], stages=[dict(application='com.tencent.mm')], windows={'source': [[5, 10]]})
    operation = dict(test_scene_name='微信操作', atom_scene_operation='切换窗口',
                     operation_evidence=dict(execution_flow=flow))
    executions = list(application_mismatch_evidence(operation))
    assert executions == [item]
    review = asyncio.run(review_application_name(operation, executions, {}, lambda: None))
    assert review['executions'] == [dict(execution_id='shared', position='between',
                                        side='target', actual='com.example.video')]
    assert flow['windows'] == {'source': [[5, 10]]}
