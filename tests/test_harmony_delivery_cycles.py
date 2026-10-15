"""Observed Harmony VSync opportunities govern guest delivery, not app duration."""
from copy import deepcopy
from pathlib import Path

import pytest
from perfsage.analysis.fence_chain import delivery_cycles,composition_scopes

M=1_000_000


def sample(ticks=(10,20,30),ready=26):
    frame=dict(thread_id=10,start_ns=M,end_ns=4*M)
    comp=dict(thread_id=32,process_id=30,start_ns=6*M,end_ns=ready*M,name='H:commitlayers rate:100,vsyncId:%d'%len(ticks))
    raw=dict(thread_names={'30':'render_service'},thread_process_ids={'30':30},functions={'30':[
        dict(id=i,parent_id=None,name='H:ReceiveVsync name:rs now:%d vsyncId:%d'%(stamp*M,i+1),
             start_ns=stamp*M,end_ns=stamp*M+1) for i,stamp in enumerate(ticks)]})
    scope=dict(status=0,frame_b=frame,composition_b=comp,gap_start_ns=0,gap_end_ns=40*M)
    return raw,frame,comp,scope


def decide(values,period=16_666_667):
    raw,frame,comp,scope=values
    return delivery_cycles(raw,[frame],[[comp]],scope,{},period)


def test_comp_shorter_than_two_fixed_frames_can_miss_two_harmony_vsyncs():
    values=sample();before=deepcopy(values);result=decide(values)
    assert result['selected_frame']==0 and result['basis']=='harmony_observed_vsync'
    row=result['frames'][0]
    assert row['missed_cycles']==2 and row['stage_mask']&4
    assert row['clock_source']=='rs_signal_timestamp'
    assert values[0]['functions']==before[0]['functions'] and values[1:]==before[1:]


def test_no_synthetic_ticks_from_refresh_rate_or_android_timing():
    values=sample((10,30));assert decide(values)['selected_frame']==-1
    assert decide(values,1_000_000)['frames'][0]['missed_cycles']==1
    raw,_,_,_=sample()
    raw['functions']['30'].clear()
    values=sample();values[0]['functions']['30'].clear()
    result=decide(values)
    assert result['selected_frame']==-1 and not result['frames'][0]['usable']


def test_actual_irregular_vsync_times_and_ready_at_signal_boundary():
    assert decide(sample((10,19,30),ready=19))['frames'][0]['missed_cycles']==1
    assert decide(sample((10,19,30),ready=20))['frames'][0]['missed_cycles']==2
    assert decide(sample((10,27,30),ready=26))['selected_frame']==-1


def test_delayed_callback_uses_recorded_signal_time():
    values=sample()
    for row in values[0]['functions']['30']:row['start_ns']+=5*M;row['end_ns']+=5*M
    result=decide(values)
    assert result['frames'][0]['expected_present_ns']==10*M
    assert result['frames'][0]['missed_cycles']==2


def test_ambiguous_stream_and_wrong_process_cannot_supply_deadlines():
    values=sample();raw=values[0]
    raw['functions']['31']=deepcopy(raw['functions']['30']);raw['thread_names']['31']='rsOther'
    raw['thread_process_ids']['31']=30
    assert not decide(values)['frames'][0]['usable']
    values=sample();values[2]['process_id']=999
    assert not decide(values)['frames'][0]['usable']


def test_duplicate_vsync_id_prefers_signal_timestamp_and_never_adds_an_opportunity():
    values=sample((10,30));values[0]['functions']['30'].append(dict(id=99,parent_id=None,
        name='H:ReceiveVsync name:rs vsyncId:1',start_ns=20*M,end_ns=20*M+1))
    result=decide(values)
    assert result['selected_frame']==-1 and result['frames'][0]['missed_cycles']==1
    assert result['frames'][0]['clock_source']=='rs_signal_timestamp'


def test_conflicting_signal_timestamps_for_one_identity_are_not_merged():
    values=sample();values[0]['functions']['30'].append(dict(id=99,parent_id=None,
        name='H:ReceiveVsync name:rs now:12000000 vsyncId:1',start_ns=12*M,end_ns=12*M+1))
    assert not decide(values)['frames'][0]['usable']


def test_only_commitlayers_rate_is_a_composition_frame():
    from test_application_fence_enrichment import trace_raw
    raw=trace_raw();app=dict(thread_id=10,start_ns=10*M,end_ns=80*M)
    raw['functions']['32'][0]['name']='H:commitlayers rate:60,vsyncId:99,size:1'
    assert composition_scopes(raw,[app],'guest')[0][0]['thread_id']==32
    raw=trace_raw();raw['functions']['32'][0]['name']='H:CommitLayers bookkeeping vsyncId:99'
    assert composition_scopes(raw,[app],'guest')==[[]]


def full_trace():
    from test_application_fence_enrichment import trace_raw
    from test_android_joint_frame import raw_fixture
    raw=raw_fixture();raw.update(trace_raw())
    # Two successive guest buffers and a real previous present anchor.
    prior=next(r for r in raw['functions']['32'] if r['name']=='H:CommitLayers vsyncId:98')
    prior.update(name='H:commitlayers rate:60,vsyncId:98',start_ns=100*M,end_ns=101*M)
    for row in raw['functions']['32']:
        if row['name']=='H:PresentFence_0 49':row.update(start_ns=100*M,end_ns=101*M)
    for row in raw['functions']['33']:
        if row['name']=='H:Waiting for PresentFence_0 49':row.update(start_ns=101*M,end_ns=105*M)
    def add(tid,name,a,b,parent=None):
        row=dict(id=1000+sum(map(len,raw['functions'].values())),parent_id=parent,name=name,start_ns=a*M,end_ns=b*M)
        raw['functions'].setdefault(str(tid),[]).append(row);return row['id']
    add(10,'Choreographer#doFrame 46',110,130)
    draw=add(11,'DrawFrames 46',115,140);add(11,'eglSwapBuffersWithDamageKHR',130,140,draw)
    add(20,'postComposition',150,160)
    for stamp,identity in ((115,96),(130,97),(150,98)):
        add(30,'H:ReceiveVsync name:rs now:%d vsyncId:%d'%(stamp*M,identity),stamp,stamp+1)
    raw['states']={tid:[[0,500*M,'running',1,2,int(tid)%4]] for tid in raw['thread_names']}
    raw.update(wakes={},first_ns=0,last_ns=500*M,_analysis_platform='guest')
    return raw


@pytest.mark.parametrize('clock',[True,False])
def test_whole_window_chart_and_comp_facts_for_a_short_application_frame(clock):
    from perfsage.vnext.window_analysis import _analyze_one_trace
    from perfsage.vnext.window_pipeline import WindowTrace,TraceBounds
    from perfsage.vnext.window_report import build_fence_window_payload
    raw=full_trace()
    if not clock:raw['functions']['30']=[r for r in raw['functions']['30'] if 'now:' not in r['name']]
    trace=WindowTrace(Path('synthetic'),{},raw,{},TraceBounds(0,500*M));queried=[]
    def analyzer(observation,facts,**kwargs):
        queried.append(facts)
        return [dict(status='supported',mechanism='function_load',function='DrawFrames 46',candidate_impact_ns=10*M)],[],None
    result,=_analyze_one_trace('synthetic',[dict(row=2,start_ms=220,end_ms=260,local_trace='synthetic',
        application_name='com.test.app')],'fence-gap',{'_scheduler_platform':'guest'},'numpy','aosp',
        trace_loader=lambda *args:trace,frame_analyzer=analyzer)
    assert result['frame_decision']['kind']==('long_frame' if clock else 'short_frames')
    if clock:
        assert result['frame_decision']['representative']['do_frame_vsync_id']==46
        assert any(f.get('frame_composition_scopes') for f in queried)
    chart=result['interval_trace_evidence']['target']
    assert chart['start_ns']<=110*M and chart['end_ns']>=260*M
    assert chart['thread_order'][:4]==['10','11','32','33']
    assert chart['selection_events'] and chart['evidence_events']==[]
    payload=build_fence_window_payload(dict(windows=[result],trace_count=1))
    projected=payload['frame']['items'][0]['trace_evidence']['target']
    assert projected['start_ns']==chart['start_ns'] and projected['end_ns']==chart['end_ns']


def test_compthread_can_supply_native_root_after_harmony_deadline_admission():
    from perfsage.vnext.window_analysis import _analyze_one_trace
    from perfsage.vnext.window_pipeline import WindowTrace,TraceBounds
    from perfsage.vnext.window_report import build_fence_window_payload
    raw=full_trace();comp=raw['functions']['32'][0];comp['end_ns']=280*M
    raw['functions']['32'].append(dict(id=5000,parent_id=comp['id'],name='CompositionBusiness',start_ns=211*M,end_ns=279*M))
    for row in raw['functions']['33']:
        if row['name']=='H:Waiting for PresentFence_0 50':row['end_ns']=300*M
    trace=WindowTrace(Path('synthetic'),{},raw,{},TraceBounds(0,500*M))
    result,=_analyze_one_trace('synthetic',[dict(row=2,start_ms=280,end_ms=310,local_trace='synthetic',
        application_name='com.test.app')],'fence-gap',{'_scheduler_platform':'guest'},'numpy','aosp',trace_loader=lambda *args:trace)
    assert result['frame_decision']['kind']=='long_frame'
    assert result['details'][0]['function']=='CompositionBusiness'
    payload=build_fence_window_payload(dict(windows=[result],trace_count=1))
    item=payload['frame']['items'][0];chart=item['trace_evidence']['target']
    assert item['target']['analysis_results'][0]['root_cause_scope']=='frame_thread'
    assert chart['end_ns']>=310*M
    comp_ids={e['id'] for t in chart['tracks'] if t['thread_key']=='32' for e in t['events'] if e['name']=='CompositionBusiness'}
    assert comp_ids.intersection(mark['id'] for mark in chart['evidence_events'])


def test_reverse_window_selection_uses_the_same_observed_vsync_kernel():
    from perfsage.analysis.fence_chain import resolve,select_window
    raw=full_trace();result=resolve(raw,220*M,260*M,'guest')
    plan=select_window(result,33_333_334,raw=raw)
    assert plan['selection_mode']=='typical_long_frame'
    assert plan['delivery_cycles']['basis']=='harmony_observed_vsync'
    without_clock=select_window(result,33_333_334)
    assert without_clock['selection_mode']=='multi_frame' and without_clock['representative_chain']==-1


def test_invalid_native_sibling_does_not_publish_a_partial_cycle_plan():
    import ctypes
    import numpy as np
    from perfsage.interval_ops import native_library
    from perfsage.analysis.fence_chain import _Marker
    from perfsage.analysis.decision_kernel import _bound
    ip=ctypes.POINTER(ctypes.c_int64)
    rows=np.asarray([[0,1,1,1,2,0,3,1,0,30],[2,1,1,1,2,0,3,1,0,30]],dtype=np.int64)
    names=(ctypes.c_char_p*2)(b'commitlayers rate:60',b'commitlayers rate:60')
    output=np.full(13,777,dtype=np.int64)
    call=_bound(native_library(),'perfsage_delivery_cycles',(ip,ctypes.POINTER(ctypes.c_char_p),ctypes.c_size_t,
        ctypes.POINTER(_Marker),ctypes.c_size_t,ip))
    assert call(rows.ctypes.data_as(ip),names,2,None,0,output.ctypes.data_as(ip))==2
    assert np.all(output==777)
