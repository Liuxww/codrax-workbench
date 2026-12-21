import asyncio
import json

import pytest

from perfsage.vnext import summary_agent
from perfsage.vnext.operation_behavior_report import application_mismatch_evidence, render_behavior, review_application_name
from perfsage.vnext.operation_execution_flow import apply_application_review


def _captures(target='com.example.video', baseline='com.tencent.mm'):
    for side, app, component in (('target', target, 'VideoActivity'), ('baseline', baseline, 'LauncherUI')):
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
def test_application_name_review_is_bound_to_saved_evidence(monkeypatch, case, operation, answer, hint):
    from perfsage.vnext.operation_behavior_report import render_application_review

    row=dict(test_scene_name=case,atom_scene_operation=operation)
    execution=dict(execution_id='local-only',behavior=dict(application_difference=True,
        captures=list(_captures()),event_differences=[]))
    packets=[]
    async def infer(settings,evidence,check):
        check()
        packets.append(evidence)
        if answer is TimeoutError:
            raise TimeoutError('model timeout')
        return answer
    monkeypatch.setattr(summary_agent,'infer_operation_application',infer)
    task=review_application_name(row,[execution],{},lambda:None)
    if answer is TimeoutError:
        with pytest.raises(TimeoutError):
            asyncio.run(task)
    else:
        review=asyncio.run(task)
        assert bool(review) is hint
        if review:
            assert execution['execution_id'] in render_application_review(review)
    [packet]=packets
    assert packet == dict(test_case_name=case, operation_name=operation)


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
    settings['operation_harness'] = 'langgraph'
    assert asyncio.run(summary_agent.infer_operation_application(
        settings, dict(evidence, executions=[{'trace': 'local-only'}]), lambda: None
    )) == dict(application='', cue='')
    [request] = received
    assert str(request.url) == summary_agent.OPERATION_APPLICATION_ENDPOINT
    body = json.loads(request.content)
    assert body['response_format'] == {'type': 'json_object'}
    system_prompt = next(message['content'] for message in body['messages'] if message['role'] == 'system')
    assert '仅根据原始用例名和操作名推断待测应用' in system_prompt
    assert '帧匹配复核' not in system_prompt
    assert json.loads(body['messages'][-1]['content']) == evidence


@pytest.mark.parametrize('case,cue,expected,target,baseline', [
    ('WhatsApp', 'WhatsApp', 'com.whatsapp', 'com.xingin.xhs', 'com.hatsapp'),
    ('youTube_0030', 'YouTube', 'com.google.android.youtube', 'chbox:googleapp', 'android.youtube'),
    ('Facebook0050', 'Facebook', 'com.facebook.katana', 'm.facebook.orca', 'com.facebook.katana'),
])
def test_name_review_excludes_wrong_application_pairs(monkeypatch, case, cue, expected, target, baseline):
    async def infer(*args):
        return dict(application=expected, cue=cue)

    monkeypatch.setattr(summary_agent, 'infer_operation_application', infer)
    whole_gap = case == 'youTube_0030'
    differences = [dict(position='whole', actual_applications=dict(target=target, baseline=baseline))] if whole_gap else []
    execution = dict(execution_id='shared', occurrence=2, status='comparable', event_scope_complete=True,
        counts={'target': 2, 'baseline': 1}, comparable_counts={'target': 2, 'baseline': 1},
        windows={'target': (0, 100), 'baseline': (0, 100)}, reference_windows={'baseline': (0, 100)},
        behavior=dict(application_difference=not whole_gap, captures=list(_captures(target, baseline)),
                      event_differences=differences))
    operation = dict(test_scene_name=case, atom_scene_operation='打开首页')
    review = asyncio.run(review_application_name(operation, [execution], {}, lambda: None))
    apply_application_review([execution], review)

    mismatch = execution['application_mismatch']
    assert (mismatch['side'], mismatch['actual'], mismatch['position']) == ('target', target, 'whole')
    assert (execution['status'], execution['reason']) == ('unverified', 'application_mismatch')
    assert 'windows' not in execution and 'reference_windows' not in execution
    assert 'comparable_counts' not in execution and execution['counts'] == {'target': 2, 'baseline': 1}
    html = ''.join(render_behavior([execution]))
    assert 'data-conclusion-kind="application-mismatch"' in html
    assert '第 2 次同名操作' in html
    assert '本次操作不参与 codrax agent 双帧对比调查' in html
    assert '实际运行的应用不同' not in html


def test_name_review_preserves_a_mid_operation_application_difference(monkeypatch):
    async def infer(*args):
        return dict(application='com.tencent.mm', cue='微信')

    monkeypatch.setattr(summary_agent, 'infer_operation_application', infer)
    actual = dict(target='com.example.video', baseline='com.tencent.mm')
    gap = dict(position='between', actual_applications=actual,
        previous=dict(target=dict(timestamp_ns=10), baseline=dict(timestamp_ns=110)),
        next=dict(target=dict(timestamp_ns=20), baseline=dict(timestamp_ns=120)))
    behavior = dict(application_difference=True, order_difference=False, captures=list(_captures()),
                    event_differences=[dict(position='whole', actual_applications=actual), gap])
    stage = dict(windows={'target': (20, 30), 'baseline': (120, 130)})
    item = dict(execution_id='shared', status='comparable', stages=[stage], behavior=behavior,
        reference_windows={'target': (5, 30), 'baseline': (105, 130)},
        observed_windows={'target': (5, 30), 'baseline': (105, 130)},
        paired_sources={'target': 'target', 'baseline': 'baseline'})
    flow = dict(executions=[item], stages=[stage])
    operation = dict(test_scene_name='微信操作', atom_scene_operation='切换窗口')
    executions = list(application_mismatch_evidence(flow['executions']))
    assert executions == [item]
    review = asyncio.run(review_application_name(operation, executions, {}, lambda: None))
    apply_application_review(executions, review)
    assert len(review['executions']) == 1
    assert gap['application_mismatch']['windows'] == {'target': (10, 20), 'baseline': (110, 120)}
    assert gap['application_mismatch']['side'] == 'target'
    assert item['status'] == 'comparable' and item['stages'] == [stage]
    assert 'application_mismatch' not in item and 'reference_windows' not in item
    html = ''.join(render_behavior([item]))
    assert html.count('data-conclusion-kind="application-mismatch"') == 1
    assert 'target [10, 20) ns' in html and 'baseline [110, 120) ns' in html
    assert '涉及该时段的帧不参与 codrax agent 双帧对比调查' in html
    assert '本次操作不参与' not in html
    assert '实际运行的应用不同' not in html


def test_fragment_application_warning_identifies_the_recorded_pair_and_wrong_side():
    mismatch = dict(execution_id='run<1>', side='baseline', position='whole',
                    application='com.tencent.mm', cue='微信', actual='unexpected<app>')
    fragment = dict(execution_id='run<1>', reason='application_mismatch', application_mismatch=mismatch,
                    observed_windows={'t<1>': (10, 30), 'b<1>': (110, 130)})
    flow = [dict(execution_id='run<1>', occurrence=3, fragment_comparisons=[fragment])]
    html = ''.join(render_behavior(flow))
    assert '第 3 次同名操作' in html
    assert '基线疑似跑错应用' in html and 'unexpected&lt;app&gt;' in html
    assert 'run&lt;1&gt;' in html and 'com.tencent.mm' in html
    assert 't&lt;1&gt; [10, 30) ns' in html and 'b&lt;1&gt; [110, 130) ns' in html
    assert '该录制片段不参与 codrax agent 双帧对比调查' in html
    assert '本次操作不参与' not in html


def test_whole_recorded_gap_does_not_exclude_the_entire_operation():
    mismatch = dict(execution_id='run', side='baseline', position='whole', application='com.tencent.mm',
                    cue='微信', actual='other', windows={'baseline': (17, 38)})
    gap = dict(position='whole', application_mismatch=mismatch)
    execution = dict(execution_id='run', event_scope_complete=False, behavior=dict(
        captures=[], application_difference=False, order_difference=False, event_differences=[gap]))
    html = ''.join(render_behavior([execution]))
    assert '涉及该时段的帧不参与 codrax agent 双帧对比调查' in html
    assert 'baseline [17, 38) ns' in html and '本次操作不参与' not in html
