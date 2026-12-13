import logging
from contextlib import contextmanager, nullcontext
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


def test_pool_grants_wait_and_tail_split_live_permits_without_counting_callbacks(caplog):
    now=[0.]
    jobs=[dict(request=dict(unit_identity=u,manifest=dict(sources=[]))) for u in ('a','b')]
    timing=ExecutionTiming('run',8,jobs=jobs,clock=lambda:now[0])
    @contextmanager
    def delayed():
        now[0]+=2.
        yield 2
    with timing:
        timing.start_unit(jobs[0])
        with timing.compute(delayed(),4):
            now[0]=3.
            timing.start_unit(jobs[1])
            with pytest.raises(ValueError),timing.compute(nullcontext(1),1):
                now[0]=5.
                raise ValueError('failed unit')
            timing.finish_unit(jobs[1],failed=True)
            now[0]=6.
        with timing.phase('checkpoint_callback','a',4,1):now[0]=8.
        timing.finish_unit(jobs[0])
    assert timing.granted==0
    assert 'peak_granted=3 granted_slot_s=10.000000 wait_slot_s=8.000000 max_wait_s=2.000000' in caplog.text
    assert 'tail_s=5.000000 tail_slot_s=8.000000' in caplog.text


def test_cancelled_pool_wait_never_counts_as_a_grant(caplog):
    @contextmanager
    def cancelled():
        raise InterruptedError()
        yield
    with pytest.raises(InterruptedError),ExecutionTiming('run',4) as timing:
        with timing.compute(cancelled(),2):pytest.fail('cancelled')
    assert 'peak_granted=0 granted_slot_s=0.000000' in caplog.text
    assert 'stage=analysis_progress status=failed' in caplog.text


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
