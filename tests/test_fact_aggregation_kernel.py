"""Disjoint blocker facts retain identity, totals, first metadata and ordering."""
from copy import deepcopy
import ctypes
import random
import numpy as np
import pytest
from perfsage.analysis import fact_aggregation
from perfsage.analysis.decision_kernel import supports,_bound
from perfsage.trace_pipeline_vnext import _merge_interval_results,_reference_merge_interval_numbers,STATES


@pytest.fixture(autouse=True)
def require_native():
    if not supports('perfsage_merge_fact_numbers'):pytest.skip('fact number aggregation unavailable')


def pieces(seed):
    rng=random.Random(seed);results=[]
    for i in range(rng.randrange(1,12)):
        result=dict(states_ns={state:rng.randrange(30) for state in STATES},unknown_ns=i,
            functions=[dict(id='parent',name='work',parent_id=None),dict(id='child',name='leaf',parent_id='parent')],
            resource_context=dict(max_observed_cpu_frequency=rng.randrange(-5,50),
                interrupt_totals_ns={'irq':rng.randrange(-5,20)},cpu_idle_totals_ns={i%3:i},
                target_runnable_priority_durations=[dict(scheduler_priority=p,duration_ns=rng.randrange(-5,20))
                    for p in (None,0,10,-10)],runnable_running_threads=[dict(thread_id=tid,thread_name='worker'+str(i),
                    running_ns=rng.randrange(-5,20),equivalent_running_ns=rng.randrange(-5,20),
                    frequency_covered_running_ns=rng.randrange(10)) for tid in (None,0,8)]))
        results.append(result)
    return results


def test_random_totals_and_ties_equal_independent_reference():
    for seed in range(100):
        results=pieces(seed);before=deepcopy(results)
        assert fact_aggregation.merge_numbers(results,STATES)==_reference_merge_interval_numbers(results)
        assert results==before


def test_complete_merge_is_equal_and_never_runs_reference_arithmetic(monkeypatch):
    import perfsage.trace_pipeline_vnext as pipeline
    results=pieces(8);before=deepcopy(results);original=fact_aggregation.merge_numbers
    monkeypatch.setattr(fact_aggregation,'merge_numbers',lambda *args:None)
    expected=_merge_interval_results(results)
    monkeypatch.setattr(fact_aggregation,'merge_numbers',original)
    def forbidden(*args):raise AssertionError('native facts must not repeat reference arithmetic')
    monkeypatch.setattr(pipeline,'_reference_merge_interval_numbers',forbidden)
    assert _merge_interval_results(results)==expected and results==before


def test_prepared_function_view_is_borrowed_without_intermediate_tree_copy():
    from collections.abc import Mapping
    from perfsage.trace_pipeline_vnext import _prepare_blocker_functions
    results=pieces(8);before=deepcopy(results)
    prepared=_prepare_blocker_functions(results,20)
    expected=_merge_interval_results(results);expected['functions']=prepared
    class UncopyableFunction(Mapping):
        def __init__(self,row):self.row=row
        def __getitem__(self,key):return self.row[key]
        def __len__(self):return len(self.row)
        def __iter__(self):raise AssertionError('discarded intermediate function copy')
    for result in results:result['functions']=[UncopyableFunction(row) for row in result['functions']]
    actual=_merge_interval_results(results,prepared_functions=prepared)
    assert actual==expected and actual['functions'] is prepared
    assert [dict(row.row) for result in results for row in result['functions']]==[
        row for result in before for row in result['functions']]


def test_unbounded_integer_keeps_exact_reference_domain():
    results=pieces(1);results[0]['states_ns']['running']=2**100
    assert fact_aggregation.merge_numbers(results,STATES) is None
    merged=_merge_interval_results(results)
    assert merged['states_ns']['running']==_reference_merge_interval_numbers(results)['states_ns']['running']


def test_native_overflow_and_inconsistent_identity_publish_nothing():
    from perfsage.interval_ops import native_library
    ptr=ctypes.POINTER(ctypes.c_int64)
    invoke=_bound(native_library(),'perfsage_merge_fact_numbers',(ptr,ctypes.c_size_t,ctypes.c_size_t,ptr,ptr))
    rows=np.asarray([[0,0,2**63-1,0,0,0,0],[0,0,1,0,0,0,0]],dtype=np.int64)
    output=np.full((1,3),17,dtype=np.int64);order=np.full(1,29,dtype=np.int64)
    def run():return invoke(rows.ctypes.data_as(ptr),2,1,output.ctypes.data_as(ptr),order.ctypes.data_as(ptr))
    assert run()==2 and np.all(output==17) and np.all(order==29)
    rows[:]=[[0,0,1,0,0,0,0],[0,1,1,0,0,0,0]]
    assert run()==2 and np.all(output==17) and np.all(order==29)
