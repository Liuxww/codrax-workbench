"""Known correspondence across fragmented operations; real native policy."""
from copy import deepcopy
import ctypes
import math
import pytest
from time import perf_counter

from perfsage.interval_ops import native_library
from perfsage.operation_frame_matching import rank_candidates
from perfsage.vnext.legacy_frame_matching import plan
from perfsage.vnext.frame_comparison_scope import operation_source_pairs,operation_populations


@pytest.fixture(autouse=True)
def isolated_marker_history(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'marker-history.sqlite'))


def test_native_anchor_policy_duration_is_support_not_identity():
    target=dict(function_cost=80,_operation_offset_us=100000)
    baseline=[dict(function_cost=60,_operation_offset_us=100000,_observed_jank=True),
              dict(function_cost=2,_operation_offset_us=100000),
              dict(function_cost=80,_operation_offset_us=900000,_observed_jank=True)]
    values=[(.6,[],{'identity_score':.6})]*3
    result,_=rank_candidates(target,baseline,values,[False]*3,[True]*3,100000,[('click',(90000,90000)),('resume',(150000,150000))])
    assert result[0][1]==result[1][1]==1 and result[0][0]>result[1][0]
    assert result[2][1]==0
    result,_=rank_candidates(target,baseline,values,[False]*3,[True]*3,100000,[])
    assert all(row[1]==0 for row in result)
    result,_=rank_candidates(target,baseline,values,[True]*3,[False]*3,100000,[])
    assert all(row[1]==0 for row in result)


def test_distinctive_anchors_outrank_a_long_generic_decoy():
    target=dict(function_cost=80,_operation_offset_us=100000)
    baseline=[dict(function_cost=20,_operation_offset_us=100000),
              dict(function_cost=80,_operation_offset_us=900000,_observed_jank=True)]
    result,_=rank_candidates(target,baseline,[(.5,[],{'identity_score':.5}),(1.,[],{'identity_score':1.})],
        [True,True],[True,True],100000,[('checkpoint',(90000,90000))])
    assert result[0][1]==1 and result[1][1]==0


def test_slow_frames_with_conflicting_click_ordinals_do_not_match():
    from perfsage.interaction_alignment import InteractionFrameMatcher
    from test_frame_behavior_matching import frame
    target=frame('target',120000,80);baseline=frame('baseline',120000,80)
    for row in (target,baseline):
        row.update(_operation_offset_us=120000,_exact_operation_population=True,
            _behavior_profile={'RareBusinessCall':dict(count=1,duration_ms=60)},
            _event_anchors=(('checkpoint',20000),))
    def event(time):
        return dict(app_name='app',test_scene_name='case',test_scene_trial_id='1',operation_ordinal='1',
            thread_name='app',timestamp=time,type='click',status='input')
    result=InteractionFrameMatcher().match_target_frames([target],[baseline],{'t::target'},
        [event(10000),event(110000)],[event(10000)])
    assert result[0]['alignment']['matches']==[]


def test_native_candidate_formula_and_atomic_validation():
    import numpy as np
    rows=np.array([[.6,.6,1,1,80,60,1,10000,20000,50000,60000,100000]],dtype=np.float64)
    out=np.full((1,5),-7.,dtype=np.float64)
    pointer=ctypes.POINTER(ctypes.c_double);function=native_library().perfsage_operation_candidates
    function.argtypes=[pointer,ctypes.c_size_t,pointer];function.restype=ctypes.c_int
    assert function(rows.ctypes.data_as(pointer),1,out.ctypes.data_as(pointer))==0
    expected=.38*.6+.50*math.exp(-.5*.1**2)+.08*.75+.04
    assert abs(out[0,0]-expected)<1e-12
    rows[0,-1]=0;out.fill(-7)
    assert function(rows.ctypes.data_as(pointer),1,out.ctypes.data_as(pointer))==2
    assert (out==-7).all()


def fragmented_operation(count=50):
    raw={};sources={};observations=[];scopes=[]
    for side in ('target','baseline'):
        origin=1000000 if side=='target' else 5000000
        for index in range(count):
            sid=side+'-'+str(index if side=='target' else count-index)
            # Distinct letters survive dynamic-number canonicalization.
            marker='Checkpoint'+chr(65+index//26)+chr(65+index%26)
            start=(origin+index*200000+20000)*1000
            cost=60 if side=='target' else 50 if index<31 else 30
            scope=dict(application='com.example.reader',test_case_name='scroll',test_case_execution_id='execution-A',
                operation_index=1,operation_name='swipe',operation_start_us=origin,operation_end_us=origin+count*200000)
            sources[sid]=dict(source_id=sid,path=sid+'.ftrace',side=side,status='observed')
            scopes.append(dict(scope,source_id=sid,side=side,start_us=origin,end_us=origin+count*200000,time_domain='trace'))
            raw[sid]={'thread_names':{'10':'com.example.reader'},'functions':{'10':[
                dict(id=1,parent_id=None,name=marker,start_ns=start-10000000,end_ns=start-9000000),
                dict(id=2,parent_id=None,name='Choreographer#doFrame 1',start_ns=start,end_ns=start+cost*1000000),
                dict(id=3,parent_id=2,name='draw',start_ns=start,end_ns=start+1000000)]}}
            if index<(40 if side=='target' else 31):
                observations.append(dict(observation_id=sid,metric_id=sid,source_id=sid,side=side,
                    metric_kind='jank',thread_id=10,start_ns=start,end_ns=start+cost*1000000,scope=scope))
    populations=operation_populations(list(sources.values()),scopes)
    contract=dict(method='raw_counts_only',matched_pairs=[],frame_operation_populations=populations,
        frame_source_pairs=operation_source_pairs(list(sources.values()),scopes,observations,populations=populations))
    return observations,raw,sources,contract


def test_hundred_trace_fragments_form_one_operation_with_40_known_pairs():
    observations,raw,sources,contract=fragmented_operation();before=deepcopy(raw)
    started=perf_counter();result=plan(observations,raw,sources,contract)
    assert result['aligned_groups']==1
    assert result['counts']==dict(baseline_jank=31,baseline_normal=9,unmatched=0)
    references={r['observation_id']:r for r in result['baseline_references']}
    targets={r['observation_id']:r for r in observations if r['side']=='target'}
    for match in result['rows']:
        target=targets[match['target_observation_id']];baseline=references[match['baseline_observation_id']]
        assert target['start_ns']-1000000000==baseline['start_ns']-5000000000
        assert baseline['source_id']=='baseline-'+str(50-int(match['target_observation_id'].split('-')[-1]))
    assert raw==before
    print('100 fragments / 40 target janks native matching seconds:',round(perf_counter()-started,3))


def test_distinct_executions_never_share_candidates():
    observations,raw,sources,contract=fragmented_operation(3)
    for row in observations:
        if row['side']=='baseline':row['scope']['test_case_execution_id']='execution-B'
    contract['frame_operation_populations']=[];contract['frame_source_pairs']=[]
    result=plan(observations,raw,sources,contract)
    assert result['counts']['unmatched']==3 and result['aligned_groups']==0


def test_inserted_short_baseline_frame_does_not_displace_the_long_counterpart():
    from perfsage.frame_marker_statistics import FrameMarkerStatistics,default_statistics_path
    FrameMarkerStatistics(default_statistics_path()).observe([
        dict(app_name='com.example.reader',trace_path_id='history',thread_id=10,kernel_time=i,
             _behavior_profile={'draw':dict(count=1,duration_ms=1)}) for i in range(100)])
    observations,raw,sources,contract=fragmented_operation(3)
    first=raw['baseline-3']['functions']['10']
    start=first[1]['start_ns']-5000000
    first.append(dict(id=4,parent_id=None,name='Choreographer#doFrame 2',start_ns=start,end_ns=start+1000000))
    result=plan(observations,raw,sources,contract)
    assert result['counts']==dict(baseline_jank=3,baseline_normal=0,unmatched=0)
    assert all(row['top_function']=='Choreographer#doFrame 1' for row in result['baseline_references'])


def test_fragment_bounds_do_not_restart_operation_time():
    from perfsage.vnext.frame_comparison_scope import operation_origins
    records=[dict(source_id='a',scope={'operation_start_us':1000}),dict(source_id='b',scope={'operation_start_us':2000})]
    assert operation_origins(records,{})=={'a':1000.,'b':1000.}
    sources={'a':{'clock_alignment':dict(status='aligned',offset_ns=1000000)},
             'b':{'clock_alignment':dict(status='aligned',offset_ns=500000)}}
    assert operation_origins(records,sources)=={'a':1000.,'b':1500.}


def test_repeated_catalog_events_across_fragments_do_not_hide_click_anchors():
    from perfsage.vnext.legacy_frame_matching import _merge_source_events
    event=dict(timestamp=100,type='click',status='input',thread_name='app')
    merged=_merge_source_events([dict(event,_source_id='first'),dict(event,_source_id='second')])
    assert len(merged)==1
    assert len(_merge_source_events([dict(event,_source_id='first'),dict(event,_source_id='first')]))==2
    assert len(_merge_source_events([dict(event,_source_id='first'),dict(event,type='swipe',_source_id='second')]))==2


def test_case_matching_projection_preserves_decisions_and_rejects_conflicts():
    import pytest
    from perfsage.vnext.frame_comparison_scope import merge_frame_contracts
    row=dict(target_observation_id='t',baseline_observation_id='b',status='baseline_normal')
    contract=dict(frame_matches=[row],frame_matching=dict(rows=[row],aligned_groups=1,all_target_janks_attempted=True))
    merged=merge_frame_contracts([contract,contract])
    assert merged['frame_matches']==[row] and merged['frame_matching']['target_jank_frames']==1
    assert merged['frame_matching']['counts']['baseline_normal']==1
    other=dict(frame_matching=dict(rows=[dict(row,baseline_observation_id='other')]))
    with pytest.raises(ValueError,match='conflicting'):merge_frame_contracts([contract,other])


def test_engine_uses_native_matching_for_a_scoped_operation(tmp_path):
    import json
    from perfsage.vnext.engine import create_run,analyze_run
    target=tmp_path/'target.ftrace';baseline=tmp_path/'baseline.ftrace'
    for path,cost in ((target,.06),(baseline,.05)):
        path.write_text('com.demo.app-10 ( 10) [000] .... 1.000000: sched_switch: prev_pid=0 prev_state=R ==> next_pid=10\n'
            'com.demo.app-10 ( 10) [000] .... 1.005000: print: B|10|BusinessCheckpoint\n'
            'com.demo.app-10 ( 10) [000] .... 1.006000: print: E\n'
            'com.demo.app-10 ( 10) [000] .... 1.010000: print: B|10|Choreographer#doFrame 101\n'
            'com.demo.app-10 ( 10) [000] .... %.6f: print: E\n'%(1.01+cost),encoding='utf-8')
    run=create_run([target],tmp_path/'work',run_id='pair',baseline=[baseline],jank_mode='frame_duration',
                   backend='cpp',workers=1,tool_dir=tmp_path/'no-tools')
    path=run/'import.json';manifest=json.loads(path.read_text(encoding='utf-8'))
    manifest['local_scopes']=[dict(side=s['side'],source_id=s['source_id'],application_name='com.demo.app',
        test_case_name='case',test_case_execution_id='A',operation_name='open',operation_index=1,
        start_us=1000000,end_us=1200000,time_domain='trace') for s in manifest['sources']]
    path.write_text(json.dumps(manifest),encoding='utf-8')
    result=analyze_run(run,workers=1)
    matching=result['comparison_contract']['frame_matching']
    assert matching['aligned_groups']==1 and matching['counts']['baseline_jank']==1
    assert matching['rows'][0]['match_basis'] in ('behavior','position','position_and_behavior','operation_anchors')
    assert any('跨 Trace 汇总' in reason for reason in matching['rows'][0]['reasons'])
