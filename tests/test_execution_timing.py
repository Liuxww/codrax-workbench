import logging
import pytest
from perfsage.vnext.execution_timing import ExecutionTiming


def test_overlapping_native_calls_measure_reserved_slots_separately_from_units(caplog):
    now=[0.];timing=ExecutionTiming('run',24,clock=lambda:now[0])
    with caplog.at_level(logging.WARNING),timing:
        with timing.phase('native_execute','a',12,12):
            now[0]=1.
            with timing.phase('native_execute','b',12,12):now[0]=4.
            now[0]=5.
    row=timing.phases['native_execute']
    assert row['peak_units']==2 and row['peak_slots']==24
    assert row['active_units']==row['active_slots']==0
    assert row['completed']==2 and row['slot_s']==96.
    summary=next(item.message for item in caplog.records if 'stage=execution_occupancy' in item.message)
    assert 'allocated_workers=24' in summary and 'reserved_slot_s=96.000000' in summary
    assert 'cpu' not in summary


def test_failure_restores_occupancy_and_emits_summary(caplog):
    timing=ExecutionTiming('run',24)
    with caplog.at_level(logging.WARNING),pytest.raises(ValueError):
        with timing,timing.phase('checkpoint_write','a',1,1):raise ValueError('disk')
    assert timing.phases['checkpoint_write']['active_slots']==0
    assert timing.phases['checkpoint_write']['failed']==1
    assert any('stage=execution_occupancy' in item.message and 'failed=1' in item.message for item in caplog.records)


def test_unit_and_trace_totals_are_actual_completions_including_shared_sources(caplog):
    def job(unit,sources):
        return dict(request=dict(unit_identity=unit,manifest=dict(sources=[dict(source_id=value) for value in sources])))
    a,b,c=job('a',['shared','a']),job('b',['shared','b']),job('c',['failed'])
    with ExecutionTiming('run',4,jobs=[a,b,c]) as timing:
        timing.start_unit(b);timing.finish_unit(b)
        assert timing.completed_units==1 and timing.completed_traces==1
        timing.start_unit(a);timing.finish_unit(a)
        assert timing.completed_units==2 and timing.completed_traces==3
        timing.start_unit(c);timing.finish_unit(c,failed=True)
        assert timing.completed_units==2 and timing.completed_traces==3
    assert 'completed_units=2 total_units=3 completed_traces=3 total_traces=4 active_units=0 failed_units=1' in caplog.text
    assert 'stage_index=1 stage_total=3' in caplog.text
