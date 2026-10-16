"""Single native computation boundary; this is not whole-workbench acceptance."""
import ctypes
import pytest
from test_sys_native_facts import capture,events
from perfsage.native_analysis import execute


def test_one_call_opens_trace_and_returns_native_verdict_without_python_analysis(tmp_path,monkeypatch):
    path=capture(tmp_path/'one-call.sys',events())
    import perfsage.sys_trace as decoder
    import perfsage.native_trace as legacy
    import perfsage.trace_pipeline_vnext as pipeline
    import perfsage.analysis.rules as rules
    from perfsage.interval_ops import native_library
    library=native_library();original=library.perfsage_execute_analysis;calls=[]
    class Counted:
        def __call__(self,*args):calls.append(1);return original(*args)
    counted=Counted()
    original.argtypes=(ctypes.POINTER(__import__('perfsage.native_analysis',fromlist=['_Request'])._Request),
                       ctypes.POINTER(__import__('perfsage.native_analysis',fromlist=['_Result'])._Result))
    original.restype=ctypes.c_int
    monkeypatch.setattr(library,'perfsage_execute_analysis',counted)
    def forbidden(*args,**kwargs):pytest.fail('intermediate analysis entered Python')
    monkeypatch.setattr(decoder,'_metadata',forbidden)
    monkeypatch.setattr(legacy,'TextTraceSession',forbidden)
    monkeypatch.setattr(pipeline,'query_snapshot',forbidden)
    monkeypatch.setattr(rules,'analyze_observation',forbidden)
    result=execute([dict(path=path,identity='observation-1')],
        [dict(source=0,tid=1,start_ns=1_000_000_000,end_ns=1_036_000_000)],unit_identity='case-execution-batch')
    assert calls==[1]
    assert result['results'][0]['primary_conclusion']['state']=='running'
    assert result['results'][0]['unknown_ns']==0
    assert result['production_ready'] is False  # Full migration gates are still outstanding.


def test_atomic_validation_and_cancellation_return_no_partial_conclusions(tmp_path):
    path=capture(tmp_path/'cancel.sys',events());sources=[dict(path=path,identity='one')]
    with pytest.raises(ValueError,match='cancelled'):
        execute(sources,[dict(source=0,tid=1,start_ns=1_000_000_000,end_ns=1_036_000_000)],cancelled=ctypes.c_uint32(1))
    with pytest.raises(ValueError,match='window'):
        execute(sources,[dict(source=0,tid=1,start_ns=1,end_ns=2),dict(source=0,tid=1,start_ns=9,end_ns=8)])


def test_source_budget_is_applied_inside_native_execution(tmp_path):
    path=capture(tmp_path/'budget.sys',events())
    with pytest.raises(ValueError,match='event budget'):
        execute([dict(path=path,identity='one',max_events=1)],
                [dict(source=0,tid=1,start_ns=1_000_000_000,end_ns=1_036_000_000)])
