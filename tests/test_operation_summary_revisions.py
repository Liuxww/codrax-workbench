import pytest

from perfsage.vnext import summary_agent
from perfsage.vnext.operation_summary import (
    _investigation_facts, _publish_planned_answer, _validate, compose_operation_summary, compose_version_findings,
)
from perfsage.vnext.summary_investigation_json import root_proves_frame_cause


SETTINGS = dict(endpoints=[dict(id='test', url='https://offline.invalid', model='fixture')])


@pytest.mark.parametrize('repair', ['valid', 'drops_amount', 'bad_scope', 'changes_refs', 'timeout'])
def test_revision_repairs_only_failed_field_against_original_stage(monkeypatch, repair):
    first = dict(phase='first', input_id='old', overview=dict(text='旧版可读首稿。',refs=['F1']),
                 items=[], finding_ir=dict(input_id='old', bindings={'F1':{}}))
    row = dict(operation_evidence=dict(operation_summary=first, summary_html='<p>主线程运行。</p>'))
    calls, tools = [], []

    async def respond(settings, prompt, evidence, check, **kwargs):
        calls.append(evidence)
        tools.append(kwargs.get('evidence_tools'))
        if len(calls) == 1:
            evidence['facts']['T7'] = dict(kind='measurement', scope='comparable_stage', stage_index=2,
                windows=dict(target=[1300000000,1560000000], baseline=[1300000000,1560000000]),
                metric='running_ns', difference_ns=18000000, difference='18 ms')
            return dict(overview='主线程运行增加。', overview_refs=['T7'],
                        outline=dict(angle='主线程状态', lead_ref='T7', lead_scope='comparable_stage'),
                        items=[dict(title='主线程运行增加', priority='P1', claim='measurement',
                                    refs=['T7'], scope='comparable_stage',
                                    text='Trace 1.31 至 1.56 秒的共同阶段。主线程运行（running_ns）增加 18 ms。')])
        if repair == 'timeout':
            raise TimeoutError('copy only')
        text = 'Trace 1.30 至 1.56 秒的共同阶段，主线程运行（running_ns）增加 18 ms。'
        if repair == 'drops_amount':
            text = '主线程运行（running_ns）增加。'
        if repair == 'bad_scope':
            text = text.replace('1.30', '1.31')
        if repair == 'changes_refs':
            return {'items.0.text':text,'items.0.refs':['F1']}
        return {'items.0.text':text}

    monkeypatch.setattr(summary_agent, 'request_operation_json', respond)
    updated = compose_operation_summary(row, SETTINGS, lambda:None, has_baseline=True,
        investigation=dict(status='succeeded', frame_comparisons=[]))
    revision = updated['operation_evidence']['operation_summary']
    assert len(calls) == 2 and not tools[1]
    assert set(calls[1]) == {'items.0.text'}
    assert set(calls[1]['items.0.text']['facts']) == {'T7'}
    assert '18 ms' in calls[1]['items.0.text']['keep']
    attempt = revision['last_attempt']
    assert attempt['copy_repair']['fields'] == ['items.0.text']
    if repair=='valid':
        assert revision['phase']=='revised' and 'validation_warning' not in revision
        assert revision['items'][0]['refs']==['T7'] and '18 ms' in revision['items'][0]['text']
        assert attempt['copy_repair']['status']=='succeeded'
        assert revision['finding_ir']['input_id']==revision['input_id']!='old'
    else:
        assert revision==dict(first,last_attempt=attempt)
        assert attempt['status']=='unavailable' and attempt['copy_repair']['status']=='failed'
        assert attempt['reason_code']=='summary_copy_repair_failed'
        if repair=='timeout':
            assert attempt['error_type']=='TimeoutError'
        else:
            assert {'drops_amount':'omitted a verified value','bad_scope':'1.31 秒',
                    'changes_refs':'changed the requested fields'}[repair] in attempt['reason']


def test_repair_uses_approved_frame_balance_and_recorded_stage_only():
    from perfsage.vnext.operation_summary import OperationCopyRepair, _check_agent_copy
    facts = dict(F7=dict(kind='measurement', scope='comparable_stage', stage_index=2,
        windows=dict(target=[1300000000,1560000000], baseline=[1300000000,1560000000]),
        metric='running_ns', difference_ns=19000000, difference='19 ms'))
    answer = dict(overview='共同执行丢帧净增 1 帧。', overview_refs=['F7'],
                  items=[dict(priority='P1', title='主线程运行增加',refs=['F7'],
                              text='Trace 1.30 至 1.56 秒的共同阶段，主线程运行（running_ns）减少 19 ms。')])
    attempt, issues = {}, {}
    balance = dict(delta='1 帧')
    _check_agent_copy(answer, facts, balance, attempt, copy_issues=issues)
    repair = OperationCopyRepair(answer, facts, False, attempt['validation_warning'], copy_issues=issues)
    assert list(repair.fields) == ['items.0.text']
    assert repair.fields['items.0.text']['unsupported']==[('19','ms')]
    revised = repair.corrected({'items.0.text':answer['items'][0]['text'].replace('减少','增加')})
    attempt = {}
    _check_agent_copy(revised, facts, balance, attempt)
    assert not attempt and revised['overview']==answer['overview']


@pytest.mark.parametrize('harness', [None, 'deepagents'])
def test_forced_operation_tools_use_required_on_wire(monkeypatch, harness):
    import asyncio
    import httpx
    import json
    import langchain_openai

    if harness:
        pytest.importorskip('deepagents')

    def inspect_pair_window():
        """Inspect the pair."""
        return dict(required_scope_scan=True)

    def scan_difference_scope():
        """Scan for differences."""
        return dict(contrast_candidates=[])

    def select_scope_frames():
        """Select representative frames."""
        return dict(status='selected')

    tools = [inspect_pair_window, scan_difference_scope, select_scope_frames]
    requests = []
    def respond(request):
        payload = json.loads(request.content)
        requests.append(payload)
        message = dict(role='assistant', content='{"ok":true}')
        if len(requests) <= len(tools):
            name = tools[len(requests)-1].__name__
            message = dict(role='assistant', content=None, tool_calls=[
                dict(id=name, type='function', function=dict(name=name, arguments='{}'))])
        return httpx.Response(200, json=dict(id='reply', model='test', created=1, object='chat.completion',
            choices=[dict(index=0, message=message, finish_reason='tool_calls' if 'tool_calls' in message else 'stop')]))

    async def call():
        original = langchain_openai.ChatOpenAI
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            def factory(**kwargs):
                kwargs['http_async_client'] = client
                return original(**kwargs)
            monkeypatch.setattr(langchain_openai, 'ChatOpenAI', factory)
            settings = dict(operation_harness=harness, endpoints=[
                dict(url='https://example.invalid/v1/chat/completions', model='test', api_key='test')])
            evidence = dict(evidence_lookup=dict(unscanned_target_points_without_saved_baseline=True))
            return await summary_agent.request_operation_json(settings, 'inspect', evidence, lambda:None,
                                                               max_tokens=256, evidence_tools=tools)

    assert asyncio.run(call()) == {'ok':True}
    assert len(requests)==4
    for payload, tool in zip(requests, tools):
        assert [t['function']['name'] for t in payload['tools']]==[tool.__name__]
        assert payload['tool_choice']=='required'
    assert len(requests[-1]['tools'])==3 and 'tool_choice' not in requests[-1]


def test_autonomous_json_repair_keeps_one_session(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    pytest.importorskip('deepagents')
    from langchain_core.messages import AIMessage, ToolMessage
    from perfsage.vnext import operation_deep_agent

    sessions = []
    receipt = ToolMessage(content='saved result', tool_call_id='one')

    def build(*args, **kwargs):
        sessions.append(kwargs['autonomous'])
        calls = []

        async def invoke(state):
            history = state['messages']
            if calls:
                assert receipt in history
            calls.append(history)
            if len(calls) == 4:
                assert 'unknown citation' in history[-1].content
            reply = AIMessage(content='{' if len(calls) < 3 else '{"ok":false}' if len(calls)==3 else '{"ok":true}')
            return dict(messages=[*history, receipt, reply])
        return SimpleNamespace(ainvoke=invoke)

    monkeypatch.setattr(operation_deep_agent, 'build_operation_agent', build)
    settings = dict(operation_harness='deepagents_full', endpoints=[dict(
        model='fixture', url='https://offline.invalid/chat/completions', api_key='fixture')])
    def validate(answer):
        if not answer['ok']:
            raise ValueError('unknown citation')
        return answer
    result = asyncio.run(summary_agent.request_report_json(settings, 'prompt', {}, lambda: None,
                                                            max_tokens=128, validate=validate))
    assert sessions == [True] and result == {'ok': True}


def test_autonomous_copy_keeps_agent_choices(monkeypatch):
    from perfsage.vnext import operation_summary as operations
    row = dict(target_count=4, operation_evidence=dict(summary_html='<p>布局负载。</p>'))
    calls = []
    items = [dict(title='布局', text='未确认配对增量。', priority='P2', refs=['T1']),
             dict(title='等待', text='等待 1.25 ms。', priority='P2', refs=['T2'])]

    async def respond(settings, prompt, evidence, check, **kwargs):
        calls.append(prompt)
        evidence['facts'].update(T1=dict(kind='measurement', saved_render_samples=[{}]),
                                 T2=dict(kind='measurement', duration='1.249 ms'))
        return kwargs['agent_validator'](dict(overview='布局与等待。', overview_refs=['T1','T2'], items=items))

    monkeypatch.setattr(summary_agent, 'request_operation_json', respond)
    result = compose_operation_summary(row, dict(SETTINGS, operation_harness='deepagents_full'),
                                       lambda: None, has_baseline=False)
    summary = result['operation_evidence']['operation_summary']
    assert len(calls) == 1
    assert summary['items'] == [dict(items[0], text='未确认逐帧对照增量。'), items[1]]
    assert set(summary['supplemental_evidence']) == {'T1','T2'}
    assert 'validation_warning' not in summary
    with pytest.raises(ValueError, match='invalid evidence refs'):
        operations._check_agent_copy(dict(overview='布局', overview_refs=['unknown'], items=[]), {}, {}, {})


@pytest.mark.parametrize('measured,shown,accepted', [
    ('55.578 ms', '55.58 ms', True),
    ('55.578 ms', '55.580 ms', False),
    ('-1.235 ms', '-1.24 毫秒', True),
    ('-1.235 ms', '+1.24 ms', False),
    ('55.578 ms', '0.056 秒', True),
    ('55.578 ms', '0.1 秒', False),
    ('55.578 ms', '55.57 ms', False),
    ('4 帧', '5 帧', False),
])
def test_operation_summary_duration_rounding(measured, shown, accepted):
    facts = {'F1': dict(kind='measurement', target=measured)}
    answer = dict(overview=shown, overview_refs=['F1'], items=[])
    if accepted:
        assert _validate(answer, facts)['overview']['text'] == shown
    else:
        with pytest.raises(ValueError, match='unbound quantity'):
            _validate(answer, facts)


@pytest.mark.parametrize('always_truncated',[False,True])
def test_operation_summary_repairs_truncated_sdk_json(tmp_path, monkeypatch, always_truncated):
    import json
    import httpx

    calls = []
    row = dict(target_count=4, operation_evidence=dict(summary_html='<p>预分析观察到布局负载。</p>'))
    def reply(request):
        payload=json.loads(request.content)
        calls.append((payload['messages'][0]['content'], payload['max_tokens'], payload['messages'][1]['content']))
        assert payload['max_completion_tokens']==payload['max_tokens']
        if always_truncated or len(calls)==1:
            finish,content='length','{"overview": "TRUNCATED_SENTINEL'
        else:
            finish='stop'
            content=json.dumps(dict(overview='布局耗时待核对。', overview_refs=['F1'], items=[]))
        return httpx.Response(200,json=dict(id='fixture', object='chat.completion', created=0,
            model='deepseek-fixture', choices=[dict(index=0, finish_reason=finish,
                message=dict(role='assistant', content=content))]))

    class OfflineClient(httpx.AsyncClient):
        def __init__(self, **kwargs):
            super().__init__(transport=httpx.MockTransport(reply), **kwargs)

    monkeypatch.setattr(httpx,'AsyncClient',OfflineClient)
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    settings=dict(endpoints=[dict(id='test',url='https://offline.invalid/chat/completions',model='deepseek-fixture',api_key='fixture')])
    result = compose_operation_summary(row, settings, lambda: None, has_baseline=False)
    summary = result['operation_evidence']['operation_summary']
    assert len(calls)==(summary_agent.MODEL_RETRIES+1 if always_truncated else 2)
    assert [tokens for _,tokens,_ in calls]==[8192]+[16384]*(len(calls)-1)
    assert all(evidence==calls[0][2] for _,_,evidence in calls)
    assert summary_agent.TRUNCATED_JSON_FEEDBACK not in calls[0][0]
    assert all(summary_agent.TRUNCATED_JSON_FEEDBACK in prompt and 'TRUNCATED_SENTINEL' not in prompt
               for prompt,_,_ in calls[1:])
    if always_truncated:
        assert 'phase' not in summary
        assert summary['last_attempt']['reason_code']=='summary_response_rejected'
        assert summary['last_attempt']['reason']=='finish_reason=length, requested_max_output_tokens=16384'
    else:
        assert summary['phase']=='first' and summary['last_attempt']['status']=='succeeded'


def test_selected_comparison_keeps_request_failure_receipt_without_summary_html(monkeypatch):
    async def fail(*args,**kwargs):
        raise TimeoutError('test timeout')
    monkeypatch.setattr(summary_agent,'request_report_json',fail)
    row=dict(target_count=4,baseline_count=2)
    result=compose_operation_summary(row,SETTINGS,lambda:None,has_baseline=True)
    receipt=result['operation_evidence']['operation_summary']['last_attempt']
    assert (receipt['status'],receipt['reason_code'],receipt['error_type'])==(
        'unavailable','summary_request_failed','TimeoutError')


def test_revision_failure_records_origin_and_keeps_first(monkeypatch, caplog):
    async def fail(*args, **kwargs):
        raise ValueError('invalid frame query')
    monkeypatch.setattr(summary_agent, 'request_report_json', fail)
    first = dict(phase='first', overview=dict(text='首版', refs=[]), items=[])
    row = dict(target_count=1, baseline_count=2, operation_evidence=dict(operation_summary=first))
    result = compose_operation_summary(row, SETTINGS, lambda:None, has_baseline=True,
                                       investigation=dict(status='succeeded',frame_comparisons=[]))
    summary = result['operation_evidence']['operation_summary']
    assert summary['phase'] == 'first' and summary['overview'] == first['overview']
    attempt = summary['last_attempt']
    assert (attempt['phase'],attempt['status']) == ('revised','unavailable')
    assert 'fail: invalid frame query' in attempt['reason'] and attempt['reason'] in caplog.text


def test_default_investigation_recovers_bad_scan_arguments_without_changing_facts():
    from perfsage.vnext.operation_summary_tools import evidence_tools
    frames = [dict(identity=side, source_id=side, start_ns=1, end_ns=10, side=side,
                   thread_id=12, frame_id=17, jank=1) for side in ('target','baseline')]
    row = dict(app_name='app', operation_evidence=dict(comparison_ledger=dict(frames=frames)))
    facts = {}
    tools, _ = evidence_tools(row, {}, [], facts, lambda:None, source_inputs=[])
    read = {t.__name__:t for t in tools}
    assert 'system_cpu' in read['inspect_frame_window']('target','scheduler')['supported_families']
    assert read['scan_frame_functions']('target',[])['status'] == 'invalid_arguments'
    assert read['scan_frame_states']('both')['status'] == 'invalid_arguments'
    assert read['scan_difference_scope']([], -1)['status'] == 'invalid_arguments'
    assert read['scan_difference_scope']([' '])['status'] == 'invalid_arguments'
    assert read['select_scope_frames']([], '无可选帧')['status'] == 'selected'
    assert not facts


def test_selected_comparison_records_unusable_summary_endpoint():
    row=dict(target_count=4,baseline_count=2,operation_evidence=dict(summary_html='<p>原始统计</p>'))
    result=compose_operation_summary(row,SETTINGS,lambda:None,has_baseline=True)
    assert result['operation_evidence']['operation_summary']['last_attempt']['reason_code']=='summary_endpoint_unavailable'


def test_startup_repair_requires_original_overview_refs_and_both_sides():
    from perfsage.vnext.operation_summary import OperationCopyRepair
    facts=dict(F1=dict(kind='measurement',difference='8 ms'),F2=dict(kind='startup_frame_evidence',
        sides={'target':{},'baseline':{}}))
    answer=dict(overview='测量耗时多 8 ms。',overview_refs=['F1'],items=[])
    with pytest.raises(ValueError,match='cite frame-prefix') as error:
        _validate(answer,facts)
    repair=OperationCopyRepair(answer,facts,False,str(error.value))
    patch=dict(overview=answer['overview'],overview_refs=['F1','F2'])
    assert _validate(repair.corrected(patch),facts)['overview']['refs']==['F1','F2']
    assert answer['overview_refs']==['F1']
    with pytest.raises(ValueError,match='startup references'):
        repair.corrected(dict(patch,overview_refs=['F2']))


def test_summary_rejects_repeating_a_measurement_from_the_overview():
    facts = dict(F1=dict(kind='measurement', target='293.217 ms', difference='+59.717 ms'))
    items = [dict(text='测量耗时 293.217 ms，差 +59.717 ms。', claim='measurement', refs=['F1'])]
    with pytest.raises(ValueError, match='repeats quantities'):
        _validate(dict(overview='目标测量多 +59.717 毫秒。', overview_refs=['F1'], items=items), facts)
    assert _validate(dict(overview='目标慢在测量阶段。', overview_refs=['F1'], items=items), facts)['items']


def test_operation_overview_keeps_judgment_and_qualitative_context():
    from perfsage.vnext.operation_summary_evidence import operation_overview_wording

    overview = '主要慢点在渲染遍历。两个共同阶段未见行为差异。采集只覆盖了前台阶段。'
    assert operation_overview_wording(overview) == '主要慢点在渲染遍历。采集只覆盖了前台阶段。'


def test_langchain_operation_summary_can_fetch_one_work_metric(monkeypatch,tmp_path):
    import json
    import httpx

    calls=[]
    def reply(request):
        payload=json.loads(request.content)
        calls.append(payload)
        assert 'response_format' not in payload
        assert any(tool['function']['name']=='read_frame_work' for tool in payload['tools'])
        if len(calls)==1:
            message={'role':'assistant','content':None,'tool_calls':[{'id':'call-work','type':'function',
                'function':{'name':'read_frame_work','arguments':json.dumps({'observation_id':'f','metric':'layout'})}}]}
            finish='tool_calls'
        else:
            result=json.loads(payload['messages'][-1]['content'])
            assert payload['messages'][-1]['tool_call_id']=='call-work'
            assert result['reference']=='T1' and result['evidence']['difference']=='+4.000 ms'
            assert result['evidence']['scope']=='comparable_stage'
            message={'role':'assistant','content':json.dumps(dict(overview='目标布局更慢。',overview_refs=['T1'],
                items=[dict(text='layout 阶段目标多 4.000 ms。',claim='measurement',refs=['T1'],priority='P1')]))}
            finish='stop'
        return httpx.Response(200,json=dict(id='fixture',object='chat.completion',created=0,
            model='deepseek-fixture',choices=[dict(index=0,finish_reason=finish,message=message)]))

    class OfflineClient(httpx.AsyncClient):
        def __init__(self,**kwargs):
            super().__init__(transport=httpx.MockTransport(reply),**kwargs)

    monkeypatch.setattr(httpx,'AsyncClient',OfflineClient)
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    settings=dict(endpoints=[dict(id='test',url='https://offline.invalid/chat/completions',model='deepseek-fixture',api_key='fixture')])
    row=dict(operation_evidence=dict(summary_html='<p>可比阶段已保存。</p>'))
    analysis=dict(status='succeeded',frame_comparisons=[dict(status='succeeded',comparison_id='one',
        context_basis='comparable_stage',target_frame=dict(observation_id='f',vsync_id=1),
        investigation_json=dict(comparisons=[dict(metric='layout',delta=4000000,
            baseline=dict(value=3000000,coverage='complete'),
            current=dict(value=7000000,caliber='closed_sync_span',coverage='complete'))]))])
    updated=compose_operation_summary(row,settings,lambda:None,has_baseline=True,investigation=analysis)
    result=updated['operation_evidence']['operation_summary']
    assert result['last_attempt']['status']=='succeeded' and result['items'][0]['refs']==['T1']
    assert result['items'][0]['priority']=='P1'
    assert result['supplemental_evidence']['T1']['difference']=='+4.000 ms'
    assert len(calls)==2


def test_operation_evidence_tools_do_not_take_a_whole_stage(monkeypatch):
    from perfsage.vnext import operation_resources
    from perfsage.vnext.operation_summary_tools import evidence_tools

    frame=dict(observation_id='f',vsync_id=11,source_id='target',thread_id=9,start_ns=10,end_ns=30)
    stage=dict(execution_id='run',index=1,windows={'target':[5,35]},families={'cpu':{
        'shared_metrics':[{'metric':'running'},{'metric':'runnable'}]}})
    row=dict(app_name='app',operation_evidence=dict(
        execution_flow=dict(executions=[dict(execution_id='run',stages=[stage],
            behavior=dict(event_differences=[{'position':'whole'},{'position':'stage'}]))],stages=[stage]),
        resources=dict(stages=[stage])))
    investigation=dict(frame_comparisons=[dict(target_frame=frame,baseline_frames=[dict(vsync_id=21),dict(vsync_id=22)],
        matching_review=dict(decision='reference_only'))])
    seen=[]
    monkeypatch.setattr(operation_resources,'observe_target_frame',
        lambda inputs,application,focal,check: seen.append(focal) or {'scheduler':{'running_ns':1800000}})
    facts={}
    tools,_=evidence_tools(row,investigation,[],facts,lambda:None,object())
    read={function.__name__:function for function in tools}
    assert read['read_execution']('run')['evidence']['execution_id']=='run'
    behavior=read['read_behavior']('run',1)['evidence']
    assert behavior['differences']==[{'position':'stage'}] and behavior['allowed_claims']==['behavior']
    assert read['read_behavior_stage']('run',1)['evidence']['windows']=={'target':[5,35]}
    assert read['read_frame_match']('f',1)['evidence']['candidate']=={'vsync_id':22}
    assert read['read_resource']('run',1,'cpu',1)['evidence']['metric']=={'metric':'runnable'}
    assert read['read_target_scheduler']('other')=={'status':'not_admitted'}
    first=read['read_target_scheduler']('f')
    assert read['read_target_scheduler']('f')==first
    assert first['evidence']['scheduler']=={'running_ns':'1.800 ms'}
    assert seen==[frame]


@pytest.mark.parametrize('reminder', [
    '该量不是整帧耗时',
    '但仍属已保存帧根因统计',
    '这反映该根因在目标侧覆盖更广，但不能把记录影响相加为整帧耗时或直接解释整段操作差',
])
def test_summary_keeps_evidence_scope_without_repeating_internal_rules(reminder):
    facts = {'F1':dict(kind='preanalysis_root', impact='85.735 ms')}
    finding = '目标侧记录影响 85.735 ms，基线缺少同口径量测'
    answer = dict(overview='目标侧记录到优先级反转。', overview_refs=['F1'],
                  items=[dict(text=f'{finding}；{reminder}。', claim='mechanism', refs=['F1'])])
    assert _validate(answer,facts)['items'][0]['text'] == finding.replace('记录影响','影响')+'。'


@pytest.mark.parametrize('metric', ['DrawFrames', 'Choreographer#doFrame 3550', 'H:ReceiveVsync', 'frame.window_duration'])
def test_summary_does_not_accept_frame_container_timing_as_a_finding(metric):
    frame = dict(status='succeeded', comparison_id='one', target_frame=dict(observation_id='f', vsync_id=1),
                 investigation_json=dict(comparisons=[dict(metric=metric, delta=2_000_000,
                     baseline=dict(value=3_000_000, coverage='complete'),
                     current=dict(value=5_000_000, caliber='closed_sync_span', coverage='complete'))]))
    facts, _ = _investigation_facts(dict(frame_comparisons=[frame]), lambda: None)
    assert facts[0]['kind'] == 'frame_context'
    with pytest.raises(ValueError, match='top-level frame timing'):
        _validate(dict(overview='未定位到具体环节。', overview_refs=['F1'],
                       items=[dict(text='目标帧多 2 ms。', claim='measurement', refs=['F1'])]), {'F1': facts[0]})


def test_root_impact_and_linked_samples_do_not_authorize_frame_cause_or_count():
    facts = {
        'F1': dict(kind='root', side='target', frame_cause_confirmed=False,
                   measurement='18 ms', frames={'one': 1, 'two': 2}),
        'F2': dict(kind='preanalysis', observation='调查涉及 2 帧'),
    }
    def validate(text, claim):
        return _validate(dict(overview='观察到就绪等待。', overview_refs=['F1'],
                              items=[dict(text=text, claim=claim, refs=['F1', 'F2'])]), facts)
    with pytest.raises(ValueError, match='not supported'):
        validate('就绪等待拖慢该帧。', 'frame_cause')
    with pytest.raises(ValueError, match='without an affected-frame statistic'):
        validate('就绪等待影响 2 帧。', 'mechanism')
    assert validate('目标侧记录到 18 ms 的就绪等待。', 'mechanism')['items'][0]['claim'] == 'mechanism'


def test_measured_stage_must_be_named_and_merged_with_same_topic_statistics():
    facts = dict(F1=dict(kind='measurement', metric='FlushLayoutTask', caliber='closed_sync_span',
                        difference='+5 ms', topic='phase:flushlayouttask', affected=['frame-1']),
                 F2=dict(kind='preanalysis_root', name='布局高负载', topic='phase:flushlayouttask',
                         target=dict(affected='2 帧')))
    def validate(items):
        return _validate(dict(overview='布局阶段出现差异。', overview_refs=['F1'], items=items), facts)
    with pytest.raises(ValueError, match='must name its measured metric'):
        validate([dict(text='完整同步区间耗时多 5 ms。', claim='measurement', refs=['F1'])])
    measurement = dict(text='FlushLayoutTask 多 5 ms。', claim='measurement', refs=['F1'])
    assert validate([measurement])['items']
    with pytest.raises(ValueError, match='same primary topic'):
        validate([measurement, dict(text='布局高负载影响 2 帧。', claim='mechanism', refs=['F2'])])
    combined = dict(measurement, text='FlushLayoutTask 多 5 ms，预分析记录布局高负载影响 2 帧。',
                    refs=['F1', 'F2'])
    assert validate([combined])['items']
    facts['F2']['topic']='mechanism:layout'
    with pytest.raises(ValueError, match='repeated preanalysis'):
        validate([combined, dict(text='布局高负载影响 2 帧。',claim='mechanism',refs=['F2'])])


@pytest.mark.parametrize('evidence_warning', [False, True])
def test_revised_summary_merges_single_frame_measurements(evidence_warning, monkeypatch):
    metrics = ['traversal', 'draw-VRI', 'postAndWait', 'measure', 'Binder']

    def frame(identity, names):
        comparisons = [dict(metric=name, baseline=dict(value=2_000_000, coverage='complete'),
                            current=dict(value=8_000_000, coverage='complete', caliber='closed_sync_span'),
                            delta=6_000_000) for name in names]
        return dict(status='succeeded', investigation_id=identity, context_basis='comparable_stage',
                    target_frame=dict(observation_id=identity), investigation_json=dict(comparisons=comparisons))

    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        findings = [dict(text=f'{fact["metric"]} 多 6 ms。', claim='measurement', refs=[ref],priority='P1')
                    for ref, fact in evidence['facts'].items() if fact['kind'] == 'measurement']
        overview = '布局遍历变慢。'
        if evidence_warning:
            overview = '布局遍历多 9 ms。'
        return validate(dict(overview=overview, overview_refs=findings[0]['refs'], items=findings))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    row = dict(operation_evidence=dict(summary_html='<p>预分析记录了布局负载。</p>'))
    analysis = dict(status='succeeded', frame_comparisons=[frame('same-sample', metrics),
                                                           frame('other-sample', ['ComposeLayers'])])
    revised = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=True, investigation=analysis)
    summary = revised['operation_evidence']['operation_summary']
    main, independent = summary['items']
    assert main['text'] == 'traversal 多 6 ms。'
    assert main['sample_observations'] == [f'{metric} 多 6 ms。' for metric in metrics[1:]]
    assert len(main['refs']) == 5
    assert independent['text'] == 'ComposeLayers 多 6 ms。'
    assert 'sample_observations' not in independent
    assert ('validation_warning' in summary) == evidence_warning


@pytest.mark.parametrize('available', [True, False])
@pytest.mark.parametrize('reject_revision', [True, False])
def test_operation_summary_revises_saved_facts_after_incomplete_investigation(monkeypatch, available, reject_revision):
    calls = []
    row = dict(target_count=4, operation_evidence=dict(
        summary_html='<section><h2>操作总结</h2><p>预分析观察到布局负载。</p></section>'),
        operation_statistics=dict(html='<p>原统计</p>',retained_statistics=[
            dict(title='布局负载',root_group_ref='layout-group',root_cause_id='function_load',
                 statistics=dict(target_frames=2))]))

    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        calls.append(evidence['phase'])
        facts = evidence['facts']
        refs = ['F1']
        layout=next(ref for ref,fact in facts.items() if fact['kind']=='preanalysis_root')
        items = [dict(text='布局阶段有负载。',claim='mechanism',refs=[layout])]
        if evidence['phase'] == 'revised':
            assert evidence['first_summary'] == dict(overview='观察到布局负载。', items=['布局阶段有负载。'])
            assert facts[layout]['root_group_ref']=='layout-group'
            coverage = evidence['investigation']
            assert coverage['intervals'] == 2 and coverage['failed'] == 1
            assert coverage['target_frames'] == 3
            assert coverage.get('with_structured_evidence', 0) == int(available)
            assert coverage['target_frames_with_structured_evidence'] == (2 if available else 0)
            roots = [ref for ref, fact in facts.items() if fact['kind'] == 'root']
            assert len(roots) == int(available)
            excerpts = [ref for ref, fact in facts.items() if fact['kind'] == 'investigation_excerpt']
            assert len(excerpts) == 1
            assert facts[(roots or excerpts)[0]]['preanalysis_groups_by_frame']=={
                'f0':['layout-group'],'f1':['layout-group']}
            if available:
                refs = roots
                assert len(facts[refs[0]]['frames']) == 2
                items = [dict(text='已调查样本观察到布局耗时 2 ms。', claim='mechanism', refs=[*refs,layout])]
            else:
                assert facts[excerpts[0]]['observation']=='布局线程出现就绪等待 12 ms。'
                assert facts[excerpts[0]]['allowed_claims']==['investigation_observation']
                items = [dict(text='布局阶段有负载，调查样本中布局线程出现就绪等待。', claim='mechanism', refs=[layout,*excerpts])]
            if reject_revision:
                items = [dict(text='耗时 999 ms。', claim='mechanism', refs=refs)]
        return validate(dict(overview='观察到布局负载。', overview_refs=refs, items=[dict(i,priority='P1') for i in items]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    first = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=False)
    initial = first['operation_evidence']['operation_summary']
    assert initial['phase'] == 'first'
    assert 'operation_summary' not in row['operation_evidence']

    root = dict(side='target', mechanism='layout', summary='布局负载',
                impact_ms=2.0, impact_caliber='window_projection', causal_qualifier='frame_unproven')
    frames = [dict(investigation_id='shared', status='succeeded',
                   preanalysis_root_groups=['layout-group'],
                   answer_markdown='# 问题\n\n输入指令\n\n# 回答\n\n布局线程出现就绪等待 12 ms。',
                   target_frame=dict(observation_id=f'f{i}', vsync_id=i),
                   investigation_json=dict(roots=[root] if available else [], comparisons=[]))
              for i in range(2)]
    frames.append(dict(comparison_id='failed', status='failed', target_observation_id='f2',
                       target_frame=dict(observation_id='f2')))
    analysis = dict(status='partial', frame_comparisons=frames)
    revised = compose_operation_summary(first, SETTINGS, lambda: None, has_baseline=False, investigation=analysis)
    summary = revised['operation_evidence']['operation_summary']
    assert calls == ['first', 'revised']
    assert revised['operation_statistics'] == row['operation_statistics']
    assert revised['operation_evidence']['summary_html'] == row['operation_evidence']['summary_html']
    if reject_revision:
        assert summary['overview']['text'] == initial['overview']['text'] and summary['items'][0]['text'] == '耗时 999 ms。'
        assert summary['phase'] == 'revised' and summary['last_attempt']['status'] == 'succeeded'
        assert 'unbound quantity' in summary['last_attempt']['validation_warning']
    else:
        assert summary['phase'] == 'revised'
        assert summary['last_attempt']['status'] == 'succeeded'
        if available:
            assert summary['items'][0]['causality'] == '帧级因果未证实'
        else:
            finding,=summary['items']
            assert finding['text']=='布局阶段有负载，调查样本中布局线程出现就绪等待。'
            assert len(finding['refs'])==2
        assert compose_operation_summary(revised, SETTINGS, lambda: None,
                                         has_baseline=False, investigation=analysis) is revised
        assert calls == ['first', 'revised']


@pytest.mark.parametrize('overview, kinds, warning', [
    ('', ['execution_coverage'], 'non-empty summary'),
    ('较长总述。' * 40, ['execution_coverage'], 'at most 145'),
    ('目标发现布局等待。', ['execution_coverage'], 'both execution and application behavior'),
    ('目标发现布局等待。', ['execution_coverage', 'application_behavior'], 'cite frame-prefix startup'),
])
def test_operation_summary_publishes_despite_overview_validation(monkeypatch, overview, kinds, warning):
    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        facts = evidence['facts']
        assert {'execution_coverage', 'application_behavior', 'startup_frame_evidence'} <= {
            fact['kind'] for fact in facts.values()}
        refs = [ref for ref, fact in facts.items() if fact['kind'] in kinds]
        return validate(dict(overview=overview, overview_refs=refs,
                             items=[dict(text='布局线程有等待。', claim='mechanism', refs=[],priority='P2')]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    row = dict(operation_evidence=dict(execution_flow=dict(executions=[dict(execution_id='run')]),
        startup_frame_evidence=[dict(side='target', state='unknown', reason='fixture')]))
    summary = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=True)[
        'operation_evidence']['operation_summary']
    assert summary['overview']['text'] == (overview or '布局线程有等待。')
    assert summary['phase'] == 'first' and summary['last_attempt']['status'] == 'succeeded'
    assert warning in summary['last_attempt']['validation_warning']


def test_operation_summary_omits_unconfirmed_sentences_without_promoting_them(monkeypatch):
    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        return validate(dict(overview='记录到布局等待。影响待确认。', overview_refs=['F1'], items=[
            dict(text='锁竞争可能是根因。', claim='mechanism', refs=['F1']),
            dict(text='布局线程出现等待。影响范围待复核。', claim='mechanism', refs=['F1'],priority='P1')]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    row = dict(target_count=1, operation_evidence=dict(summary_html='<p>记录到布局等待。</p>'))
    summary = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=False)[
        'operation_evidence']['operation_summary']
    assert summary['overview']['text'] == '记录到布局等待。'
    assert [item['text'] for item in summary['items']] == ['布局线程出现等待。']


def test_missing_baseline_counts_do_not_reject_single_version_summary(monkeypatch):
    from perfsage.vnext.operation_summary import _preanalysis_roots

    statistics = dict(target_frames=2, target_ns=91_200_000, roots=[dict(function='measure')],
                      baseline_comparison=dict(target_frames=None, target_ns=None, frame_delta=None))
    row = dict(target_count=2, operation_evidence=dict(summary_html='<p>测量高负载。</p>'),
               operation_statistics=dict(retained_statistics=[dict(title='测量高负载', root_cause_id='function_load',
                   root_group_ref='measure', statistics=statistics)]))

    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        ref, root = next((key, fact) for key, fact in evidence['facts'].items() if fact['kind']=='preanalysis_root')
        assert root['target']==dict(affected='2 帧', recorded_impact='91.200 ms')
        assert 'baseline' not in root and 'recorded_impact_delta' not in root
        return validate(dict(outline=dict(angle='测量耗时', lead_ref=ref, lead_scope='single_side',
            findings=[dict(primary_ref=ref, scope='single_side', priority='P1')]),
            overview='当前版本测量负载较高。', overview_refs=[ref],
            items=[dict(text='measure 影响 2 帧，累计 91.2 ms。', claim='mechanism', refs=[ref])]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    for phase, investigation in [('first', None), ('revised', dict(frame_comparisons=[]))]:
        row = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=False, investigation=investigation)
        summary = row['operation_evidence']['operation_summary']
        assert summary['phase']==phase and summary['last_attempt']['status']=='succeeded'
        assert 'validation_warning' not in summary['last_attempt']
        assert summary['items'][0]['text']=='measure 影响 2 帧，累计 91.2 ms。'
    statistics['baseline_comparison'].update(target_frames=0, target_ns=0)
    root, = _preanalysis_roots(row)
    assert root['baseline']==dict(affected='0 帧', recorded_impact='0.000 ms')
    assert root['recorded_impact_delta']=='91.200 ms'


@pytest.mark.parametrize('scope', ['independent', 'paired_frame'])
def test_planned_summary_keeps_independent_findings_and_their_evidence_boundary(monkeypatch, scope):
    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        assert 'outline' in prompt
        refs = {fact['mechanism']: ref for ref, fact in evidence['facts'].items() if fact['kind'] == 'root'}
        io, load = refs['io'], refs['layout']
        return validate(dict(
            outline=dict(angle='按一帧上的独立现象组织', lead_ref=io, lead_scope='single_side', findings=[
                dict(primary_ref=io, scope=scope, priority='P2', boundary='报告未给出 I/O 文件身份。'),
                dict(primary_ref=load, scope='single_side', priority='P2')]),
            overview='目标卡帧出现线程 I/O 等待。', overview_refs=[io],
            items=[dict(text='目标线程 I/O 等待 5 ms。', claim='mechanism', refs=[io]),
                   dict(text='该帧另有布局负载 2 ms。', claim='mechanism', refs=[load])]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    row = dict(operation_evidence=dict(summary_html='<p>操作预分析</p>'))
    roots = [dict(side='target', mechanism=mechanism, summary=mechanism, impact_ms=impact,
                  impact_caliber='window_projection', causal_qualifier='frame_unproven')
             for mechanism, impact in [('io', 5), ('layout', 2)]]
    analysis = dict(status='succeeded', frame_comparisons=[dict(status='succeeded',
        investigation_id='saved-window', context_basis='operation_reference',
        target_frame=dict(observation_id='same-frame'), investigation_json=dict(roots=roots))])
    summary = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=False,
                                        investigation=analysis)['operation_evidence']['operation_summary']
    if scope == 'independent':
        assert [item['text'] for item in summary['items']] == [
            '目标线程 I/O 等待 5 ms。报告未给出 I/O 文件身份。', '该帧另有布局负载 2 ms。']
        assert [item['priority'] for item in summary['items']] == ['P2', 'P2']
        assert summary['last_attempt']['outline']['lead_ref'] == summary['overview']['refs'][0]
    else:
        assert [item['text'] for item in summary['items']] == ['该帧另有布局负载 2 ms。']
        assert 'strict pair' in summary['validation_warning']


@pytest.mark.parametrize('platform', ['aosp', 'openharmony', 'guest'])
def test_planned_summary_uses_only_cited_measured_pair_amounts(platform):
    pair = dict(mechanism='function_load', baseline_status='measured', impact_kind='measured_delta',
                target=dict(platform=platform, identity='layout', amount_ns=27_650_000),
                baseline=dict(platform=platform, identity='layout', amount_ns=8_650_000),
                contribution_delta_ns=19_000_000)
    facts = dict(stage=dict(kind='measurement', scope='comparable_stage', metric='running_ns'),
                 pair=dict(kind='measurement', scope='paired_frame', metric='main.running', paired_evidence=pair),
                 excerpt=dict(kind='investigation_excerpt', observation='27.65 ms、8.65 ms、19 ms'))
    item = dict(title='主线程运行（running_ns）增加', text='代表帧 layout 负载 27.65 ms，基线 8.65 ms，多 19 ms。',
                claim='measurement', scope='comparable_stage', refs=['stage','pair','excerpt'])
    answer = dict(overview='布局负载增加。', overview_refs=['stage'], items=[item],
                  outline=dict(angle='主线程负载', lead_ref='stage', lead_scope='comparable_stage'))
    result, warning = _publish_planned_answer(answer, facts)
    assert not warning and item['text'] in result['items'][0]['text']
    item['refs'].remove('pair')
    assert 'unbound quantity' in _publish_planned_answer(answer, facts)[1]
    item['refs'].append('pair')
    facts['pair']['scope']='reference'
    assert 'unbound quantity' in _publish_planned_answer(answer, facts)[1]
    facts['pair']['scope']='paired_frame'
    for status in ('no_matching_witness', 'not_applicable'):
        facts['pair']['paired_evidence']=dict(target=pair['target'], baseline_status=status)
        result, warning = _publish_planned_answer(answer, facts)
        assert not result['items'] and '8.65 ms' in warning


@pytest.mark.parametrize('boundary, error', [
    ('新增丢帧的原因尚不能确认。', None),
    ('具体慢点未定位。', None),
    ('不能据此将新增丢帧归到某个阶段。', None),
    ('仅凭该打点尚未证明它对目标等待的因果贡献。', None),
    ('不能据此推断其他帧的受影响比例。', None),
    ('现有打点尚不能断言为何需要这么多计算。', None),
    ('不能将两个重叠区间相加。', 'identify an evidence gap'),
    ('该帧已独立调查并确认了原因。', 'identify an evidence gap'),
    ('等待增加 15 ms，但不足以确认抢占或依赖。', None),
    ('等待增加 17 ms，但不足以确认抢占或依赖。', 'unbound quantity (17 ms)'),
    ('等待增加 15 ms。', 'identify an evidence gap'),
    ('缺少线程记录。等待原因未确认。', 'one sentence'),
])
def test_planned_boundary_has_one_gap_and_uses_its_own_measurements(boundary, error):
    facts = dict(local=dict(kind='measurement', scope='comparable_stage', metric='runnable_ns', difference='+15 ms'),
                 other=dict(kind='measurement', difference='+17 ms'),
                 report=dict(kind='investigation_excerpt', observation='17 ms'))
    answer = dict(overview='就绪等待增加。', overview_refs=['local','other'],
                  outline=dict(angle='主线程等待', lead_ref='local', lead_scope='comparable_stage'),
                  items=[dict(title='就绪等待（runnable_ns）增加', text='主线程多等待 15 ms。',
                              claim='measurement', refs=['local','report'], scope='comparable_stage', boundary=boundary)])
    result, warning = _publish_planned_answer(answer, facts)
    finding, = result['items']
    if error:
        assert error in warning and 'local' in warning and 'evidence_boundary' not in finding
    else:
        assert not warning and finding['evidence_boundary'] == boundary


def test_single_summary_separates_group_check_from_representative_frame_causality():
    facts = dict(
        group=dict(kind='preanalysis_root', root_group_ref='layout', category='function_load',
                   name='测量高负载', target=dict(affected='2 帧', recorded_impact='91.200 ms')),
        seed=dict(kind='root', point='measure', frame_cause_confirmed=True, measurement='49.600 ms',
                  frames={'target':201}, preanalysis_groups_by_frame={'target':['layout']}),
        check=dict(kind='preanalysis', observation='工作台对 1 帧逐帧核验了同一调用路径的函数耗时，未单独派发调查。'
                   '核验仅说明该函数耗时达到调查阈值，不能据此沿用代表帧的根因。'))
    item = dict(title='测量高负载涉及 2 帧', text='measure 独占运行累计 91.2 ms，代表帧为 49.6 ms。',
                claim='mechanism', scope='independent', refs=['group','seed','check'])
    answer = dict(overview='测量高负载，另一帧只核验了函数耗时。', overview_refs=item['refs'],
                  outline=dict(angle='测量负载', lead_ref='group', lead_scope='independent'))
    for boundary in (*facts['check']['observation'].rstrip('。').split('。'), '另一帧仅核验了函数耗时，未独立调查。'):
        result, warning = _publish_planned_answer(dict(answer, items=[dict(item, boundary=boundary)]), facts)
        finding, = result['items']
        assert not warning and finding['evidence_boundary'] == boundary
        assert finding['claim'] == 'mechanism' and finding['refs'] == item['refs']
    for boundary, error in [('代表帧已证实测量高负载。', 'identify an evidence gap'),
                            ('另有 1 帧未独立调查。', 'unbound quantity (1 帧)')]:
        result, warning = _publish_planned_answer(
            dict(answer, items=[dict(item, refs=['group','seed'], boundary=boundary)]), facts)
        assert error in warning and 'evidence_boundary' not in result['items'][0]


@pytest.mark.parametrize('text,valid', [
    ('Trace 1.300 秒至 1.560 秒，运行多 19 ms。', True),
    ('1.30–1.56 秒的共同阶段，运行多 19 ms。', True),
    ('Trace 1.30–1.56 s 的共同阶段，运行多 19 ms。', True),
    ('前一共同阶段（1.08 至 1.30 秒）运行多 19 ms。', True),
    ('(1.30 秒至 1.56 秒) 的可比阶段，运行多 19 ms。', True),
    ('在 1.30 秒至 1.56 秒间，运行多 19 ms。', True),
    ('共同阶段（1.08 至 1.56 秒）运行多 19 ms。', False),
    ('在 1.30 秒至 1.55 秒间，运行多 19 ms。', False),
    ('运行耗时在 1.30 秒至 1.56 秒间。', False),
    ('运行耗时（1.30 秒至 1.56 秒）。', False),
    ('窗口结束时刻为 1.560 秒。', True),
    ('窗口结束时刻为 1.080 秒。', False),
    ('窗口结束时刻为 1.590 秒。', False),
    ('Trace 1.08–1.56 s 的共同阶段，运行多 19 ms。', False),
    ('Trace 1.31–1.56 秒的共同阶段，运行多 19 ms。', False),
    ('Trace 1.30–1.56 秒，运行多 1.560 秒。', False),
    ('运行耗时 1.300 秒至 1.560 秒。', False),
    ('主线程运行增加 1560 ms。', False),
])
def test_clock_interval_must_bind_one_cited_stage_not_a_duration(text, valid):
    from perfsage.vnext.operation_summary import unbound_quantities
    stage = dict(kind='measurement', scope='comparable_stage', metric='running_ns',
                 stage_index=2, windows={'a':[1300000000,1560000000]}, difference='19 ms')
    previous = dict(stage, stage_index=1, windows={'a':[1080000000,1300000000]})
    assert (not unbound_quantities(text, [stage, previous])) == valid
    assert unbound_quantities('Trace 1.30–1.56 秒', [previous])


def test_publish_parenthesized_stage_ranges_still_requires_each_findings_own_window():
    stage = dict(kind='measurement', scope='comparable_stage', stage_index=2,
                 windows={'target':[1300000000,1560000000], 'baseline':[1300000000,1560000000]})
    facts = dict(F7=dict(stage, metric='running_ns', difference='+18 ms'),
                 F4=dict(stage, metric='runnable_ns', difference='+15 ms'))
    answer = dict(overview='主线程运行和就绪等待均增加。', overview_refs=['F7','F4'],
                  outline=dict(angle='主线程状态', lead_ref='F7', lead_scope='comparable_stage'),
                  items=[dict(title='主线程运行增加', claim='measurement', refs=['F7'], scope='comparable_stage',
                              text='共同阶段（1.30 秒至 1.56 秒）主线程运行（running_ns）增加 18 ms。'),
                         dict(title='主线程就绪等待增加', claim='measurement', refs=['F4'], scope='comparable_stage',
                              text='共同阶段（1.30 秒至 1.56 秒）就绪等待（runnable_ns）增加 15 ms。')])
    result, warning = _publish_planned_answer(answer, facts)
    assert not warning and [item['refs'] for item in result['items']] == [['F7'], ['F4']]
    facts['F4'] = dict(facts['F4'], stage_index=1, windows={'target':[1080000000,1300000000]})
    result, warning = _publish_planned_answer(answer, facts)
    assert [item['refs'] for item in result['items']] == [['F7']]
    assert "unbound quantity (1.30 秒, 1.56 秒) in refs ['F4']" in warning


@pytest.mark.parametrize('text,refs,valid', [
    ('两个共同阶段分别减少 14 ms、34 ms；就绪等待持平。', ['a','b','wait'], True),
    ('阶段 1、2 分别下降 14 和 34 毫秒。', ['b','a'], True),
    ('目标比基线少 14 ms。', ['a'], True),
    ('目标比基线少 14 ms。', ['b'], False),
    ('基线比目标少 14 ms。', ['a'], False),
    ('两个共同阶段分别减少 14 ms、34 ms。', ['a','wait'], False),
    ('主线程运行时间分别增加 14 ms、34 ms。', ['a','b'], False),
    ('主线程运行时间分别为 14 ms、34 ms。', ['a','b'], False),
    ('主线程运行时间减少 41.1 ms。', ['a'], False),
    ('主线程运行时间减少 +14 ms。', ['a'], False),
    ('主线程就绪等待（runnable_ns）减少 14 ms。', ['a','wait'], False),
    ('阶段 1 减少 34 ms。', ['a','b'], False),
    ('阶段 1、2 分别减少 34 ms、14 ms。', ['a','b'], False),
    ('Trace 1.08 至 1.30 秒的共同阶段减少 34 ms。', ['a','b'], False),
    ('前一共同阶段（1.08 至 1.30 秒）减少 14 ms；1.30 至 1.56 秒阶段减少 34 ms。', ['a','b'], True),
])
def test_directional_stage_difference_uses_only_the_cited_metric_and_stage(text, refs, valid):
    stage = dict(kind='measurement', scope='comparable_stage', metric='running_ns')
    facts = dict(a=dict(stage, stage_index=1, windows={'source':[1080000000,1300000000]},
                        target='41.100 ms', baseline='55.100 ms', difference='-14.000 ms', difference_ns=-14000000),
                 b=dict(stage, stage_index=2, windows={'source':[1300000000,1560000000]},
                        target='13.100 ms', baseline='47.100 ms', difference='-34.000 ms', difference_ns=-34000000),
                 wait=dict(stage, metric='runnable_ns', observation='4 个可比阶段持平。'))
    answer = dict(overview='主线程运行时间变化。', overview_refs=['a','b','wait'],
                  outline=dict(angle='主线程', lead_ref='a', lead_scope='comparable_stage'),
                  items=[dict(title='主线程运行时间（running_ns）变化', text=text,
                              claim='measurement', refs=refs, scope='comparable_stage')])
    result, warning = _publish_planned_answer(answer, facts)
    if valid:
        assert not warning and text in result['items'][0]['text']
    else:
        assert not result['items'] and 'unbound quantity' in warning


def test_planned_pair_binds_missing_parent_metric_only_to_named_measured_witness():
    pair = dict(mechanism='function_load', scheduler_state='running', baseline_status='measured',
                impact_kind='measured_delta', target=dict(identity='work', amount_ns=27650000),
                baseline=dict(identity='work', amount_ns=8650000), contribution_delta_ns=19000000)
    fact = dict(kind='measurement', scope='paired_frame', metric='main.running', paired_evidence=pair,
                target='29.100 ms', baseline='10.100 ms', difference='+19.000 ms')
    item = dict(title='函数负载增加', text='work 目标 27.65 ms、基线 8.65 ms。',
                claim='measurement', refs=['F'], scope='paired_frame')
    answer = dict(overview='有局部差异。', overview_refs=['F'], items=[item],
                  outline=dict(angle='函数负载',lead_ref='F',lead_scope='paired_frame'))
    summary, warning = _publish_planned_answer(answer, {'F':fact})
    assert not warning and 'main.running' in summary['items'][0]['text']
    assert '29.100 ms' in summary['items'][0]['text'] and item['text'] in summary['items'][0]['text']
    for text in ('仅有口径 workbench_main_scheduler。','其他函数 27.65 ms、基线 8.65 ms。',
                 'otherwork 目标 27.65 ms，基线 8.65 ms。', 'work 目标 27.65 ms。',
                 'main.sleep 中 work 目标 27.65 ms、基线 8.65 ms。'):
        bad, warning = _publish_planned_answer(dict(answer, items=[dict(item,text=text)]), {'F':fact})
        assert not bad['items'] and 'must name its measured metric' in warning


def test_planned_summary_accepts_stage_jank_counts_as_a_primary_finding():
    facts = dict(F1=dict(kind='application_behavior', jank_stage_distribution=dict(
        inside=dict(target=2, baseline=2), outside=dict(target=4, baseline=1),
        stage_duration_delta_ns=(99_054_000, 447_072_000))),
        F2=dict(kind='execution_coverage'), F3=dict(kind='startup_frame_evidence'))
    answer = dict(overview='额外卡帧集中在共同阶段外。', overview_refs=['F1'], items=[
        dict(text='共同阶段外目标 4 帧、基线 1 帧，目标多 3 帧。共同阶段目标多耗 99.054 ms 至 447.072 ms。',
             claim='measurement', refs=['F1'])])
    assert _validate(answer, facts, planned=True)['items'][0]['refs'] == ['F1']
    answer['items'][0]['text'] = '共同阶段外目标 40 帧。'
    with pytest.raises(ValueError, match='unbound quantity'):
        _validate(answer, facts, planned=True)


@pytest.mark.parametrize('has_baseline_impact', [True, False])
def test_planned_summary_preserves_independent_bilateral_measurement_and_priority(has_baseline_impact):
    baseline = dict(affected='2 帧')
    if has_baseline_impact:
        baseline['recorded_impact'] = '303.406 ms'
    facts = dict(F1=dict(kind='preanalysis_root', name='测量高负载', points=['measure'],
                         target=dict(affected='2 帧', recorded_impact='357.143 ms'), baseline=baseline),
                 F2=dict(kind='preanalysis_root', name='I/O 阻塞',
                         target=dict(affected='1 帧', recorded_impact='20.109 ms')))
    summary, warning = _publish_planned_answer(dict(
        outline=dict(angle='按独立问题组织', lead_ref='F1', lead_scope='independent', findings=[
            dict(primary_ref='F1', scope='comparable_stage', priority='P1'),
            dict(primary_ref='F2', scope='single_side', priority='P3')]),
        overview='目标记录到测量负载。', overview_refs=['F1'], items=[
            dict(text='measure 共同阶段实测目标 357.143 ms。', claim='mechanism', refs=['F1']),
            dict(text='目标侧 1 帧出现 I/O 阻塞，记录 20.109 ms。', claim='mechanism', refs=['F2'])]), facts)
    assert summary['items'][-1]['priority'] == 'P3'
    if has_baseline_impact:
        item = summary['items'][0]
        assert item['text'] == ('测量高负载（measure）按两侧已保存帧分别统计。目标 2 帧，记录时长 357.143 ms。'
                                '基线 2 帧，记录时长 303.406 ms。')
        assert item['scope'] == 'independent' and item['priority'] == 'P1'
        assert 'published using independent root statistics' in warning
    else:
        assert len(summary['items']) == 1
        assert 'common stage requires comparable-stage evidence' in warning


@pytest.mark.parametrize('shared', [False, True])
def test_planned_summary_requires_a_link_to_combine_different_mechanisms(shared):
    facts = dict(F1=dict(kind='preanalysis_root', name='供给不足', category='cpu_supply', root_group_ref='supply'),
                 F2=dict(kind='preanalysis_root', name='I/O 阻塞', category='io_blocking', root_group_ref='io'))
    refs = ['F1', 'F2']
    if shared:
        facts['F3'] = dict(kind='root', preanalysis_groups_by_frame={'frame': ['supply', 'io']})
        refs.append('F3')
    summary, warning = _publish_planned_answer(dict(
        outline=dict(angle='按目标帧的现象归纳', lead_ref='F1', lead_scope='single_side',
                     findings=[dict(primary_ref='F1', scope='single_side')]),
        overview='目标侧有供给不足。', overview_refs=['F1'],
        items=[dict(text='该帧出现供给不足和 I/O 阻塞。', claim='mechanism', refs=refs)]), facts)
    assert bool(summary['items']) is shared
    assert ('shared frame or dependency' in warning) is not shared


def test_saved_frame_evidence_locates_each_frames_own_source_and_keeps_scope(tmp_path):
    import hashlib
    import json
    from perfsage.vnext.operation_summary_saved_frames import saved_frame_evidence

    operation = dict(app_name='app', test_scene_name='case', atom_scene_operation='open')
    path = tmp_path/'input.jsonl'
    frames = [dict(observation_id=side, side=side, source_id=side, metric_kind='jank',
                   start_ns=start, end_ns=end, frame_metrics=dict(vsync_id=vsync),
                   conclusions=[dict(root_group_ref='saved', evidence='measure 调用 2 次。')])
              for side, start, end, vsync in [('target', 120, 130, 1), ('baseline', 45, 55, 2)]]
    payload = '\n'.join(json.dumps(record) for record in [dict(operation=operation), *frames]).encode()
    path.write_bytes(payload)
    evidence = dict(saved_input_path=str(path), saved_input_sha256=hashlib.sha256(payload).hexdigest())
    stage = dict(start={side:dict(kind='bind') for side in ('target', 'baseline')},
                 end={side:dict(kind='focus_change') for side in ('target', 'baseline')},
                 windows=dict(target=[100, 120], baseline=[50, 60]))
    execution = dict(stages=[stage], frame_refs=dict(target=['target'], baseline=['baseline']))
    row = dict(operation, target_count=1, baseline_count=1,
               operation_evidence=dict(execution_flow=dict(executions=[execution])))
    facts, placement = saved_frame_evidence(row, evidence, lambda:None)
    assert placement['end_anchor'] == '窗口焦点变化回调'
    assert placement['counts']['after'] == dict(target='1 帧', baseline='0 帧')
    assert placement['counts']['overlaps_boundary'] == dict(target='0 帧', baseline='1 帧')
    assert facts[0]['preanalysis_groups_by_frame'] == {'target': ['saved']}
    assert facts[0]['findings'][0]['saved_observation'] == 'measure 调用 2 次。'
    assert saved_frame_evidence(dict(row, baseline_count=2), evidence, lambda:None)[1] is None
    assert saved_frame_evidence(dict(row, atom_scene_operation='close'), evidence, lambda:None) == ([], None)


def test_saved_lookup_reads_all_frames_and_only_matched_baselines(tmp_path):
    import hashlib
    import json
    from perfsage.vnext.operation_summary import _prepare_operation_summary

    row = dict(app_name='app', test_scene_name='case', atom_scene_operation='open')
    path = tmp_path/'input.jsonl'
    function = dict(name='measure', calls=2, exclusive_running_ns=2350000)
    frames = [dict(observation_id=str(i), side='target', metric_kind='jank', start_ns=0, end_ns=100,
                   frame_metrics=dict(vsync_id=i),
                   comparison=dict(matched=i!=0, reference_only=i==1),
                   baseline=dict(vsync_id=42, frame_analysis=dict(candidate_audit=[dict(function_detail=function)])),
                   conclusions=[dict(root_group_ref='same', root_cause='wait', evidence='worker Runnable 3 ms')])
              for i in range(3)]
    payload = '\n'.join(json.dumps(record) for record in [dict(operation=row), *frames]).encode()
    path.write_bytes(payload)
    investigation = dict(saved_input_path=str(path), saved_input_sha256=hashlib.sha256(payload).hexdigest())
    prepared = _prepare_operation_summary(row, SETTINGS, lambda:None, has_baseline=True,
                                          investigation=investigation, source_inputs=None)
    catalog = prepared['payload']['evidence_lookup']['saved_frames']
    assert set(catalog) == {'0','1','2','1/baseline','2/baseline'}
    assert catalog['1/baseline']['paired_target_id'] == '1'
    assert catalog['2/baseline']['paired_target_id'] == '2'
    read = next(tool for tool in prepared['tools'] if tool.__name__ == 'read_saved_frame_details')
    result = read(['2', '2/baseline'])
    wait, load = [r['evidence'] for r in result['results']]
    assert wait['evidence'] == 'worker Runnable 3 ms'
    assert load['exclusive_running'] == '2.35 ms' and load['allowed_claims'] == ['measurement']
    assert read(['2/baseline'], 'measure') == dict(results=[result['results'][1]], next_offset=None,
                                                   frames={'2/baseline':dict(matched=1, remaining=0)})
    assert result['results'][0]['reference'] in prepared['payload']['facts']


@pytest.mark.parametrize('platform,domain', [('guest','ui'), ('aosp','ui'), ('harmony','ui'), ('harmony','rs')])
def test_operation_uses_selected_frame_ledger_through_editor(monkeypatch, platform, domain):
    from types import SimpleNamespace
    from perfsage.vnext.operation_behavior_report import target_frame_balance
    from perfsage.vnext.version_summary import _frame

    rows = {}
    for identity, status, load, io in [('a','normal',8000,-9000), ('b','jank',0,25000),
                                       ('c','unmatched',4000,0), ('excluded','normal',99000,0)]:
        selected = status != 'unmatched'
        base = dict(load=1000,io=9000) if selected else dict(load=0,io=0)
        target = dict(load=base['load']+load,io=base['io']+io)
        delta = dict(status='measured' if selected else 'new_frame', duration_us=load+io,
                     totals_us=dict(load=load,io=io), breakdown_us=dict(load=dict(main=load)))
        attr = dict(platform=platform,domain=domain,totals_us=target)
        card = dict(target=dict(vsync_id=77,frame_information=dict(frame_attribution=attr,
                    frame_attribution_difference=delta)), baseline_match=dict(matched=selected,reference_only=identity=='a'))
        if selected:
            card['baseline'] = dict(vsync_id=55,observation_id='base-'+identity,frame_status=status,
                                    frame_attribution=dict(totals_us=base))
        rows[identity] = _frame(dict(frame_card=card,side='target',metric_kind='jank',scope={},
            observation_id=identity,source_id=identity,start_ns=1,end_ns=2))
    plan = SimpleNamespace(rows=rows,targets=list(rows),sources={},operation={})
    balance = target_frame_balance(plan,dict(executions=[], restricted_pairs={'excluded':[]}))
    row = dict(app_name='sample',test_scene_name='case',atom_scene_operation='open',
               operation_evidence=dict(frame_count_balance=balance))
    calls = []

    async def respond(settings, prompt, packet, check, *, validate, **kwargs):
        assert '净增帧数越多越靠前' not in prompt
        if 'facts' in packet:
            calls.append('draft')
            account = packet['frame_count_balance']
            assert not account['omitted_frames']
            groups = {g['status']:g for g in account['regression_by_status']}
            assert groups['normal'] == dict(platform=platform,domain=domain,status='normal',
                                            frames=1,duration_us=-1000,totals_us=dict(load=8000,io=-9000))
            assert groups['unmatched']['duration_us'] == 4000
            refs = {f['target_frame']:r for r,f in packet['facts'].items() if f.get('scope')=='frame_ledger'}
            assert refs.keys() == {'a','b','c'}
            return validate(dict(overview='目标负载增加。',overview_refs=[refs['a']],items=[
                dict(text='目标帧 77 的 IO 阻塞增加 25 ms。',claim='measurement',priority='P1',refs=[refs['b']]),
                dict(text='目标帧 77 的负载增加 8 ms。',claim='measurement',priority='P2',refs=[refs['a']])]))
        calls.append('editor')
        assert 'issue_order' not in packet
        frames = packet['unique_target_frames']
        assert frames['a']['baseline_totals_us']['io'] == 9000
        assert frames['a']['finding_ids'] == ['2']
        assert frames['b']['finding_ids'] == ['1']
        assert frames['c']['finding_ids'] == [] and 'baseline_totals_us' not in frames['c']
        assert frames['excluded']['excluded']
        return validate(dict(priorities={'1':'P2','2':'P1'}, overview=[dict(finding_id='2',text='目标负载增加。')]))

    monkeypatch.setattr(summary_agent,'request_report_json',respond)
    result = compose_operation_summary(row, SETTINGS, lambda:None, has_baseline=True)
    revision = result['operation_evidence']['operation_summary']
    assert calls == ['draft','editor']
    assert revision['last_attempt']['status'] == 'succeeded' and 'validation_warning' not in revision
    assert '负载增加' in revision['items'][0]['text']


def test_no_new_jank_does_not_promote_shared_only_findings(monkeypatch):
    from perfsage.vnext import operation_summary
    balance = dict(text='双方均丢帧 3 对。',has_issue_ledger=True,
                   regression_by_status=[dict(status='jank',frames=3)])
    payload = dict(frame_count_balance=balance,phase='first',investigation={},
                   facts={'F1':dict(scope='operation_pattern',baseline_status='jank')})
    prepared = dict(payload=payload,input_id='test',first_summary=None,single_story=False,tools={},prompt='')
    monkeypatch.setattr(operation_summary,'_prepare_operation_summary',lambda *args,**kwargs:prepared)
    monkeypatch.setattr(summary_agent,'request_report_json',lambda *args,**kwargs:pytest.fail('unexpected model call'))
    result = compose_operation_summary({},dict(operation_harness='langgraph'),lambda:None,has_baseline=True)
    summary = result['operation_evidence']['operation_summary']
    assert summary['items']==[] and '新增丢帧' in summary['overview']['text']
    assert summary['jank_review']['text']==balance['text']


def test_auxiliary_statistics_keep_native_alignment_and_signed_groups():
    from perfsage.vnext.operation_behavior_report import aligned_operation_statistics

    def frame(key, status, domain, amount):
        return dict(observation_id=key,execution_id='1.1',target=77,baseline=55 if status!='unmatched' else None,
                    inside=False,domain=domain,platform='harmony',status=status,
                    target_totals_us={'load':1000+amount},baseline_totals_us={'load':1000},
                    frame_attribution_difference=dict(duration_us=amount,totals_us={'load':amount}))

    frames = [frame('a','normal','ui',2000), frame('b','normal','ui',-100),
              frame('c','jank','ui',5000), frame('d','normal','rs',3000)]
    for f, us in zip(frames[:2], [2400,900]):
        f['frame_attribution_difference']['issue_operands'] = [
            dict(key=['load','main','draw'],title='draw',target_us=us,baseline_us=1000)]
    added = frame('e','unmatched','rs',8000)
    added.update(target_totals_us={'load':8000},baseline_totals_us=None)
    frames.append(added)
    frames.append(dict(frame('skip','jank','ui',84000),excluded=True))
    clock = dict(application='app<name>',thread_id=20,frames=3,
                 stages=[[0,10000,1,1,False,1,1],[10000,20000,1,2,False,2,0]],missing=[[15000,20000]])
    row = dict(operation_alignment=[dict(execution_id='1.1',platform='harmony',target=clock,baseline=clock)])
    evidence = dict(frame_count_balance=dict(target_frames=frames),
                    execution_flow=dict(executions=[dict(execution_id='1.1',comparable_counts=dict(target=2,baseline=1))]))
    html = ('<details class="root-statistics-section"><summary><h3 style="display:inline">预分析根因统计</h3></summary>'
            '<p>旧统计</p></details><!-- operation-difference-details -->')
    content, result = aligned_operation_statistics(row,evidence,html)
    assert content.count('data-frame-ledger=') == 4 and '旧统计' not in content
    assert content.count('data-frame-ledger="target"') == content.count('data-frame-ledger="regression"') == 2
    assert '鸿蒙 UI · 3 帧 · 帧长差 +6.900 ms' in content
    assert '鸿蒙 RS · 2 帧 · 帧长差 +11.000 ms' in content
    assert '1 帧未选定基线' in content and '+84.000' not in content
    assert content.count('data-observations="a b c"')==2
    assert '新增丢帧 · 基线正常' not in content and '双方丢帧' not in content
    details = result['details_html']
    assert '区间内丢帧 2 / 1' in details and '未完整落入区间 77 → 55' in details
    assert '排除 0.015–0.020 s' in details and '对应组 2' in details and 'app&lt;name&gt;' in details
    from perfsage.vnext.operation_behavior_report import frame_ledger_evidence
    isolated = frame_ledger_evidence(dict(frame_metrics=dict(frame_attribution=dict(
        platform='harmony',domain='ui',totals_us={'load':300}))),False)
    partial = dict(frame_count_balance=dict(target_frames=[dict(isolated,observation_id='solo',execution_id='1.1')]))
    single, _ = aligned_operation_statistics({},partial,html)
    assert 'data-frame-ledger="target" data-observations="solo"' in single
    assert '缺少可用的差异量测' in single
    assert 'details_html' not in evidence
    assert aligned_operation_statistics(row,{},html)==(html,{})
    assert '一级分类</th><th scope="col">二级分类' in content
    assert '劣化帧数' in content and '只统计帧卡' not in content
    assert '同一根因在同一帧只计一次' not in content
    assert 'data-ledger-issue' not in content and 'data-ledger-group' not in content


def test_comparison_keeps_cluster_parts_without_charging_their_parent_again():
    from perfsage.vnext.operation_behavior_report import issue_operands
    sides = [dict(breakdown_us={'supply':{'cluster':us,'priority_insufficient':1}},
                  cluster_us={'higher_capacity_busy':us}) for us in (350,125)]
    issues = issue_operands(*sides,dict(status='measured'))
    assert [r['title'] for r in issues]==['优先级不足','高算力核被占用']
    assert sum(r['target_us'] for r in issues)==351
    assert sum(r['baseline_us'] for r in issues)==126


@pytest.mark.parametrize('status,prior,label', [
    ('normal',100,'劣化'), ('normal',0,'新增'), ('unmatched',0,'未匹配')])
def test_operation_issue_change_uses_issue_baseline_not_jank_status(status, prior, label):
    from perfsage.vnext.operation_summary import _finish_operation
    fact = dict(baseline_status=status, domain='ui', category='load', frames=1, unmatched_frames=int(status=="unmatched"), positive_frames=1,
                executions=1, samples=[], target_frames=1, baseline_frames=int(bool(prior)),
                target_us=500, baseline_us=prior, delta_us=500-prior, target_mean='0.500 ms',
                baseline_mean=f'{prior/1000:.3f} ms', increase=f'{(500-prior)/1000:.3f} ms')
    summary = dict(impact_ordered=True,overview=dict(refs=['F1']),
                   items=[dict(refs=['F1'],priority='P1')])
    _finish_operation({}, {}, summary, {'F1':fact}, 'first', 'input', {}, None, balance=dict(text=''))
    line = summary['items'][0]['impact_comparison']
    assert '该帧增加' in line and 'net_impact_note' not in summary['items'][0]
    assert ('按零记账' in line)==(status=='unmatched')
    item = summary['items'][0]
    assert item['new_issue']==(label=='新增')
    assert item['impact_scope']==('，1 帧耗时增加，帧均增加 0.400 ms' if prior else '，1 帧耗时增加，帧均增加 0.500 ms')


@pytest.mark.parametrize('group', ['sleep','d'])
def test_blocking_pattern_uses_native_leader_and_only_resolved_net_changes(group):
    from perfsage.vnext.blocking_evidence import blocking_evidence, attach_wait_evidence, present_wait_evidence
    leader = dict(thread_name='Worker', thread_id=7, incarnation=1, waiting_thread_id=1, exclusive_us=5200)
    part = dict(leader, waiter='App', role='main', part='blocker_load', impact_us=4700,
                other_functions=[dict(function_name='parse',running_time=4.8)])
    target = dict(entry_blockers={group:[leader]}, wait_rows={group:[part]})
    delta = dict(status='measured', totals_us={group:3200}, wait_rows={
        group:[dict(part, target_us=4700, baseline_us=1900, impact_us=2800)]})
    details = blocking_evidence(target, delta, {})
    assert 'parse' in details[0]['text'] and '1.900 → 4.700 ms（+2.800 ms）' in details[0]['text']
    fallback = blocking_evidence(target,dict(delta,wait_rows={},window_basis_changed=True),{})[0]
    assert '未核实' in fallback['text'] and '+2.800' not in fallback['text']
    delta['blocking_evidence']=details
    def sample(i, status, domain='ui'):
        return dict(observation_id=i,target=15,baseline=25,status=status,execution_id=i,domain=domain,
                    frame_attribution_difference=delta)
    evidence=dict(frame_count_balance=dict(target_frames=[sample('a','normal'),sample('b','normal'),
        sample('c','jank'),sample('d','normal','rs'),dict(sample('e','normal'),excluded=True)]))
    facts={'F1':dict(target_frame='a', primary=dict(state=group,thread_role='main'))}
    attach_wait_evidence(facts.values(),evidence)
    item = dict(refs=['F1'], text='原等待量测')
    summary=dict(overview=dict(text='阻塞对象未定位。',refs=['F1']),items=[item])
    present_wait_evidence(summary,facts)
    assert 'App被Worker阻塞' in item['title'] and '2 帧有 2 帧' in item['text']
    assert '净增加 5.600 ms' in item['title'] and '影响 2 个丢帧' in item['title']
    assert 'VSync' not in item['text'] and 'VSync 15' in item['sample_observations'][0]
    assert '未定位' not in summary['overview']['text']


@pytest.mark.parametrize('version', [False, True])
def test_wait_sample_keeps_issue_label_separate(version):
    from perfsage.vnext.blocking_evidence import present_wait_evidence
    facts = dict(F1=dict(operation='启动', blocking_detail='等待 Worker'),
                 F2=dict(operation='启动', blocking_detail=dict(title='等待', text='Worker 持锁')))
    item = dict(refs=['F1', 'F2'], title='锁等待', text='等待增加')
    present_wait_evidence(dict(items=[item]), facts, version=version)
    assert item['title'] == '锁等待'
    if version:
        assert item['text'] == '等待增加\n启动，Worker 持锁'
    else:
        assert item['sample_observations'] == ['Worker 持锁']


@pytest.mark.parametrize('group', ['sleep','d'])
def test_wait_increase_keeps_known_workers_under_pruned_parent(group):
    from perfsage.vnext.blocking_evidence import wait_increases
    worker = dict(role='main',part='blocker_priority_inversion',waiter='UI',thread_name='Worker',
                  thread_id=2,impact_us=4000,target_us=4000,baseline_us=0,
                  target_priority_pairs=[dict(main_priority=53,blocker_priority=20)])
    change = dict(totals_us={group:1500},breakdown_us={group:dict(common_parent=1500)},
                  wait_rows={group:[worker,dict(worker,thread_name='Other',impact_us=-2500)]})
    entry, = wait_increases(change)[group]
    assert 'UI被Worker阻塞，优先级反转新增 4.000 ms' in entry['title']
    assert '阻塞线程优先级 20，主线程优先级 53' in entry['title']
    assert '目标 4.000 ms，基线 0.000 ms' == entry['text']
    assert change['totals_us'][group] == 1500


def test_lock_delta_separates_same_object_from_different_peer_contributions():
    from perfsage.vnext.blocking_evidence import blocking_evidence
    lock = dict(lock_group=['art_runtime_lock','Mutex'], role='main', title='Mutex锁竞争',
                duration_us=18000, leader=dict(thread_name='worker-A', thread_id=7,
                contribution_us=16000, mechanism='priority_inversion', mechanism_us=15500,
                priority_pairs=[dict(blocker_priority=10, main_priority=53)]))
    prior = dict(lock,duration_us=5000,leader=dict(thread_name='worker-B', thread_id=7,
                 contribution_us=4000,mechanism='load',mechanism_us=3900))
    changes = [dict(lock,target_us=18000,baseline_us=5000,delta_us=13000)]
    result = blocking_evidence(dict(lock_groups=[lock]),dict(status='measured',lock_changes=changes),
                               dict(lock_groups=[prior]))
    text = result[0]['text']
    assert '5.000 → 18.000 ms（+13.000 ms）' in text
    assert 'worker-A' in text and 'worker-B' in text
    assert '阻塞线程优先级 10，主线程优先级 53' in text
    assert '不一定是持锁者' in text and '+12.000' not in text


@pytest.mark.parametrize('platform', ['guest', 'android', 'openharmony'])
def test_pattern_order_keeps_running_and_unknown_measurements(platform):
    from perfsage.vnext.operation_summary import _frame_regressions, operation_patterns, pattern_order
    frames = [dict(platform=platform, domain='ui', status='normal', execution_id='A',
                   frame_attribution_difference=dict(duration_us=7000, totals_us=dict(running=5000, other_wait=2000)))]
    patterns = list(operation_patterns(frames, _frame_regressions(frames)))
    del patterns[0]['changes']['other_wait']['mean_net_ms']
    summary = dict(items=[])
    pattern_order(summary, {}, patterns)
    line, = summary['pattern_overview']
    assert '运行时间帧均 +5.000 ms' in line and '1 帧的运行时间增加' in line
    assert 'other_wait帧均 未提供' in line
    pattern_order(summary, {}, [dict(patterns[0], changes={'other_wait': patterns[0]['changes']['other_wait']})])
    assert '1 帧的other_wait增加' in summary['pattern_overview'][0]


def test_operation_patterns_use_all_valid_pairs_and_keep_story_indices():
    from perfsage.vnext.operation_summary import _frame_regressions, operation_patterns, pattern_order
    def sample(i, status, load, io):
        return dict(platform='guest',domain='ui',status=status,execution_id=i,observation_id=i,
                    frame_attribution_difference=dict(duration_us=load+io,totals_us=dict(load=load,io=io)))
    frames=[sample(1,'normal',5000,2101),sample(2,'normal',3000,-100),
            sample(3,'jank',200,100000),dict(sample(4,'normal',1,80000),excluded=True)]
    patterns=list(operation_patterns(frames,_frame_regressions(frames)))
    assert patterns[0]['changes']['io']==dict(mean_net_ms='+1.001 ms',positive_frames=1,executions=1)
    assert patterns[0]['changes']['load']==dict(mean_net_ms='+4.000 ms',positive_frames=2,executions=2)
    summary=dict(items=[dict(priority='P1',refs=['a']),dict(priority='P1',refs=['b'])])
    pattern_order(summary,{'a':dict(category='io_blocking'),'b':dict(category='function_load')},patterns)
    assert summary['reading_order']==[1,0] and summary['items'][0]['refs']==['a']
    assert '高负载帧均 +4.000 ms' in summary['pattern_overview'][0]


@pytest.mark.parametrize('platform,domain', [('guest','ui'), ('android','ui'), ('openharmony','ui'), ('openharmony','rs')])
def test_operation_issue_change_precedes_example_pruning(platform,domain):
    from perfsage.vnext.operation_behavior_report import issue_deltas
    from perfsage.vnext.operation_summary import operation_patterns, _frame_regressions
    def frame(identity, changes):
        rows = [dict(name='measure',role='main',delta_us=v) for v in changes]
        rows.append(dict(name='entry',role='main',delta_us=9000,frame_entry=True))
        points = issue_deltas(dict(function_changes=rows,lock_changes=[
            dict(role='main',lock_group=['art_runtime_lock','L'],delta_us=2000),
            dict(role='render',lock_group=['art_runtime_lock','L'],delta_us=1000)]), False)
        return dict(platform=platform,domain=domain,status='normal',observation_id=identity,
                    frame_attribution_difference=dict(duration_us=sum(changes)+3000,
                        totals_us=dict(load=sum(changes),lock=3000),issue_deltas=points))
    frames=[frame('a',[2000,4000,-1000]),frame('b',[-500]),frame('c',[])]
    group,=operation_patterns(frames,_frame_regressions(frames))
    load,=[r for r in group['issues'] if r['category']=='load']
    assert (load['point'],load['positive_frames'],load['mean_net_ms'],load['net_ms'])==(
        'measure',1,'+1.500 ms','+4.500 ms')
    assert {(r['role'],r['net_ms']) for r in group['issues'] if r['category']=='lock'}=={
        ('main','+6.000 ms'),('render','+3.000 ms')}
    assert issue_deltas(dict(functions=[dict(role='main',name='draw',load_us=700)]),True)==[
        ['load','main','draw',700]]


def test_saved_frame_pagination_preserves_each_requested_frame():
    from perfsage.vnext.operation_summary_tools import evidence_tools

    frames = {key: dict(side='target', vsync=idx,
                        measurements=[dict(root_cause=f'cause {n}') for n in range(size)])
              for idx, (key, size) in enumerate([('first', 7), ('second', 2), ('last', 1)])}
    tools, _ = evidence_tools({}, {}, [], {}, lambda:None, saved_frames=frames)
    read, = tools
    requested = ['first', 'second', 'last', 'absent']
    first = read(requested)
    assert [r['evidence']['observation_id'] for r in first['results']][:3] == requested[:3]
    assert first['frames']['first'] == dict(matched=7, remaining=4)
    assert first['frames']['absent'] == dict(matched=0, remaining=0)
    last = read(requested, offset=first['next_offset'])
    assert last['next_offset'] is None and all(not v['remaining'] for v in last['frames'].values())
    assert len({r['reference'] for r in first['results'] + last['results']}) == 10


def test_folded_details_are_validated_beyond_the_headline():
    facts = {'F1':dict(kind='root', evidence='等待 83.65 ms')}
    detail = '本侧的阻塞线程处于就绪状态。' * 15
    item = dict(claim='mechanism', refs=['F1'], text='一帧等待工作线程。'+detail+'等待 83.65 ms。')
    answer = dict(overview='操作观测。', overview_refs=['F1'], items=[item])
    assert len(item['text']) > 190
    assert _validate(answer, facts, planned=True)['items'][0]['text'] == item['text']
    item['text'] += '另有 100 ms。'
    with pytest.raises(ValueError, match='unbound quantity'):
        _validate(answer, facts, planned=True)


def test_operation_problem_brings_multiple_frames_under_one_headline():
    facts = {f'T{i}': dict(kind='root', vsync=i, evidence=f'列表绑定 {i} ms') for i in range(1,7)}
    answer = dict(outline=dict(angle='按具体工作', lead_ref='T1', lead_scope='operation'),
                  overview='多帧列表绑定占用主线程。', overview_refs=['T1'],
                  items=[dict(title='列表绑定在多个样本重复出现', text='代表帧中绑定耗时 6 ms。',
                              claim='mechanism', scope='single_side', refs=list(facts), priority='P2')])
    result, warning = _publish_planned_answer(answer, facts)
    assert not warning and result['show_operation_overview']
    issue, = result['items']
    assert issue['text'].startswith(answer['items'][0]['title']+'。') and issue['refs'] == list(facts)


def test_supply_table_keeps_observed_cores_separate_from_next_info():
    from perfsage.vnext.operation_summary_saved_frames import _cpu_placement

    band = dict(thread_id=10, segments=[dict(cpu=5, min_frequency=807000, max_frequency=1000000),
                                      dict(cpu=5, min_frequency=965000, max_frequency=1484000)])
    record = dict(source_id='s', thread_id=10, frame_card=dict(target=dict(analysis_results=[
        dict(thread_id=10, investigation_detail=dict(epochs=[
            dict(format='harmony_next_info_7', allowed_cpus=[5, 7])]))]),
        trace_evidence=dict(target=dict(source_id='s', supply_bands=[band]))))
    placement = _cpu_placement(record)
    assert placement[0]['observed_cpus'] == [dict(cpu=5, minimum='807 MHz', maximum='1484 MHz')]
    assert placement[0]['next_info_allowed_cpus'] == [(5, 7)]
    missing = dict(placement[0], next_info_allowed_cpus=[])
    facts = dict(F1=dict(kind='preanalysis_root', name='供给不足', category='cpu_supply', root_group_ref='r'),
                 F2=dict(kind='saved_frame_observation', side='target', vsync_id=1, cpu_placement=placement,
                         preanalysis_groups_by_frame={'target': ['r']}),
                 F3=dict(kind='saved_frame_observation', side='baseline', vsync_id=2, cpu_placement=[missing],
                         preanalysis_groups_by_frame={'baseline': ['r']}))
    summary, warning = _publish_planned_answer(dict(
        outline=dict(angle='按供给问题组织', lead_ref='F1', lead_scope='independent',
                     findings=[dict(primary_ref='F1', scope='independent')]),
        overview='目标侧供给不足。', overview_refs=['F1'],
        items=[dict(text='目标侧供给不足。', claim='mechanism', refs=['F1'])]), facts)
    assert not warning
    item, = summary['items']
    assert item['refs'] == ['F1', 'F2', 'F3']
    assert [row[-1] for row in item['evidence_table']['rows']] == ['允许 CPU 5、7', '未保存有效 next_info']


def test_planned_summary_retains_supported_observation_when_an_extra_clause_fails():
    facts = dict(F1=dict(kind='preanalysis_root', name='I/O 阻塞', root_group_ref='io',
                         target=dict(affected='1 帧', recorded_impact='20.109 ms')),
                 F2=dict(kind='saved_frame_observation', preanalysis_groups_by_frame={'frame': ['io']}))
    summary, warning = _publish_planned_answer(dict(
        outline=dict(angle='按观测问题组织', lead_ref='F1', lead_scope='single_side',
                     findings=[dict(primary_ref='F1', scope='single_side', priority='P3')]),
        overview='目标出现 I/O 阻塞。', overview_refs=['F1'], items=[
            dict(text='目标 VSync 4410 出现 I/O 阻塞 20.109 ms；另有 99 ms 等待。',
                 claim='mechanism', refs=['F1', 'F2'])]), facts)
    item, = summary['items']
    assert item['text'] == '目标 VSync 4410 出现 I/O 阻塞 20.109 ms。'
    assert item['priority'] == 'P3'
    assert 'unbound quantity' in warning


def test_frame_binding_failure_preserves_original_report_for_operation_summary(tmp_path, monkeypatch):
    from perfsage.vnext.summary_framewise import _saved_interval_output

    (tmp_path/'report.md').write_text('# 回答\n\n布局线程出现就绪等待 12 ms。', encoding='utf-8')
    output = _saved_interval_output(tmp_path, [], handoff={'investigation_id': 'frame'}, observation_id='f1')
    assert output['frame_binding_error'] == 'ValueError: Codrax final artifact is missing the Workbench frame result'
    assert output['investigation_json']['reason_code'] == 'frame_binding_failed'
    frame = dict(output, status='partial', comparison_id='frame', target_observation_id='f1')
    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        fact = evidence['facts']['F1']
        assert fact['kind'] == 'investigation_excerpt'
        assert fact['observation'] == '布局线程出现就绪等待 12 ms。'
        return validate(dict(overview='调查报告记录了 12 ms 的等待。', overview_refs=['F1'], items=[]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    result = compose_operation_summary({}, SETTINGS, lambda: None, has_baseline=False,
                                       investigation=dict(frame_comparisons=[frame]))
    summary = result['operation_evidence']['operation_summary']
    assert summary['overview']['text'] == '调查报告记录了 12 ms 的等待。'
    assert summary['last_attempt']['status'] == 'succeeded'


def test_html_investigation_excerpt_cannot_supply_quantities_or_confirm_roots():
    frame = dict(comparison_id='one', status='partial', target_observation_id='f1',
        answer_html='<body><h1>问题</h1><p>输入指令</p><h1>回答</h1><p>布局线程就绪等待 12 ms。</p></body>')
    excerpts,coverage = _investigation_facts(dict(frame_comparisons=[frame]), lambda: None)
    excerpt,=excerpts
    assert excerpt['observation']=='布局线程就绪等待 （数值未核验）。'
    assert coverage['with_investigation_text']==coverage['without_structured_evidence']==1
    facts={'F1':excerpt}
    answer=dict(overview='调查报告记录了等待现象。', overview_refs=['F1'], items=[])
    with pytest.raises(ValueError, match='unbound quantity'):
        _validate(dict(answer, overview='调查报告记录等待 12 ms。'),facts)
    for claim in ('mechanism','measurement','frame_cause','behavior','investigation_observation'):
        with pytest.raises(ValueError,match='Integrate'):
            _validate(dict(answer,items=[dict(text='布局线程出现就绪等待。',claim=claim,refs=['F1'])]),facts)
    facts['F2']=dict(kind='preanalysis_root',root_group_ref='layout')
    excerpt['preanalysis_groups_by_frame']={'f1':['io']}
    with pytest.raises(ValueError,match='share an observation'):
        _validate(dict(answer,items=[dict(text='布局阶段出现就绪等待。',claim='mechanism',refs=['F2','F1'])]),facts)


@pytest.mark.parametrize('basis,expected', [('frame', True), ('operation_reference', False)])
def test_reference_window_cannot_confirm_frame_cause(basis, expected):
    root = dict(side='target', source_id='trace', causal_qualifier='proven',
                window_scope=dict(role='requested_scope_principal',
                                  query_window_start_ts=1.0, query_window_end_ts=2.0),
                query_subject_scope=dict(request_binding='requested_thread_id', query_target=dict(tid=7)))
    record = dict(context_basis=basis, investigation_target_ids=['f1'],
                  target_frame=dict(source_id='trace', thread_id=7, start_ns=10**9, end_ns=2*10**9))
    assert root_proves_frame_cause(record, root) is expected


def test_codrax_evidence_preserves_mechanism_and_breakdown_semantics():
    frame = dict(status='succeeded', comparison_id='one', context_basis='operation_reference',
                 target_frame=dict(observation_id='f', vsync_id=7),
                 investigation_json=dict(roots=[dict(
                     side='target', mechanism='priority_inversion', summary='低优先级依赖候选',
                     impact_ms=12.0, impact_caliber='effective_attribution', causal_qualifier='proven',
                     mechanism_qualifier='lower_priority_dependency_candidate',
                     impact_breakdown=dict(runnable_seconds=.009, running_deficit_seconds=.003))]))
    evidence, _ = _investigation_facts(dict(frame_comparisons=[frame]), lambda: None)
    root = evidence[0]
    assert root['scope'] == 'reference'
    assert root['causal_qualifier'] == 'proven' and root['frame_cause_confirmed'] is False
    assert root['mechanism_qualifier'] == 'lower_priority_dependency_candidate'
    assert root['impact_breakdown'] == dict(runnable='9.000 ms', running_deficit='3.000 ms')
    assert 'affected' not in root


def test_report_json_repair_reuses_the_retry_budget_with_validation_feedback(monkeypatch):
    import asyncio
    attempts = []

    async def request(settings, prompt, evidence, check, **kwargs):
        attempts.append(prompt)
        return {'attempt': len(attempts)}

    def validate(response):
        if response['attempt'] == 1:
            raise ValueError('first reference cannot support this claim')
        return response

    monkeypatch.setattr(summary_agent, 'request_operation_json', request)
    assert asyncio.run(summary_agent.request_report_json(
        SETTINGS, 'prompt', {}, lambda: None, max_tokens=100, validate=validate, repair_validation=True))
    assert attempts[0] == 'prompt'
    assert 'first reference cannot support this claim' in attempts[1]


def test_report_json_retries_invalid_tool_response_with_saved_evidence(monkeypatch):
    import asyncio
    import json

    attempts = []
    evidence = {'facts': {'F1': 'saved'}}

    async def request(settings, prompt, supplied, check, **kwargs):
        attempts.append(kwargs.get('evidence_tools', ()))
        if len(attempts) == 1:
            supplied['facts']['T1'] = 'read during the first attempt'
            raise json.JSONDecodeError('Expecting value', '', 0)
        assert supplied['facts'] == {'F1': 'saved', 'T1': 'read during the first attempt'}
        return {'overview': 'reviewed'}

    monkeypatch.setattr(summary_agent, 'request_operation_json', request)
    assert asyncio.run(summary_agent.request_report_json(
        SETTINGS, 'prompt', evidence, lambda: None, max_tokens=100, evidence_tools=(len,))) == {'overview': 'reviewed'}
    assert attempts == [(len,), ()]


def test_paired_window_states_replace_unstructured_wait_claim_for_operation_only(monkeypatch):
    report = """主线程单侧有一段 19 ms 连续睡眠。

| 对比项 | 基线 doFrame | 目标 doFrame | 差值 |
|---|---|---|---|
| 主线程 sleep 整窗 | 10 ms | 20 ms | 推算 +10 ms |
| 主线程 runnable 整窗 | 3 ms | 4 ms | +2 ms |
| 遍历内 sleep | 8 ms | 22 ms | +14 ms |
"""
    comparison = dict(metric='layout', baseline=dict(value=30_000_000, coverage='complete'),
                      current=dict(value=45_000_000, coverage='complete', caliber='closed_sync_span'),
                      delta=15_000_000)
    frame = dict(status='succeeded', investigation_id='window', context_basis='comparable_stage',
                 target_frame=dict(observation_id='f1'), answer_markdown=report,
                 investigation_json=dict(comparisons=[comparison]))
    facts, _ = _investigation_facts(dict(frame_comparisons=[frame]), lambda: None,
                                   include_report_text=True, review_comparison=True)
    assert [fact['metric'] for fact in facts] == ['主线程整窗 sleep', 'layout']
    assert (facts[0]['baseline'], facts[0]['target'], facts[0]['difference']) == ('10 ms', '20 ms', '+10 ms')
    assert not facts[0]['frame_cause_confirmed']
    original, _ = _investigation_facts(dict(frame_comparisons=[frame]), lambda: None, include_report_text=True)
    assert original[-1]['kind'] == 'investigation_excerpt'
    assert '19 ms 连续睡眠' in original[-1]['observation']

    async def request(settings, prompt, evidence, check, **kwargs):
        assert any(fact.get('metric') == '主线程整窗 sleep' for fact in evidence['facts'].values())
        assert not any(fact.get('category') == 'sleep_dependency' for fact in evidence['facts'].values())
        assert evidence['first_summary'] == dict(overview='', items=['布局阶段变慢。'])

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    first = dict(phase='first', overview=dict(text='观察到单侧等待 19 ms。'),
                 items=[dict(text='等待为 19 ms。'), dict(text='布局阶段变慢。')])
    row = dict(operation_statistics=dict(retained_statistics=[dict(
        title='单侧等待', root_cause_id='sleep_dependency', statistics=dict(target_frames=1, target_ns=19_000_000))]),
        operation_evidence=dict(operation_summary=first))
    revised = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=True,
                                        investigation=dict(frame_comparisons=[frame]))
    retained = revised['operation_evidence']['operation_summary']
    assert retained['overview'] == first['overview']
    assert retained['items'] == first['items']


def test_comparison_summary_passes_each_side_startup_evidence(monkeypatch):
    row = dict(target_count=3, baseline_count=1,
               operation_statistics=dict(retained_statistics=[dict(title='测量高负载',
                   statistics=dict(target_frames=2, target_ns=50_000_000,
                                   baseline_comparison=dict(target_frames=1, target_ns=10_000_000)))]),
               operation_evidence=dict(summary_html='<p>操作级可比 1 次。</p>'),
               startup_state_comparison=dict(status='unknown', executions=[
                   dict(side='target', state='cold', reason='bindApplication_observed'),
                   dict(side='baseline', state='unknown', reason='operation_bounds_unavailable'),
               ]))

    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        startup = evidence['facts']['F2']
        assert startup['step'] == 2
        assert startup['status'] == 'unknown'
        assert startup['executions'] == [
            dict(side='target', state='cold', reason='bindApplication_observed'),
            dict(side='baseline', state='unknown', reason='原生启动识别未取得操作起止点'),
        ]
        assert '执行 ID 和操作一致、双方有 Trace 且无测试差异时直接对照' in prompt
        assert evidence['facts']['F4'] == dict(kind='preanalysis_root', name='测量高负载',
            target=dict(affected='2 帧', recorded_impact='50.000 ms'),
            baseline=dict(affected='1 帧', recorded_impact='10.000 ms'), allowed_claims=['mechanism'])
        return validate(dict(overview='基线未取得操作起止点，尚不能确认两侧启动条件是否不同。',
                             overview_refs=['F2'], items=[]))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    summary = compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=True)
    assert summary['operation_evidence']['operation_summary']['last_attempt']['status'] == 'succeeded'


@pytest.mark.parametrize('case', ['similar', 'incomplete', 'flagged'])
def test_first_summary_can_distinguish_observed_duration_from_review_threshold(monkeypatch, case):
    flagged = case == 'flagged'
    delta = -200_000_000 if not flagged else -3_000_000_000
    execution = dict(execution_id='a', source_ids=dict(target=['t'], baseline=['b']),
                     observed_windows={'t': (0, 1), 'b': (0, 1)},
                     duration_comparison=dict(target_ns=10_000_000_000 + delta, baseline_ns=10_000_000_000,
                                              delta_ns=delta, suspected=flagged,
                                              trace_coverage_complete=case != 'incomplete'))
    row = dict(operation_evidence=dict(summary_html='<p>同次操作均采到。</p>',
                                      execution_flow=dict(executions=[execution])))

    async def request(settings, prompt, evidence, check, *, validate, **kwargs):
        facts = evidence['facts']
        assert facts['F1']['duration_comparison'] == dict(
            paired_count=1, similar_covered_count=int(case == 'similar'), flagged_count=int(flagged))
        differences = facts['F1']['suspected_duration_differences']
        answer = dict(overview_refs=['F1', 'F2'], items=[])
        if flagged:
            assert differences == [dict(target='7.000 秒', baseline='10.000 秒', delta='-3.000 秒',
                                        direction='目标用时更短', magnitude='3.000 秒')]
            return validate(dict(answer, overview='目标用时短 3.000 秒。应用行为差异未能核对。'))
        assert differences == []
        with pytest.raises(ValueError, match='unbound quantity'):
            _validate(dict(answer, overview='同次操作对照中目标用时短 0.200 秒。'), facts)
        return validate(dict(answer, overview='同次操作执行用时接近，具备对照参考价值。' if case == 'similar'
                             else '两侧已有时长记录，部分区间覆盖待核对。'))

    monkeypatch.setattr(summary_agent, 'request_report_json', request)
    assert compose_operation_summary(row, SETTINGS, lambda: None, has_baseline=True)['operation_evidence'][
        'operation_summary']['last_attempt']['status'] == 'succeeded'


@pytest.mark.parametrize('unsupported',[False, True])
def test_version_summary_uses_accepted_measurements_from_both_operations(monkeypatch,caplog,unsupported):
    rows = []
    for i, delta in enumerate((2, 3)):
        sample = dict(metric='measure', delta=delta * 10**6,
                      baseline=dict(value=10**6, coverage='complete'),
                      current=dict(value=(delta + 1) * 10**6, caliber='closed_sync_span', coverage='complete'))
        frame = dict(status='succeeded', comparison_id=str(i), context_basis='comparable_stage',
                     target_frame=dict(observation_id=str(i), vsync_id=i),
                     investigation_json=dict(comparisons=[sample]))
        rows.append(dict(atom_scene_operation=f'启动{i}', agent_analysis=dict(frame_comparisons=[frame]),
                         operation_evidence=dict(operation_summary=dict(overview=dict(text='测量阶段耗时增加。'),
                                                                        items=[]))))
    rows[1]['operation_evidence']['operation_summary']['validation_warning'] = 'draft fixture'

    calls=[]
    async def request(settings, prompt, evidence, check, **kwargs):
        calls.append(1)
        assert evidence['scope'] == 'version'
        facts = evidence['facts']
        assert [fact['metric'] for fact in facts.values()] == ['measure', 'measure']
        assert [fact['operation'] for fact in facts.values()] == ['启动0', '启动1']
        assert [entry['operation'] for entry in evidence['prior']] == ['启动0']
        assert evidence['shared_measurements'] == [dict(metric='measure', caliber='closed_sync_span',
            scope='comparable_stage', direction='slower', operation_refs={'启动0': ['F1'], '启动1': ['F2']})]
        if unsupported:
            return dict(overview='目标样本多 987 ms。',overview_refs=['F1'],items=[
                dict(text='观察到差异。',claim='measurement',refs=['missing'])])
        return dict(overview='两个启动样本都在 measure 阶段更慢。',
                             overview_refs=['F1', 'F2'], items=[
                                 dict(text='measure 在两项样本中分别多 2 ms 和 3 ms。', claim='measurement', refs=['F1', 'F2']),
                             ])

    monkeypatch.setattr(summary_agent, 'request_operation_json', request)
    html,warning=compose_version_findings(rows, SETTINGS, lambda: None)
    assert len(calls)==1
    if unsupported:
        assert not html
        assert all(reason in warning for reason in ('unbound quantity','at least two operations',"claim 'measurement'"))
        assert 'status=rejected' in caplog.text and 'summary_model_retry' not in caplog.text
    else:
        assert '两个启动样本都在 measure 阶段更慢。' in html and warning is None


def test_planner_skips_do_not_count_as_investigation_intervals():
    from perfsage.vnext.operation_summary import _investigation_facts
    frames = [dict(target_observation_id='a', status='failed'),
              dict(target_observation_id='b', status='not_investigated')]
    facts, coverage = _investigation_facts(dict(frame_comparisons=frames), lambda: None)
    assert not facts
    assert coverage['target_frames'] == 2
    assert coverage['intervals'] == coverage['without_structured_evidence'] == coverage['failed'] == 1
    assert coverage['not_investigated'] == 1
