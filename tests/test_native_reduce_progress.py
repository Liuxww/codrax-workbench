"""Actual reduce progress is observational and preserves both ordered passes."""
import copy
import ctypes
from threading import get_ident
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from test_native_version_memory import request


def test_observed_reduce_matches_legacy_and_counts_duplicate_inputs(tmp_path):
    data=request(tmp_path,3,20)
    data['receipts'].insert(1,copy.deepcopy(data['receipts'][0]))
    before=copy.deepcopy(data)
    expected=native_unit.reduce(dict(data,execution_slots=1))
    events=[];threads=set()
    def observe(value):
        events.append(value);threads.add(get_ident())
    actual=native_unit.reduce(dict(data,execution_slots=2),progress=observe)
    assert actual==expected
    assert data==before
    assert actual['unit_count']==3
    assert len(threads)<=2  # Native invocation, then calling-thread result decode.
    assert events[0]['phase']=='receipt_validation'
    assert events[0]['verified_units']==events[0]['reduced_units']==0
    units=len(data['receipts']);total=sum(row['bytes'] for row in data['receipts'])
    assert {row['total_units'] for row in events}=={units}
    assert {row['checkpoint_bytes'] for row in events}=={total}
    assert [row['verified_units'] for row in events]==sorted(row['verified_units'] for row in events)
    assert [row['reduced_units'] for row in events]==sorted(row['reduced_units'] for row in events)
    assert all(row['verified_units']==units for row in events if row['phase']!='receipt_validation')
    assert all(row['reduced_units']==0 for row in events if row['phase']=='receipt_validation')
    final=events[-1]
    assert final['verified_units']==final['reduced_units']==units
    assert final['verified_checkpoint_bytes']==total
    phases=[row['phase'] for row in events]
    assert phases.index('unit_reduction')<phases.index('global_reduction')<phases.index('output_encoding')
    assert 'native_completed' in phases
    business_phases=('business_inventory','business_row_merge','business_contracts',
        'business_statistics','business_pairing','business_grouping','business_history')
    assert all(phase in phases for phase in business_phases)
    assert [phases.index(phase) for phase in business_phases]==sorted(phases.index(phase) for phase in business_phases)
    explanation_phases=('explanation_common','explanation_work','explanation_merge')
    assert all(phase in phases for phase in explanation_phases)
    assert [phases.index(phase) for phase in explanation_phases]==sorted(phases.index(phase) for phase in explanation_phases)
    assert phases[-1]=='result_decoding'


def test_failed_receipt_is_not_counted_or_reported_as_reduced(tmp_path):
    data=request(tmp_path,3,10)
    data['receipts'][1]['sha256']='0'*64
    events=[]
    with pytest.raises(native_unit.NativeUnitRejected,match='integrity check failed'):
        native_unit.reduce(dict(data,execution_slots=2),progress=events.append)
    assert max(row['verified_units'] for row in events)==1
    assert all(row['reduced_units']==0 for row in events)
    assert {row['phase'] for row in events}=={'receipt_validation'}
    assert events[-1]['verified_checkpoint_bytes']==data['receipts'][0]['bytes']


@pytest.mark.parametrize('failed_phase',['receipt_validation','output_encoding','native_completed','result_decoding'])
def test_observer_failure_cancels_joins_and_raises_original_error(tmp_path,failed_phase):
    data=request(tmp_path,4,30)
    events=[]
    class ObserverError(RuntimeError):pass
    def observe(value):
        events.append(value)
        if value['phase']==failed_phase:raise ObserverError('observer failed')
    with pytest.raises(ObserverError,match='observer failed'):
        native_unit.reduce(dict(data,execution_slots=2),progress=observe)
    assert events
    # No detached native callback survives the exception; recovery remains valid.
    frozen=copy.deepcopy(events)
    assert native_unit.reduce(data)['unit_count']==4
    assert events==frozen


def test_precancel_never_calls_observer(tmp_path):
    events=[]
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.reduce(request(tmp_path,1,1),cancelled=lambda:True,progress=events.append)
    assert events==[]


def test_phase_heartbeat_preserves_actual_counters_and_logs_phase_time(caplog):
    from perfsage.vnext.phase_progress import PhaseProgress
    with PhaseProgress('native_reduce',heartbeat_seconds=100) as progress:
        progress.observe(dict(phase='receipt_validation',verified_units=2,reduced_units=0,total_units=4))
        progress._emit('running')
        assert progress.payload['verified_units']==2
        progress.observe(dict(phase='unit_reduction',verified_units=4,reduced_units=1,total_units=4))
    messages=[record.getMessage() for record in caplog.records]
    assert any('status=phase_completed phase=receipt_validation phase_elapsed_s=' in row for row in messages)
    assert any('phase=unit_reduction' in row and 'verified_units=4' in row and 'reduced_units=1' in row for row in messages)
    assert 'status=completed' in messages[-1]


@pytest.mark.parametrize('failed_phase',['receipt_validation','native_completed','result_decoding'])
def test_ctypes_callback_exception_is_not_swallowed_and_result_is_freed(monkeypatch,failed_phase):
    # Binding ownership/exception test. This deliberately does not substitute
    # for the real native API tests above.
    class Function:
        def __init__(self,call):self.call=call
        def __call__(self,*args):return self.call(*args)
    allocation=ctypes.create_string_buffer(b'{"status":"succeeded"}')
    freed=[];native_exited=[]
    def observed_call(encoded,size,flag,result,callback,context):
        callback(context,b'receipt_validation',0,0,1,0,10)
        pointer=ctypes.cast(result,ctypes.POINTER(native_unit._Result))
        pointer.contents.data=ctypes.addressof(allocation)
        pointer.contents.size=len(allocation.value)
        pointer.contents.owner=17
        callback(context,b'native_completed',1,1,1,10,10)
        native_exited.append(True)
        return 0
    library=SimpleNamespace(perfsage_reduce_analysis_units=Function(lambda *args:0),
        perfsage_reduce_analysis_units_observed=Function(observed_call),
        perfsage_analysis_unit_result_free=Function(freed.append))
    monkeypatch.setattr(native_unit,'available_library',lambda:library)
    class ObserverError(RuntimeError):pass
    def broken(value):
        if value['phase']==failed_phase:raise ObserverError('original observer exception')
    with pytest.raises(ObserverError,match='original observer exception'):
        native_unit.reduce({},progress=broken)
    assert native_exited==[True]
    assert freed==[17]


def test_missing_observer_extension_is_explicit_not_silent_fallback(monkeypatch):
    class Function:
        def __call__(self,*args):raise AssertionError('must not call legacy as fallback')
    library=SimpleNamespace(perfsage_reduce_analysis_units=Function(),
        perfsage_analysis_unit_result_free=Function())
    monkeypatch.setattr(native_unit,'available_library',lambda:library)
    with pytest.raises(native_unit.NativeUnitUnavailable,match='进度入口'):
        native_unit.reduce({},progress=lambda value:None)
