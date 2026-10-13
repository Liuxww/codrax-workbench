from copy import deepcopy

import pytest

from perfsage.trace_pipeline_vnext import query_snapshot
from perfsage.analysis.rules import analyze_observation, exclusive_function_load
from perfsage.analysis.frame_scope import blocked_call

MS = 1_000_000


def function(identity, name, start, end, parent=None):
    return dict(id=identity, name=name, parent_id=parent, start_ns=start*MS, end_ns=end*MS)


def raw_fixture():
    return dict(states={'10':[[0,20*MS,'sleep',1,2,0],[20*MS,80*MS,'running',2,3,0]],
                        '20':[[0,50*MS,'sleep',4,5,1],[50*MS,80*MS,'running',5,6,1]],
                        '30':[[0,80*MS,'running',7,8,2]],
                        '40':[[0,80*MS,'running',9,10,3]]},
        functions={'10':[function(1,'a',0,20),function(2,'doFrame 7',20,80),
                         function(3,'mainWork',20,80,2)],
                   '20':[function(1,'DrawFrames 7',0,80),function(2,'b',0,50,1),
                         function(3,'renderWork',50,80,1)],
                   '30':[function(1,'upstreamWork',0,80)],
                   '40':[function(1,'otherWork',0,80)]},
        thread_names={'10':'example.app','20':'RenderThread','30':'worker','40':'other'},
        thread_process_ids={'10':10,'20':10,'30':30,'40':40},
        wakes={'10':[dict(wait_start_ns=0,timestamp_ns=20*MS,waker_tid=40,exited_state='sleep')],
               '20':[dict(wait_start_ns=0,timestamp_ns=50*MS,waker_tid=30,exited_state='sleep')]},
        priorities={},cpu_frequencies={},cpu_frequency_limits={},cpu_idle_intervals=[],
        blocked_reasons={},binder_events=[],binder_pairs={'pairs':[],'ambiguous':[]},
        io_intervals=[],filemap_events=[],interrupt_intervals=[],thread_lifecycles={},quality=[],last_ns=80*MS)


def query(raw, backend='python', **extra):
    return query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=80_000,
        analysis_depth='deep',include_frame_trace=True,frame_vsync_id=7,
        include_trace_window=False,**extra)],backend)[0]


@pytest.mark.parametrize('backend',['python','numpy'])
def test_joint_scheduler_includes_pre_frame_and_largest_render_wait(backend):
    raw=raw_fixture(); original=deepcopy(raw)
    result=query(raw,backend)
    assert result['states_ns']['sleep']==70*MS
    assert result['states_ns']['running']==90*MS
    assert result['android_frame_scope']['excluded_main_render_wait_ns']==0
    assert {row['thread_id'] for row in result['functions']}=={10,20}
    observation=dict(observation_id='frame',thread_id=10,start_ns=0,end_ns=80*MS,
                     result=result,comparison={})
    hypothesis=analyze_observation(observation,observation,selected_state='sleep')[0][0]
    assert hypothesis['sleep_detail']['blocked_function']=='b'
    assert hypothesis['sleep_detail']['blocker_thread_id']==30
    assert 'upstreamWork' in hypothesis['sleep_detail']['cause']
    assert raw==original


def test_internal_wait_removed_only_from_main_scope():
    raw=raw_fixture();raw['wakes']['10'][0]['waker_tid']=20
    result=query(raw)
    assert result['android_frame_scope']['excluded_main_render_wait_ns']==20*MS
    assert result['states_ns']['sleep']==50*MS
    assert result['states_ns']['running']==90*MS
    assert not any(row.get('name')=='a' for row in result['functions'])
    assert result['sleep_investigation']['top_blocker']['thread_id']==30


@pytest.mark.parametrize('change',['wrong_id','wrong_process','ambiguous','harmony'])
def test_no_heuristic_render_association(change):
    raw=raw_fixture()
    if change=='wrong_id':raw['functions']['20'][0]['name']='DrawFrames 8'
    elif change=='wrong_process':raw['thread_process_ids']['20']=20
    elif change=='ambiguous':raw['functions']['20'].append(function(9,'DrawFrames 7',10,30))
    else:raw['_analysis_platform']='openharmony'
    result=query(raw)
    assert 'android_frame_scope' not in result
    assert result['states_ns']['sleep']==20*MS


def test_binder_parent_keeps_transaction_evidence():
    parent=function(1,'draw',0,50)
    transaction=function(2,'binder transaction',10,40,1)
    assert blocked_call([parent,transaction],transaction)==parent
    assert blocked_call([transaction],transaction)==transaction
    # Cached array IDs obey the same identity contract.
    parent['id']=[1,2];transaction['parent_id']=[1,2]
    assert blocked_call([parent,transaction],transaction)==parent


def test_call_trees_and_running_coverage_are_thread_local():
    functions=[dict(function(1,'parent',0,50),thread_id=10,complete=True,states_ns={'running':50*MS}),
        dict(function(2,'child',0,20,1),thread_id=10,complete=True,states_ns={'running':20*MS}),
        dict(function(3,'render',0,50),thread_id=20,complete=True,states_ns={'running':10*MS}),
        dict(function(4,'child',0,20,3),thread_id=20,complete=True,states_ns={'running':0})]
    running=[dict(start_ns=0,end_ns=50*MS,thread_id=10),
             dict(start_ns=40*MS,end_ns=50*MS,thread_id=20)]
    loads={row['name']:row for row in exclusive_function_load(functions,running)}
    assert loads['parent']['running_ns']==30*MS
    assert loads['render']['running_ns']==10*MS  # main's Running must not subtract 20ms
    assert loads['child']['running_ns']==20*MS
    assert loads['child']['calls']==2


def test_all_five_states_and_chart_budget_independent_scope():
    raw=raw_fixture()
    raw['states']['20']=[[0,30*MS,'sleep',1,2,1],[30*MS,40*MS,'runnable',2,3,1],
        [40*MS,45*MS,'d',3,4,1],[45*MS,50*MS,'io',4,5,1],[50*MS,80*MS,'running',5,6,1]]
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=80_000,
        analysis_depth='deep',investigation_profile='running',include_frame_trace=False,
        frame_vsync_id=7)],'python')[0]
    assert result['states_ns']==dict(running=90*MS,runnable=10*MS,sleep=50*MS,d=5*MS,io=5*MS)
    assert result['android_frame_scope']['total_thread_duration_ns']==160*MS
    assert 'frame_trace_window' not in result


def test_joint_ids_survive_json_cache_and_preserve_exclusive_accounting():
    import json
    result=json.loads(json.dumps(query(raw_fixture())))
    assert all(isinstance(row['id'],str) for row in result['functions'])
    loads=exclusive_function_load(result['functions'],result['resource_context']['target_running_intervals'])
    assert sum(row['running_ns'] for row in loads)==90*MS
    assert result['sleep_investigation']['top_blocker']['representative_segment']['blocked_function_id'] in {
        row['id'] for row in result['functions']}


def test_renderer_markers_retain_actual_thread_in_pair_and_primary_evidence():
    from perfsage.analysis.paired import _markers
    from perfsage.analysis.evidence_dedup import primary_function_evidence
    result=query(raw_fixture())
    finding=dict(thread_id=10,start_ns=0,end_ns=80*MS,result=result)
    h=dict(mechanism='function_load',function='renderWork')
    assert {row['thread_id'] for row in _markers(finding,h)}=={20}
    assert {row['thread_id'] for row in primary_function_evidence(finding,h)['primary_function_markers']}=={20}


def test_package_suffix_cut_at_dot_is_an_application_not_worker():
    from perfsage.aosp_frame_identity import application_frame_thread_name
    assert application_frame_thread_name('.ugc.aweme.lite')
    assert not application_frame_thread_name('..ugc.aweme.lite')
    assert not application_frame_thread_name('Lynx_TASM')
    assert not application_frame_thread_name('Animator-Render')
    assert not application_frame_thread_name('android.anim')


def test_renderer_waiting_for_main_is_not_a_false_main_thread_cycle():
    raw=raw_fixture();raw['wakes']['20'][0]['waker_tid']=10
    result=query(raw)
    observation=dict(observation_id='frame',thread_id=10,start_ns=0,end_ns=80*MS,result=result)
    h=analyze_observation(observation,observation,selected_state='sleep')[0][0]
    assert h['status']=='supported'
    assert h['sleep_detail']['blocked_function']=='b'
    assert h['sleep_detail']['waiting_thread_id']==20
    assert h['sleep_detail']['blocker_thread_id']==10
