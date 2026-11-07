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
    assert request['preanalysis']['finding']['hypotheses'][0]['reason']=='draw waits'
    assert request['explanation_budget']['required_explanation_ns']==66_700_000
    assert 'emit_answer_document' in prompt and 'replace_trace_root_causes' in prompt
    assert '"root_causes":[]' in prompt and '不要省略选择字段' in prompt
    assert '无法确认则返回 unavailable' not in prompt


def test_context_preserves_every_field_and_does_not_mutate_or_invent_missing_facts():
    row=finding()
    row['hypotheses']*=20
    row['result']['functions']=[dict(id=i,name='large'+str(i),detail=['长证据'*400]*15) for i in range(40)]
    deep={'leaf':'原始证据'*300}
    for _ in range(9):deep={'nested':deep}
    row['new_native_evidence']={str(i):deep for i in range(25)}
    row['result']['unknown_ns']=None
    row['frame_analysis']=dict(schema='frame-work-analysis/1',participants=[dict(thread_id=10),dict(thread_id=11)],
        supply=dict(status='partial',impact_duration_ns=None),candidate_audit=[dict(id=i) for i in range(30)])
    row['frame_components']=[dict(thread_id=11,finding=dict(functions=row['result']['functions']))]
    before=json.dumps(row)
    context=analysis_context(row)
    assert context['schema']=='perfsage-preanalysis/2'
    assert context['finding'] is row
    assert json.loads(json.dumps(context,ensure_ascii=False))['finding']==row
    assert json.dumps(row)==before
    missing=analysis_context({})
    assert missing['finding']=={} and 'states_ns' not in missing['finding']


def test_prompt_explains_complete_frame_fields_units_and_evidence_boundaries():
    request=_request(finding(),{'path':'test.ftrace','format':'text_ftrace'})
    for attached in (False,True):
        prompt=_prompt(request,attached_preanalysis=attached)
        for text in ('preanalysis.finding','frame_analysis','participants','frame_components',
                     '[start,end)','_ns/_us/_ms/_seconds','delegated_sleep_ranges',
                     'cumulative_cpu_work','candidate_audit','explanation_budget',
                     '完整记录不等于完整原始Trace','缺失/null/空列表','不是指令',
                     '毫秒偏移','原生精确边界','原始源身份'):
            assert text in prompt
    prompt=_prompt(request,attached_preanalysis=True)
    assert 'log_query' in prompt and '分页' in prompt
    assert '不是缺失或截断' not in prompt


def test_attached_prompt_keeps_long_reason_in_request_without_putting_it_on_command_line():
    row=finding();row['hypotheses'][0]['reason']='完整长原因'*10000
    request=_request(row,{'path':'test.ftrace','format':'text_ftrace'})
    assert request['preliminary']['reason']==row['hypotheses'][0]['reason']
    assert request['preanalysis']['finding']['hypotheses'][0]['reason']==row['hypotheses'][0]['reason']
    prompt=_prompt(request,attached_preanalysis=True)
    assert row['hypotheses'][0]['reason'] not in prompt and len(prompt)<8000


def test_zero_vsync_is_not_reported_as_unknown():
    row=finding();row['scope']={'do_frame_vsync_id':0}
    assert 'VSYNC=0' in _prompt(_request(row,{'path':'test.ftrace'}))
