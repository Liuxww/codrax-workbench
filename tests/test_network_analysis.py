"""Public timing contracts and causal boundaries for shared network rules."""
from copy import deepcopy
import runpy
from pathlib import Path

import pytest

from perfsage.analysis.network import (request_phases, network_analysis,
    interval_network_hypotheses, add_network_tracks, network_function_kind)
from perfsage.analysis.pipeline import analyze_observation
from perfsage.analysis.results import _hypothesis_title, wait_evidence_text
from perfsage.trace_pipeline_vnext import query_snapshot
from perfsage.startup_wait_analysis import explain_startup_waits
from perfsage.vnext.legacy_report_adapter import adapt, _hypothesis_detail

MS=1_000_000


def request():
    return dict(request_id='r1',thread_id=10,start_ns=0,end_ns=100*MS,
        timing_kind='harmony_cumulative_ms',timings=dict(dnsTiming=5,tcpTiming=15,
            tlsTiming=25,firstSendTiming=30,firstReceiveTiming=80,totalFinishTiming=100),
        relationship=dict(kind='synchronous_call',waiting_thread_id=10,
            intervals=[dict(start_ns=0,end_ns=100*MS)]))


def observation(start=0,end=100*MS):
    return dict(observation_id='network',thread_id=10,start_ns=start,end_ns=end)


def test_harmony_timings_are_cumulative_and_tcp_excludes_tls():
    phases=request_phases(request())
    assert [(p['mechanism'],(p['end_ns']-p['start_ns'])//MS) for p in phases]==[
        ('network_dns',5),('network_connect',10),('network_tls',10),
        ('network_response_wait',50),('network_transfer',20)]


def test_cronet_nullable_timestamps_and_connection_reuse():
    r=dict(request(),timing_kind='cronet_timestamps_ns',timings=dict(
        dns_start_ns=0,dns_end_ns=5*MS,connect_start_ns=5*MS,connect_end_ns=25*MS,
        ssl_start_ns=15*MS,ssl_end_ns=25*MS,sending_end_ns=30*MS,
        response_start_ns=80*MS,request_end_ns=100*MS))
    assert request_phases(r)==request_phases(request())
    r['socket_reused']=True
    assert [p['mechanism'] for p in request_phases(r)]==['network_response_wait','network_transfer']
    r['timings']['sending_end_ns']=None
    assert [p['mechanism'] for p in request_phases(r)]==['network_transfer']


@pytest.mark.parametrize('kind',['harmony_cumulative_ms','cronet_timestamps_ns'])
def test_redirects_need_attempt_timings(kind):
    assert request_phases(dict(request(),timing_kind=kind,redirect_count=1))==[]


def test_harmony_redirect_timing_alone_requires_attempt_breakdown():
    r=request();r['timings']['redirectTiming']=10
    assert request_phases(r)==[]


def test_malformed_request_keeps_auditable_rejection():
    causes,diagnostics=network_analysis(observation(),dict(network_requests=['invalid',dict(request(),relationship=[])]))
    assert not causes
    assert diagnostics[0]['reason']=='network_timing_invalid'


def test_unlinked_async_request_is_not_a_root_cause():
    r=request();r.pop('relationship')
    causes,diagnostics=network_analysis(observation(),dict(network_requests=[r]))
    assert causes==[]
    assert diagnostics[0]['reason']=='network_critical_path_link_missing'


def test_phase_impact_is_clipped_to_dependency_and_analysis_window():
    r=request();r['relationship']['intervals']=[dict(start_ns=60*MS,end_ns=90*MS)]
    causes,_=network_analysis(observation(70*MS,85*MS),dict(network_requests=[r]))
    assert causes[0]['mechanism']=='network_response_wait'
    assert causes[0]['candidate_impact_ns']==10*MS
    assert causes[0]['network_detail']['intervals']==[dict(start_ns=70*MS,end_ns=80*MS)]
    assert _hypothesis_title(causes[0])=='网络响应等待'
    assert '10.00 ms' in _hypothesis_detail(causes[0])


@pytest.mark.parametrize('timings',[
    dict(dnsTiming=20,tcpTiming=10),dict(dnsTiming=float('nan')),dict(dnsTiming=-1),
    dict(dnsTiming=True),dict(dnsTiming=101)])
def test_bad_timing_does_not_create_a_cause(timings):
    causes,diagnostics=network_analysis(observation(),dict(network_requests=[dict(request(),timings=timings)]))
    assert not causes
    assert diagnostics[0]['reason']=='network_timing_invalid'


def fixture():
    build=runpy.run_path(str(Path(__file__).with_name('test_startup_wait_analysis.py')))['fixture']
    row,facts=build()
    raw=facts['_trace_snapshot']
    raw['functions']['10'][0]['name']='getaddrinfo'
    raw['states']['10']=[[0,2*MS,'running',1,2,0],[2*MS,20*MS,'sleep',2,3,0]]
    raw['wakes']={}
    return row,facts,raw


def test_trace_function_wait_uses_actual_scheduler_intervals_in_all_paths():
    row,facts,raw=fixture()
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=20_000)],'python')[0]
    before=deepcopy(result)
    h,_,_=analyze_observation(observation(0,20*MS),result)
    assert h[0]['mechanism']=='synchronous_wait'  # original statistical cause stays first
    network=next(item for item in h if item.get('supplementary'))
    assert network['mechanism']=='network_dns'
    assert network['candidate_impact_ns']==18*MS
    assert network['network_detail']['intervals']==[dict(start_ns=2*MS,end_ns=20*MS)]
    assert result==before
    roots=interval_network_hypotheses(dict(observation(0,20*MS),result=result))
    assert roots[0]['root_cause']=='DNS解析耗时'
    cost=row['flow_analysis']['stages'][0]['causes'][0]
    cost.update(function_name='getaddrinfo',path=['getaddrinfo'])
    row['time_budget'][0].update(function_name='getaddrinfo',path=['getaddrinfo'])
    explain_startup_waits(row,facts)
    from perfsage.analysis.startup_explanations import explain_startup
    before=deepcopy(row['flow_analysis'])
    explain_startup(row,facts)
    assert row['flow_analysis']==before
    cause=row['supplementary_explanations'][0]
    assert cause['root_cause']=='DNS解析耗时'
    assert cause['impact_duration_ms']==18


def test_processing_counts_nested_running_intervals_only_once():
    functions=[dict(id=i,name='HttpExec::'+name,start_ns=0,end_ns=20*MS,
        states_ns={'running':20*MS},complete=True,
        network_state_intervals=[dict(start_ns=0,end_ns=20*MS)])
        for i,name in enumerate(['RequestCallback','BuildRequestCallback'])]
    causes,_=network_analysis(observation(0,20*MS),dict(functions=functions))
    assert len(causes)==1
    assert causes[0]['candidate_impact_ns']==20*MS
    assert len(causes[0]['network_detail']['trace_markers'])==2


@pytest.mark.parametrize('name',['read','recv','poll','connect','binder transaction','decodeImage'])
def test_generic_io_or_cpu_name_is_not_network_evidence(name):
    assert network_function_kind(name) is None


def test_async_or_incomplete_function_does_not_imply_wait():
    f=dict(id=1,name='getaddrinfo',start_ns=0,end_ns=20*MS,
        states_ns={'sleep':20*MS},complete=True)
    for key in ('async_marker','marker_complete','scheduler_coverage_complete'):
        candidate=dict(f,**{key:key=='async_marker'})
        assert not network_analysis(observation(0,20*MS),dict(functions=[candidate]))[0]


def test_constraints_and_no_positive_comparison_are_respected():
    result=dict(states_ns={'sleep':100*MS},network_requests=[request()])
    for constraint in (dict(allowed_thread_ids=[20]),dict(exclude_mechanisms=['network_response_wait'])):
        h,_,_=analyze_observation(observation(),result,constraint)
        assert h[0]['mechanism']!='network_response_wait'
    obs=dict(observation(),comparison=dict(status='paired',state_delta_ns={}))
    assert analyze_observation(obs,result)[0][0]['mechanism']=='unknown'


def test_request_phases_have_independent_chart_track_and_only_overlap_is_marked():
    causes,_=network_analysis(observation(70*MS,85*MS),dict(network_requests=[request()]))
    original=dict(tracks=[dict(thread_key='10',kind='slice',events=[])],evidence_events=[])
    chart=add_network_tracks(original,0,100*MS,causes)
    assert original['tracks'][0]['events']==[] and len(original['tracks'])==1
    assert chart['tracks'][1]['thread_key']=='network:r1'
    assert [e['label'] for e in chart['evidence_events']]==['网络响应等待']
    assert len(add_network_tracks(chart,0,100*MS,causes)['tracks'])==2


def test_unknown_budget_has_no_invented_wait_location():
    f=dict(id=1,name='getaddrinfo',start_ns=0,end_ns=20*MS,
        states_ns={'sleep':10*MS},complete=True)
    causes,_=network_analysis(observation(0,20*MS),dict(functions=[f]))
    assert causes[0]['candidate_impact_ns']==10*MS
    assert causes[0]['network_detail']['intervals']==[]


def test_explicit_repeated_attempt_stages_use_union_not_largest_marker():
    r=dict(request(),timing_kind='phase_intervals_ns',phases=[
        dict(mechanism='network_dns',start_ns=0,end_ns=20*MS),
        dict(mechanism='network_dns',start_ns=10*MS,end_ns=30*MS),
        dict(mechanism='network_dns',start_ns=40*MS,end_ns=60*MS)])
    causes,_=network_analysis(observation(),dict(network_requests=[r]))
    assert causes[0]['candidate_impact_ns']==50*MS


def test_query_projects_only_requests_for_selected_thread_and_window():
    _,_,raw=fixture();raw['network_requests']=[request(),dict(request(),thread_id=20,
        relationship=dict(kind='await_result',waiting_thread_id=20,intervals=[]))]
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=20_000)],'python')[0]
    assert len(result['network_requests'])==1
    assert result['network_requests'][0]['relationship']['intervals']==[dict(start_ns=0,end_ns=20*MS)]
    assert raw['network_requests'][0]==request()


def test_network_function_marks_frame_report_without_an_async_stack():
    helper=runpy.run_path(str(Path(__file__).with_name('test_vnext_frame_mechanisms.py')))
    finding=helper['_finding']('openharmony',[])
    finding.update(thread_id=10,start_ns=0,end_ns=20*MS)
    row,facts,raw=fixture()
    finding['result']=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=20_000,
        include_frame_trace=True)],'python')[0]
    finding['hypotheses']=analyze_observation(finding,finding['result'])[0]
    frame=adapt(helper['_result'](finding))['frame']['items'][0]
    # Concrete supported evidence replaces the unknown placeholder; it must
    # not appear as both an unknown primary and a known supplementary cause.
    assert frame['target']['root_cause']=='DNS解析耗时'
    assert all(item['root_cause']!='原因待确认' for item in frame['target']['analysis_results'])
    dns=next(item for item in frame['target']['analysis_results'] if item['root_cause']=='DNS解析耗时')
    assert '18.00 ms' in dns['evidence']
    chart=frame['trace_evidence']['target']
    ids={event['id'] for track in chart['tracks'] for event in track['events'] if event['name']=='getaddrinfo'}
    assert ids and any(mark['id'] in ids for mark in chart['evidence_events'])


def test_missing_composition_cannot_infer_window_frames_from_nearby_network_work(tmp_path,monkeypatch):
    from perfsage.vnext import window_analysis
    from perfsage.vnext.engine import _configuration
    from test_vnext_window_analysis import _row
    events=[(123,'app-main',100.030,'getaddrinfo',.009),
        (555,'surfaceflinger',100.065,'Waiting for PresentFence',.070)]
    for identity,stamp in [(1,100.020),(2,100.040),(3,100.060)]:
        events.append((123,'app-main',stamp,'Choreographer#doFrame %d'%identity,.004))
    lines=[]
    for tid,name,stamp,marker,duration in events:
        lines.extend([(stamp,'%s-%d ( %d) [000] .... %.6f: print: B|%d|%s'%(name,tid,tid,stamp,tid,marker)),
            (stamp+duration,'%s-%d ( %d) [000] .... %.6f: print: E|%d'%(name,tid,tid,stamp+duration,tid))])
    for stamp,prev,next_tid,state in [(100.020,0,123,'R'),(100.030,123,0,'S'),
        (100.039,0,123,'R'),(100.150,123,0,'S')]:
        lines.append((stamp,'app-main-123 ( 123) [000] .... %.6f: sched_switch: prev_comm=app-main prev_pid=%d prev_prio=120 prev_state=%s ==> next_comm=app-main next_pid=%d next_prio=120'%(stamp,prev,state,next_tid)))
    path=tmp_path/'interframe-network.trace'
    lines.append((100.039,'worker-456 ( 456) [000] .... 100.039000: sched_wakeup: comm=app-main pid=123 prio=120 target_cpu=000'))
    lines.sort(key=lambda row:(row[0],0 if 'sched_wakeup:' in row[1] else 1))
    path.write_text('\n'.join(line for _,line in lines)+'\n',encoding='utf-8')
    def forbidden(*args,**kwargs):raise AssertionError('short frames must not use single-frame inference')
    monkeypatch.setattr(window_analysis,'analyze_observation',forbidden)
    config=_configuration(None);config['_workspace']=str(tmp_path)
    row,=window_analysis._analyze_one_trace(path,[_row(path,100075,100120)],'fence-gap',config,'python')
    assert row['details']==[]
    assert row['conclusion']=='未找到可关联的合成帧'
    assert row['frame_ids']==[] and row['frame_decision']['composition_inventory']==[]
    assert row['explanations']==[]


def test_network_impact_ratio_filters_measured_work_without_manufacturing_fence_coverage():
    from perfsage.analysis.explanations import investigate
    _,_,raw=fixture()
    facts=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=20_000)],'python')[0]
    finding=dict(thread_id=10,start_ns=0,end_ns=200*MS,result=facts)
    filtered=investigate(finding,{'mechanism_min_impact_ratio':.1},include_existing=False)
    assert not any(cause.get('root_cause_id')=='network_dns' for cause in filtered['causes'])
    assert any(item['reason']=='mechanism_impact_below_threshold' for item in filtered['diagnostics'])
    admitted=investigate(finding,{'mechanism_min_impact_ratio':.05},include_existing=False)
    assert any(cause.get('root_cause_id')=='network_dns' and cause['impact_duration_ms']==18 for cause in admitted['causes'])


def test_harmony_callback_processing_phase_and_startup_share_the_rule():
    r=request();r['end_ns']=110*MS;r['timings']['totalTiming']=110
    assert request_phases(r)[-1]==dict(mechanism='network_processing',start_ns=100*MS,end_ns=110*MS)
    row,facts,raw=fixture()
    raw['states']['10']=[[0,20*MS,'running',1,2,0]]
    raw['functions']['10'][0]['name']='HttpExec::BuildRequestCallback'
    cost=row['flow_analysis']['stages'][0]['causes'][0]
    cost.update(state='Running',function_name='HttpExec::BuildRequestCallback',path=['HttpExec::BuildRequestCallback'])
    row['time_budget'][0].update(state='Running',function_name=cost['function_name'],path=cost['path'])
    explain_startup_waits(row,facts)
    from perfsage.analysis.startup_explanations import explain_startup
    before=deepcopy(row['flow_analysis'])
    explain_startup(row,facts)
    assert row['flow_analysis']==before
    assert row['supplementary_explanations'][0]['root_cause']=='网络响应处理耗时'
