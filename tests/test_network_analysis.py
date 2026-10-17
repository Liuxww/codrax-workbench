"""Public timing contracts and causal boundaries for shared network rules."""
from copy import deepcopy
import runpy
from pathlib import Path

import pytest

from perfsage.analysis.network import (request_phases, network_analysis,
    interval_network_hypotheses, add_network_tracks, network_function_kind)
from perfsage.analysis.results import _hypothesis_title, wait_evidence_text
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










