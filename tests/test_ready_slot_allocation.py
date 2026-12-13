"""Share the live compute lease among ready sources without resizing a unit."""
from threading import Barrier, Event, Lock

import pytest

from perfsage.vnext.case_scheduler import prepared_batches
from test_case_scheduler import jobs


def allocation(widths, capacity, initially_ready, expected):
    planned = jobs(len(widths))
    for job, width in zip(planned, widths):
        job['batch']['sources'] = [{}] * width
    release, full = Event(), Event()
    lock = Lock()
    granted, active, peak = {}, {}, [0]

    def prepare(job, slots, done):
        with lock:
            granted[job['id']] = slots
            active[job['id']] = slots
            total = sum(active.values())
            peak[0] = max(peak[0], total)
            assert total <= capacity
            if total == capacity:
                full.set()
        try:
            assert release.wait(5)
            return job['id']
        finally:
            with lock:
                active.pop(job['id'])
            done()

    minimum = lambda job: min(capacity, 4, max(1, (widths[job['id']] + 3) // 4))
    with prepared_batches(planned, capacity, prepare, lambda _: None, lambda: None,
        ordered=False, completion_slots=1, deferred_completion=True, ready_slots=True,
        ready=lambda job: job['id'] in initially_ready or release.is_set(),
        slot_limit=lambda job: min(capacity, widths[job['id']]), minimum_slots=minimum) as results:
        try:
            assert full.wait(5), granted
            with lock:
                assert granted == expected
        finally:
            release.set()
        assert sorted(value for _, value in results) == list(range(len(planned)))
    assert not active and peak[0] == capacity


def test_few_ready_units_share_spares_even_when_total_job_count_exceeds_capacity():
    allocation([20, 2] + [8] * 51, 16, {0, 1}, {0: 14, 1: 2})


def test_many_ready_units_keep_source_weighted_minimums_before_spares():
    allocation([8] * 53, 43, set(range(53)), {0: 3, **{i: 2 for i in range(1, 21)}})


@pytest.mark.parametrize('widths,capacity,expected', [
    ([20,20],8,{0:4,1:4}),
    ([12,8],6,{0:3,1:3}),
])
def test_head_becoming_ready_during_memory_check_keeps_candidate_grant(widths,capacity,expected):
    planned=jobs(2)
    for job,width in zip(planned,widths):job['batch']['sources']=[{}]*width
    head_ready=Event();both=Barrier(2,timeout=5);lock=Lock()
    granted={};released=[];retired=[]
    def can_admit():
        # The source download finishes after candidate selection, while the
        # real owner is sampling process-tree USS for memory admission.
        head_ready.set()
        return True
    def prepare(job,slots,done):
        with lock:granted[job['id']]=slots
        try:
            both.wait()
            return job['id']
        finally:done()
    with prepared_batches(planned,capacity,prepare,released.append,lambda:None,
        ordered=False,ordered_followup=True,ready_slots=True,completion_slots=1,deferred_completion=True,
        ready=lambda job:job['id']==1 or head_ready.is_set(),can_admit=can_admit,
        slot_limit=lambda job:min(capacity,widths[job['id']]),
        minimum_slots=lambda job:min(capacity,4,max(1,(widths[job['id']]+3)//4)),
        retire=lambda job:retired.append(job['id'])) as results:
        assert sorted(value for _,value in results)==[0,1]
    assert granted==expected and sum(granted.values())==capacity
    assert sorted(released)==sorted(retired)==[0,1]


@pytest.mark.parametrize('limit, expected', [(8, 4), (2, 2)])
def test_last_frame_unit_uses_returned_slots_only_on_new_completion_lease(limit, expected):
    planned = jobs(4, 4)
    started = Barrier(4, timeout=5)
    peers_released = Event()
    retired = []

    def prepare(job, slots, done):
        assert slots == 1
        started.wait()
        if job['id'] == 3:
            assert peers_released.wait(5)
            done()
            with done.reacquire() as final:
                assert final == expected
            with done.reacquire(maximum=1) as projection:
                assert projection == 1
        else:
            done()
        return job['id']

    def release(result):
        retired.append(result)
        if len(retired) == 3:
            peers_released.set()

    with prepared_batches(planned, 4, prepare, release, lambda: None, ordered=False,
                          ready_slots=True, share_pending=True, completion_slots=1,
                          deferred_completion=True, completion_slot_limit=limit) as results:
        assert sorted(value for _, value in results) == list(range(4))
    assert retired[-1] == 3


def test_two_remaining_frame_units_share_returned_slots_on_completion():
    started = Barrier(4, timeout=5)
    released = Event()
    ready = Barrier(2, timeout=5)
    held = Barrier(2, timeout=5)
    retired = []

    def prepare(job, slots, done):
        assert slots == 1
        started.wait()
        done()
        if job['id'] >= 2:
            assert released.wait(5)
            ready.wait()
            with done.reacquire() as final:
                assert final == 2
                held.wait()
            with done.reacquire(maximum=1) as projection:
                assert projection == 1
        return job['id']

    def release(result):
        retired.append(result)
        if len(retired) == 2:
            released.set()

    with prepared_batches(jobs(4, 4), 4, prepare, release, lambda: None, ordered=False,
                          ready_slots=True, share_pending=True, completion_slots=1,
                          deferred_completion=True, completion_slot_limit=8) as results:
        assert sorted(value for _, value in results) == list(range(4))
