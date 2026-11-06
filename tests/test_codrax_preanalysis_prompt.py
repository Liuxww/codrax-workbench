import json
from perfsage.vnext.codrax_runner import _request,_prompt
from perfsage.vnext.codrax_context import analysis_context


def finding():
    return dict(observation_id='frame',side='target',metric_kind='jank',thread_id=10,
        start_ns=1_000_000,end_ns=101_000_000,analysis_depth='deep',
        scope=dict(platform='openharmony',vsync_id=2649,threshold_ms=33.3),
        result=dict(states_ns={'running':30_000_000,'sleep':70_000_000},
                    functions=[dict(id=1,name='draw',start_ns=1_000_000,end_ns=101_000_000)],
                    resource_context={'top_running_threads':[{'thread_id':11,'thread_name':'RenderThread'}]}),
        hypotheses=[dict(status='candidate',mechanism='sleep_blocking',reason='draw waits',
                         evidence=[{'thread_id':11,'start_ns':2_000_000,'end_ns':3_000_000}])])


def test_default_cli_prompt_contains_actual_preanalysis_and_harmony_identity():
    row=finding()
    request=_request(row,{'path':'test.ftrace','format':'text_ftrace'})
    prompt=_prompt(request)
    assert 'VSYNC=2649' in prompt
    for required in ('Running','Runnable','Sleep','sched_blocked_reason','60%',
                     '主要根因','帧号关联','draw waits','30000000','RenderThread'):
        assert required in prompt
    assert request['preanalysis']['hypotheses'][0]['reason']=='draw waits'
    assert request['explanation_budget']['required_explanation_ns']==66_700_000
    assert 'emit_answer_document' in prompt and 'replace_trace_root_causes' in prompt
    assert '"root_causes":[]' in prompt and '不要省略选择字段' in prompt
    assert '无法确认则返回 unavailable' not in prompt


def test_context_is_bounded_and_does_not_mutate_or_invent_missing_facts():
    row=finding()
    row['hypotheses']*=100
    row['result']['functions']=[dict(id=i,name='large'+str(i),detail=['x'*10000]*50) for i in range(100)]
    before=json.dumps(row)
    context=analysis_context(row)
    assert len(json.dumps(context,ensure_ascii=False))<=14000
    assert context['hypotheses'][0]['reason']=='draw waits'
    assert context['omitted']['functions']>0
    assert json.dumps(row)==before
    missing=analysis_context({})
    assert missing['states_ns'] is None and missing['unknown_ns'] is None


def test_zero_vsync_is_not_reported_as_unknown():
    row=finding();row['scope']={'do_frame_vsync_id':0}
    assert 'VSYNC=0' in _prompt(_request(row,{'path':'test.ftrace'}))
