"""A frame follows the responsible worker, keeping its original display facts."""
from copy import deepcopy
import json

import pytest

from test_android_joint_frame import MS, function, query, raw_fixture
from perfsage.analysis.frame_handoff_kernel import handoff_plan
from perfsage.analysis.paired_kernel import plan_many
from perfsage.analysis.rules import analyze_observation, exclusive_function_load


def handoff_fixture():
    raw = raw_fixture()
    raw['functions']['10'] = [function(1,'doFrame 7',0,80),
        function(2,'mainWork',0,20,1),function(3,'postAndWait',20,60,1),
        function(4,'finishWork',60,80,1)]
    raw['states']['10'] = [[0,20*MS,'running',1,2,0],
        [20*MS,60*MS,'sleep',2,3,0],[60*MS,80*MS,'running',3,4,0]]
    raw['functions']['20'] = [function(1,'DrawFrames 7',0,80),
        function(2,'renderWork',20,60,1),function(3,'unrelatedRenderWork',60,80)]
    raw['states']['20'] = [[0,20*MS,'sleep',1,2,1],
        [20*MS,80*MS,'running',2,3,1]]
    raw['wakes']['10'] = [dict(wait_start_ns=20*MS,timestamp_ns=60*MS,waker_tid=20,exited_state='sleep')]
    raw['wakes']['20'] = [dict(wait_start_ns=0,timestamp_ns=20*MS,waker_tid=10,exited_state='sleep')]
    return raw


@pytest.mark.parametrize('backend',['python','numpy','cpp'])
def test_renderer_replaces_main_wait_without_extra_thread_time(backend):
    raw = handoff_fixture(); original = deepcopy(raw)
    result = query(raw,backend)
    assert result['states_ns']['running']==80*MS
    assert result['states_ns']['sleep']==0
    assert result['unknown_ns']==0
    assert result['frame_display_states_ns']['sleep']==40*MS
    assert result['frame_display_states_ns']['running']==40*MS
    scope = result['android_frame_scope']
    assert scope['accounting']=='responsibility_path'
    assert scope['total_thread_duration_ns']==80*MS
    assert scope['excluded_main_render_wait_ns']==40*MS
    assert scope['ownership_intervals']==[
        dict(thread_id=10,start_ns=0,end_ns=20*MS),
        dict(thread_id=20,start_ns=20*MS,end_ns=60*MS),
        dict(thread_id=10,start_ns=60*MS,end_ns=80*MS)]
    assert not any(row['name']=='unrelatedRenderWork' for row in result['functions'])
    observation=dict(observation_id='frame',thread_id=10,start_ns=0,end_ns=80*MS,result=result)
    hypotheses = analyze_observation(observation,observation)[0]
    assert hypotheses[0]['status']=='supported'
    assert hypotheses[0]['mechanism']=='function_load'
    loads=exclusive_function_load(result['functions'],result['resource_context']['target_running_intervals'])
    assert sum(row['running_ns'] for row in loads)==80*MS
    assert raw==original


@pytest.mark.parametrize('state',['running','runnable','sleep','d','io'])
def test_every_render_state_is_measured_only_in_handoff(state):
    raw=handoff_fixture()
    raw['states']['20']=[[0,80*MS,state,1,2,1]]
    result=query(raw)
    assert result['states_ns'][state]==(80 if state=='running' else 40)*MS
    assert sum(result['states_ns'].values())==80*MS
    assert result['frame_display_states_ns']['sleep']==40*MS
    assert result['android_frame_scope']['total_thread_duration_ns']==80*MS


def test_missing_render_scheduler_remains_unknown_not_main_sleep_or_normal():
    raw=handoff_fixture()
    raw['states']['20']=[[20*MS,30*MS,'running',1,2,1]]
    result=query(raw)
    assert result['states_ns']['running']==50*MS
    assert result['states_ns']['sleep']==0
    assert result['unknown_ns']==30*MS
    assert result['frame_display_unknown_ns']==0
    baseline=dict(thread_id=10,start_ns=0,end_ns=MS,result=dict(states_ns={'running':MS},unknown_ns=0))
    admission=plan_many([(dict(thread_id=10,start_ns=0,end_ns=80*MS,result=result),baseline)])[0]
    assert admission is not None and admission[0]==5  # incomplete_scheduler_coverage


def test_marker_handoff_does_not_require_complete_wakeup_records():
    raw=handoff_fixture();raw['wakes']={}
    result=query(raw)
    assert result['android_frame_scope']['accounting']=='responsibility_path'
    assert result['states_ns']['running']==80*MS


def test_main_sleep_outside_handoff_retains_its_own_blocker():
    raw=handoff_fixture()
    raw['states']['10'][0][2]='sleep'
    raw['wakes']['10'].insert(0,dict(wait_start_ns=0,timestamp_ns=20*MS,waker_tid=40,exited_state='sleep'))
    result=query(raw)
    assert result['states_ns']['sleep']==20*MS
    assert result['states_ns']['running']==60*MS
    assert result['sleep_investigation']['top_blocker']['thread_id']==40


@pytest.mark.parametrize('change',['wrong_id','wrong_process','ambiguous','incomplete'])
def test_unproven_renderer_never_replaces_main_facts(change):
    raw=handoff_fixture()
    if change=='wrong_id':raw['functions']['20'][0]['name']='DrawFrames 8'
    elif change=='wrong_process':raw['thread_process_ids']['20']=99
    elif change=='ambiguous':raw['functions']['20'].append(function(5,'DrawFrames 7',20,60))
    else:raw['functions']['10'][2]['marker_complete']=False
    result=query(raw)
    assert (result.get('android_frame_scope') or {}).get('accounting')!='responsibility_path'
    assert 'frame_display_states_ns' not in result


def test_native_partition_unions_clips_and_rejects_unrelated_markers():
    rows=[function(1,'doFrame 7',10,90),function(2,'postAndWait',20,40),
          function(3,'RenderProxy::postAndWait()',30,60),
          function(4,'postAndWait',70,80),function(5,'postAndWait',0,5),
          function(6,'notpostAndWait',80,90)]
    assert handoff_plan(rows,25*MS,75*MS,7)==[(1,25*MS,60*MS),(0,60*MS,70*MS),(1,70*MS,75*MS)]


def test_real_query_clips_responsibility_without_changing_frame_bounds():
    from perfsage.trace_pipeline_vnext import query_snapshot
    result=query_snapshot(handoff_fixture(),[dict(thread_id=10,start_time_us=30_000,end_time_us=70_000,
        analysis_depth='deep',frame_vsync_id=7,include_frame_trace=False)],'cpp')[0]
    assert result['start_time_us']==30_000 and result['end_time_us']==70_000
    assert result['states_ns']['running']==40*MS
    assert result['states_ns']['sleep']==0
    assert result['frame_display_states_ns']['sleep']==30*MS
    assert result['android_frame_scope']['total_thread_duration_ns']==40*MS


def test_multiple_handoffs_and_json_preserve_exclusive_work():
    raw=handoff_fixture()
    raw['functions']['10'][2]['end_ns']=40*MS
    raw['functions']['10'].append(function(5,'postAndWait',50,60,1))
    result=json.loads(json.dumps(query(raw)))
    scope=result['android_frame_scope']
    assert scope['excluded_intervals_ns']==[[20*MS,40*MS],[50*MS,60*MS]]
    assert scope['total_thread_duration_ns']==80*MS
    assert result['states_ns']['sleep']==10*MS
    loads=exclusive_function_load(result['functions'],result['resource_context']['target_running_intervals'])
    assert sum(row['running_ns'] for row in loads)==70*MS


def test_frame_report_preserves_original_main_states_on_both_sides():
    from test_report_adapter_contracts import input_cases
    from perfsage.vnext.legacy_report_adapter import adapt
    source=input_cases()['comparison']
    result=query(handoff_fixture())
    for finding in source['findings']:
        finding['result']=result
    report=adapt(source)
    frame=report['frame']['items'][0]
    for side in ('target','baseline'):
        assert frame[side]['scheduler_accounting']=='main_thread_time'
        states={row['name']:row['duration_ms'] for row in frame[side]['scheduler_states']}
        assert states['sleep']==40
        assert states['running']==40


def test_entire_window_can_belong_to_renderer():
    raw=handoff_fixture()
    raw['functions']['10'][2].update(start_ns=0,end_ns=80*MS)
    result=query(raw)
    assert result['states_ns']['running']==60*MS
    assert result['states_ns']['sleep']==20*MS
    assert result['android_frame_scope']['total_thread_duration_ns']==80*MS
    assert {row['thread_id'] for row in result['frame_thread_facts']}=={20}


def test_native_rejects_invalid_completeness_flag():
    row=dict(function(1,'doFrame 7',0,80),marker_complete=-1)
    with pytest.raises(ValueError,match='partition failed: 2'):
        handoff_plan([row],0,80*MS,7)
