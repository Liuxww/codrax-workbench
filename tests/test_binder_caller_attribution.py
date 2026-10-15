from copy import deepcopy
import pytest
from perfsage.analysis.rules import exclusive_function_load
from perfsage.analysis.core import analyze_function_scope
from perfsage.analysis.frame_scope import blocked_call
from perfsage.analysis.call_attribution import is_binder_transaction


def row(identity,name,a=0,b=100,parent=None,**kwargs):
    return dict(id=identity,name=name,start_ns=a,end_ns=b,parent_id=parent,
                complete=True,scheduler_coverage_complete=True,states_ns={'running':b-a},**kwargs)


@pytest.mark.parametrize('name',['binder transaction','H:binder transaction','Binder transaction async',' binder_transaction (12)'])
def test_transaction_load_belongs_to_parent_without_changing_raw_facts(name):
    rows=[row(1,'callService'),row(2,name,10,90,1)]
    before=deepcopy(rows)
    loads=exclusive_function_load(rows,[{'start_ns':0,'end_ns':100}])
    assert [load['name'] for load in loads]==['callService']
    assert loads[0]['running_ns']==100 and loads[0]['wall_ns']==100 and loads[0]['calls']==1
    assert rows==before
    assert blocked_call(rows,rows[1]) is rows[0]


def test_nested_wrappers_skip_markers_but_preserve_real_child_work():
    rows=[row(1,'callService'),row(2,'binder transaction',10,90,1),
          row(3,'frame count',10,90,2,marker_type='C'),row(4,'H:binder transaction',10,90,3),
          row(5,'serverWork',30,50,4)]
    loads=exclusive_function_load(rows,[{'start_ns':0,'end_ns':100}])
    assert [(load['name'],load['running_ns']) for load in loads]==[('callService',80),('serverWork',20)]
    assert sum(load['running_ns'] for load in loads)==100
    assert blocked_call(rows,rows[3]) is rows[0]


def test_missing_parent_and_parent_cycle_do_not_select_transaction():
    orphan=row(2,'binder transaction',parent=99)
    assert exclusive_function_load([orphan])==[]
    assert blocked_call([orphan],orphan) is None
    first=row([1],'binder transaction',parent=[2]);second=row([2],'H:binder transaction',parent=[1])
    assert exclusive_function_load([first,second])==[]
    assert blocked_call([first,second],second) is None


def test_parent_identity_is_thread_local_and_json_roundtrip_safe():
    rows=[row([1],'right',thread_id=10),row([2],'binder transaction',10,90,[1],thread_id=10),
          row([1],'wrong',thread_id=20)]
    assert blocked_call(rows,rows[1]) is rows[0]
    assert blocked_call(rows[1:],rows[1]) is None


def test_real_binder_api_and_similar_business_name_are_unchanged():
    for name in ('BinderProxy.transact','IPCThreadState::transact','binder transactionalWork'):
        assert not is_binder_transaction(name)
        assert exclusive_function_load([row(1,name)])[0]['name']==name


def test_incomplete_parent_does_not_get_supported_load_from_complete_transaction():
    parent=row(1,'caller');parent['complete']=False
    assert exclusive_function_load([parent,row(2,'binder transaction',10,90,1)])==[]


def test_rank_and_paired_deltas_select_caller_in_shared_decision_path():
    rows=[row(1,'callService'),row(2,'binder transaction',10,90,1)]
    comparison={'status':'paired','function_deltas':[{'function':'callService','exclusive_running_delta_ns':30,'call_delta':0}]}
    loads=analyze_function_scope(rows,[{'start_ns':0,'end_ns':100}],comparison,100,{'function_load_min_duration_ms':0,'function_load_min_running_ratio':0})
    assert loads.candidates[0]['name']=='callService'
    assert loads.candidates[0]['running_delta_ns']==30


def test_encoded_and_reference_paths_agree_without_mutating_borrowed_columns():
    import numpy as np
    from perfsage.analysis.trace_context import register
    from perfsage.interval_ops import StateDurationOperator
    from perfsage.analysis.core import analyze_function_scope
    rows=[row(1,'callService'),row(2,'binder transaction',10,90,1)]
    context=register(rows,StateDurationOperator([(0,100,'running')],('running','runnable','sleep','d','io')))
    if context is None:pytest.skip('encoded native scope unavailable')
    batch=context.query([(0,100)]);encoded=batch.attach(rows,0)
    if getattr(encoded,'_native_scope',None) is None:pytest.skip('encoded native scope unavailable')
    original=encoded._native_scope.calls.copy()
    native=analyze_function_scope(encoded,[],{},100,{'function_load_min_duration_ms':0,'function_load_min_running_ratio':0})
    assert native is not None
    expected=exclusive_function_load(rows,[{'start_ns':0,'end_ns':100}])
    assert [(load['name'],load['running_ns']) for load in native.leaves]==[(load['name'],load['running_ns']) for load in expected]
    np.testing.assert_array_equal(encoded._native_scope.calls,original)

@pytest.mark.parametrize('threads',[False,True])
def test_cpp_remeasures_precomputed_wrapper_loads(threads):
    import numpy as np
    from dataclasses import replace
    from perfsage.analysis import core
    from perfsage.analysis.decision_kernel import supports
    if not supports('perfsage_function_wrapper_abi'):pytest.skip('wrapper kernel unavailable')
    rows=[row(1,'caller',thread_id=10),row(2,'binder transaction',10,90,1,thread_id=10)]
    running=[{'start_ns':0,'end_ns':100,'thread_id':10}]
    if threads:
        rows += [row(1,'other',thread_id=20)]
        running += [{'start_ns':0,'end_ns':100,'thread_id':20}]
    packet=core.prepare_function_scope(rows,running,{},100,{'function_load_min_duration_ms':0,'function_load_min_running_ratio':0})
    assert packet.calls[1,7]==2
    # Deliberately stale groups: C++ must ignore these rather than trusting ABI 3.
    stale=np.zeros((len(packet.names),6),dtype=np.int64)
    stale[1]=[1,80,80,80,80,1];stale.flags.writeable=False
    packet=replace(packet,measured_loads=stale)
    output=core.execute_function_scope(packet)
    assert [(x['name'],x['running_ns']) for x in output.leaves]==([('caller',100),('other',100)] if threads else [('caller',100)])


def test_cpp_summary_keeps_transaction_facts_but_attributes_exclusive_work(monkeypatch):
    from perfsage.analysis import paired_facts
    from perfsage.analysis.decision_kernel import supports
    if not supports('perfsage_function_wrapper_abi'):pytest.skip('wrapper kernel unavailable')
    rows=[row(1,'caller'),row(2,'binder transaction',10,90,1)]
    result={'functions':rows,'resource_context':{'target_running_intervals':[{'start_ns':0,'end_ns':100}]}}
    monkeypatch.setattr(paired_facts,'_reference_function_summary',lambda *a:pytest.fail('native Binder scope used oracle'))
    summary=paired_facts.function_summaries([result])[0]
    assert summary['caller']['exclusive_running_ns']==100
    assert summary['caller']['calls']==1
    assert summary['binder transaction']['calls']==1
    assert summary['binder transaction']['running_ns']==80
    assert summary['binder transaction'].get('exclusive_running_ns',0)==0


def test_old_native_library_cannot_reintroduce_transaction_leaf(monkeypatch):
    from perfsage.analysis import core,decision_kernel
    monkeypatch.setattr(decision_kernel,'supports',lambda name: name!='perfsage_function_wrapper_abi')
    assert core.prepare_function_scope([row(1,'caller'),row(2,'binder transaction',10,90,1)],[],{},100,{}) is None
