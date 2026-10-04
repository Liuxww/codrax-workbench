import json

import pytest

from perfsage.vnext.investigation import analyze_observation
from perfsage.vnext.window_report import build_fence_window_payload, render_fence_window_report


@pytest.mark.parametrize('kind,expected',[
    ('missing_scheduler','缺少 Running、Runnable、D 或 IO 调度事实'),
    ('incomplete_functions','没有完整叶子函数证据'),
    ('small_function','不足以认定为根因'),
    ('missing_caller','没有可关联到D区间的caller证据'),
    ('missing_priority','未观察到可比较的并发 Running 线程'),
])
def test_unresolved_blocker_preserves_actual_branch_reason(kind,expected):
    blocker={'states_ns':{'running':10_000_000},'functions':[]}
    if kind=='missing_scheduler':blocker['states_ns']={'sleep':10_000_000}
    elif kind=='incomplete_functions':
        blocker['functions']=[dict(name='workerWork',start_ns=0,end_ns=10_000_000,
                                   states_ns={'running':10_000_000},complete=False)]
    elif kind=='small_function':
        blocker['functions']=[dict(name='tinyWork',start_ns=0,end_ns=500_000,
                                   states_ns={'running':500_000},complete=True)]
    elif kind=='missing_caller':blocker['states_ns']={'d':10_000_000}
    elif kind=='missing_priority':blocker['states_ns']={'runnable':10_000_000}
    facts={'states_ns':{'sleep':50_000_000},'sleep_investigation':{
        'top_blocker':dict(thread_id=20,thread_name='worker',contribution_ns=10_000_000,
                          intervals=[dict(start_ns=0,end_ns=10_000_000)],
                          representative_segment={'blocked_function':'waitForResult'},result=blocker)}}
    observation=dict(observation_id='frame-1',thread_id=10,start_ns=0,end_ns=50_000_000)
    hypotheses,_,_=analyze_observation(observation,facts)
    hypothesis=hypotheses[0]
    assert hypothesis['status']=='insufficient'
    assert expected in hypothesis['reason']
    sleep=hypothesis['sleep_detail']
    assert sleep['blocker_thread_id']==20 and sleep['blocker_thread_name']=='worker'
    assert sleep['root_cause']['status']!='supported'
    assert expected in sleep['analysis_diagnostic']['reason']
    assert sleep['analysis_diagnostic']['states_ns'].get('sleep')==0
    if kind=='incomplete_functions':
        assert sleep['analysis_diagnostic']['function_count']==1
        assert sleep['analysis_diagnostic']['complete_function_count']==0
    if kind=='missing_scheduler':assert sleep['analysis_diagnostic']['excluded_sleep_ns']==10_000_000

    frame=dict(thread_id=10,thread_name='app-main',name='Choreographer#doFrame 1',
               start_ns=0,end_ns=50_000_000,platform='android',do_frame_vsync_id=1)
    limitation=dict(thread_id=10,reason=hypothesis['reason'],sleep_detail=sleep)
    row=dict(window=dict(row=2,application_name='reader',start_ms=0,end_ms=50),status='analyzed',
             frame_decision=dict(kind='long_frame',basis='frame_duration',representative=frame),
             details=[dict(frame=frame,evidence_status='insufficient',hypothesis=hypothesis,result=facts)],
             frame_count=1,frame_ids=['1'],unresolved_diagnostics=[limitation])
    result=dict(kind='fence-gap',trace_count=1,windows=[row])
    target=build_fence_window_payload(result)['frame']['items'][0]['target']
    assert target['root_cause']=='长帧原因待确认'
    assert expected in target['analysis_limitations'][0]
    html=render_fence_window_report(result)
    assert json.dumps(expected)[1:-1] in html
    assert '未明确原因' in html


def test_runnable_blocker_with_scalar_priority_needs_no_same_cpu_competitor():
    semantics='linux_sched_lower_number_is_higher'
    blocker=dict(states_ns=dict(runnable=10_000_000),functions=[],resource_context=dict(
        priority_semantics=semantics,target_scheduler_priority=120,
        runnable_running_threads=[dict(thread_id=30,thread_name='other',running_ns=20_000_000)]))
    fact=dict(states_ns=dict(sleep=50_000_000),resource_context=dict(
        priority_semantics=semantics,target_scheduler_priority=110),sleep_investigation=dict(
        top_blocker=dict(thread_id=20,thread_name='worker',contribution_ns=10_000_000,
            representative_segment=dict(blocked_function='postAndWait'),result=blocker)))
    hypothesis=analyze_observation(dict(observation_id='f',thread_id=10),fact)[0][0]
    assert hypothesis['sleep_detail']['root_cause']['mechanism']=='priority_inversion'
    assert hypothesis['status']=='supported'


def test_supported_blocker_keeps_root_cause_and_has_no_unresolved_note():
    blocker={'states_ns':{'running':10_000_000},'functions':[
        dict(id=1,parent_id=None,name='workerWork',start_ns=0,end_ns=10_000_000,
             states_ns={'running':10_000_000},complete=True)]}
    fact={'states_ns':{'sleep':50_000_000},'sleep_investigation':{
        'top_blocker':dict(thread_id=20,thread_name='worker',contribution_ns=10_000_000,result=blocker)}}
    hypothesis=analyze_observation(dict(observation_id='frame',thread_id=10),fact)[0][0]
    assert hypothesis['status']=='supported' and hypothesis['mechanism']=='sleep_dependency'
    assert hypothesis['sleep_detail']['root_cause']['function']=='workerWork'
    assert hypothesis['sleep_detail']['analysis_diagnostic']['status']=='supported'


@pytest.mark.parametrize('main_priority,blocker_priority,semantics,running_ns,expected',[
    (110,120,'linux_sched_lower_number_is_higher',1_000_000,True),
    (20,10,'higher_number_is_higher',1_000_000,True),
    (120,120,'linux_sched_lower_number_is_higher',1_000_000,False),
    (120,110,'linux_sched_lower_number_is_higher',1_000_000,False),
    (None,120,'linux_sched_lower_number_is_higher',1_000_000,False),
    (110,120,'unknown',1_000_000,False),
    (110,120,'linux_sched_lower_number_is_higher',20_000_000,False),
])
def test_lower_priority_runnable_blocker_is_priority_inversion(
        main_priority,blocker_priority,semantics,running_ns,expected):
    blocker=dict(states_ns=dict(runnable=10_000_000,running=running_ns),functions=[],
        resource_context=dict(priority_semantics=semantics,
            target_runnable_priority_durations=[dict(
                scheduler_priority=blocker_priority,duration_ns=10_000_000)]))
    fact=dict(states_ns=dict(sleep=50_000_000),
        resource_context=dict(priority_semantics=semantics,target_scheduler_priority=main_priority),
        sleep_investigation=dict(top_blocker=dict(thread_id=20,thread_name='worker',
            contribution_ns=20_000_000,representative_segment=dict(blocked_function='waitForResult'),
            result=blocker)))
    hypothesis=analyze_observation(dict(observation_id='frame',thread_id=10),fact)[0][0]
    nested=hypothesis['sleep_detail']['root_cause']
    assert (nested['mechanism']=='priority_inversion') is expected
    if expected:
        assert hypothesis['status']=='supported'
        assert hypothesis['mechanism']=='sleep_dependency'
        assert nested['status']=='supported'
        from perfsage.vnext.legacy_report_adapter import _hypothesis_title, _hypothesis_detail
        assert _hypothesis_title(hypothesis)=='waitForResult被worker阻塞，优先级反转'
        assert 'Runnable 10.00 ms' in _hypothesis_detail(hypothesis)
        assert nested['priority_detail']['waiting_thread_priority']==main_priority
        assert nested['priority_detail']['blocker_thread_priority']==blocker_priority
