"""Raw measured differences stay exact and ordered without Python ranking."""
from copy import deepcopy
import ctypes
import random
import numpy as np
import pytest
from perfsage.analysis import paired_facts,paired_kernel
from perfsage.analysis.decision_kernel import supports,_bound


@pytest.fixture(autouse=True)
def require_native():
    if not supports('perfsage_pair_measurement_deltas'):pytest.skip('native paired projection unavailable')


def test_precomputed_header_count_must_match_pairs():
    from test_paired_raw_investigation import finding
    pair=(finding('t',100,100),finding('b',25,25))
    for metadata in ([],[{},None]):
        with pytest.raises(ValueError,match='metadata count mismatch'):
            paired_facts.measure_pairs([pair],metadata=metadata)


def test_random_differences_and_independent_stable_order():
    rng=random.Random(741)
    for count in (0,1,2,31,79):
        rows=[tuple(rng.randrange(-1000,1000) for _ in range(8)) for _ in range(count)]
        split=count//2;groups=[(0,split),(split,count-split)]
        deltas,order=paired_kernel.measurement_deltas(rows,groups)
        expected=[[row[i]-row[i+4] for i in range(4)] for row in rows]
        assert deltas.tolist()==expected
        expected_order=[]
        for start,size in groups:
            expected_order.extend(sorted(range(start,start+size),key=lambda i:-max(expected[i][1:3])))
        assert order.tolist()==expected_order
    assert paired_kernel.measurement_deltas([(0,1,1,0,0,0,0,0)]*3,[(0,3)])[1].tolist()==[0,1,2]


def test_invalid_subtraction_or_ranges_publish_nothing():
    from perfsage.interval_ops import native_library
    ptr=ctypes.POINTER(ctypes.c_int64)
    invoke=_bound(native_library(),'perfsage_pair_measurement_deltas',
        (ptr,ctypes.c_size_t,ptr,ctypes.c_size_t,ptr,ptr))
    rows=np.zeros((2,8),dtype=np.int64);out=np.full((2,4),17,dtype=np.int64);order=np.full(2,23,dtype=np.int64)
    rows[1,0]=2**63-1;rows[1,4]=-1
    groups=np.asarray([(0,2)],dtype=np.int64)
    call=lambda:invoke(rows.ctypes.data_as(ptr),2,groups.ctypes.data_as(ptr),len(groups),out.ctypes.data_as(ptr),order.ctypes.data_as(ptr))
    assert call()==2
    assert np.all(out==17) and np.all(order==23)
    rows[:]=0;groups[:]=[(1,2)]
    assert call()==2
    assert np.all(out==17) and np.all(order==23)
    assert paired_kernel.measurement_deltas([(2**63,0,0,0,0,0,0,0)],[]) is None


def test_pair_projection_batches_resources_and_functions_once(monkeypatch):
    from test_cpp_function_measurements import fact
    from perfsage.analysis.core import measure_analysis_scopes
    pairs=[]
    for i in range(8):
        t={'observation_id':'t'+str(i),'start_ns':0,'end_ns':1000,'result':fact(i)}
        b={'observation_id':'b'+str(i),'start_ns':0,'end_ns':900,'result':fact(i+8)}
        for side,value in enumerate((t,b)):
            value['result'].update(kernel_wait_context={'io_requests':[{'start_ns':0,'end_ns':i+side}],
                'blocked_reasons':[{'caller':'ipc'}]},binder_context={'pairs':[{}]*side})
            value['result']['resource_context'].update(interrupt_totals_ns={'irq':i-side},
                top_running_threads=[{'thread_name':'worker','running_ns':i+side}])
        pairs.append((t,b))
    before=deepcopy(pairs);facts=[f['result'] for pair in pairs for f in pair]
    functions,resources=measure_analysis_scopes(facts)
    expected=[paired_facts._reference_project_pair_measurement(t,b,functions[i*2:i*2+2],resources[i*2:i*2+2])
              for i,(t,b) in enumerate(pairs)]
    original=paired_kernel.measurement_deltas;calls=[]
    def record(rows,ranges):
        calls.append(len(ranges));return original(rows,ranges)
    monkeypatch.setattr(paired_kernel,'measurement_deltas',record)
    assert paired_facts._project_pair_measurements(pairs,functions,resources)==expected
    assert calls==[8] and pairs==before


def test_out_of_integer_domain_preserves_reference_projection():
    resources={'median_cpu_frequency':None,'median_cpu_max_limit':None,
        'competing_running_ns':{'worker':2**100},'interrupt_ns':{},'cpu_idle_ns':{},
        'blocked_callers':{},'io_duration_ns':0,'binder_pair_count':0}
    baseline=dict(resources,competing_running_ns={})
    assert paired_facts._resource_summary_delta(resources,baseline)==paired_facts._reference_resource_summary_delta(resources,baseline)


def test_production_pair_measurement_borrows_columns_without_intermediate_function_dicts(monkeypatch):
    from test_cpp_function_measurements import fact
    from perfsage.analysis import core
    target={'observation_id':'t','start_ns':0,'end_ns':1000,'result':fact(2)}
    baseline={'observation_id':'b','start_ns':0,'end_ns':900,'result':fact(3)}
    fn,res=core.measure_analysis_scopes([target['result'],baseline['result']])
    expected=paired_facts._reference_project_pair_measurement(target,baseline,fn,res)
    def forbidden(*args):raise AssertionError('intermediate dictionary projection')
    monkeypatch.setattr(core,'_project_measurement',forbidden)
    assert paired_facts._measure_pair_batch([(target,baseline)])==[expected]
