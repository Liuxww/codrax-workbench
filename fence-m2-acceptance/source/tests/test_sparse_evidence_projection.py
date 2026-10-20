from copy import deepcopy
import pytest
from perfsage.analysis.evidence_dedup import primary_function_evidence,repeats_primary_evidence


@pytest.mark.parametrize('change',[{'start_ns':None},{'end_ns':None}])
def test_missing_window_bounds_do_not_invent_duplicate_evidence(change):
    row=dict(start_ns=0,end_ns=10,thread_id=1,result=dict(functions=[dict(name='work',start_ns=0,end_ns=10)]))
    row.update(change);before=deepcopy(row)
    evidence=primary_function_evidence(row,dict(mechanism='function_load',function='work'))
    assert evidence['primary_function_markers']==[] and row==before
    assert not repeats_primary_evidence(evidence,dict(source='trace_mechanism',trace_markers=[dict(name='work',thread_id=1,start_ns=0,end_ns=10)]))


def test_sparse_call_is_skipped_without_losing_complete_calls():
    row=dict(start_ns=2,end_ns=8,thread_id=1,result=dict(functions=[dict(name='work'),dict(name='work',start_ns=0,end_ns=10)]))
    evidence=primary_function_evidence(row,dict(mechanism='function_load',function='work'))
    assert evidence['primary_function_markers']==[dict(name='work',thread_id=1,start_ns=2,end_ns=8)]
