"""Known correspondence across fragmented operations; real native policy."""
from copy import deepcopy
import ctypes
import math
import pytest
from time import perf_counter

from perfsage.interval_ops import native_library
from perfsage.vnext.frame_comparison_scope import operation_source_pairs,operation_populations


@pytest.fixture(autouse=True)
def isolated_marker_history(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'marker-history.sqlite'))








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








def test_fragment_bounds_do_not_restart_operation_time():
    from perfsage.vnext.frame_comparison_scope import operation_origins
    records=[dict(source_id='a',scope={'operation_start_us':1000}),dict(source_id='b',scope={'operation_start_us':2000})]
    assert operation_origins(records,{})=={'a':1000.,'b':1000.}
    sources={'a':{'clock_alignment':dict(status='aligned',offset_ns=1000000)},
             'b':{'clock_alignment':dict(status='aligned',offset_ns=500000)}}
    assert operation_origins(records,sources)=={'a':1000.,'b':1500.}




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
