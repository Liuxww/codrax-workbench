"""Ready compute may bypass downloads without stranding ordered follow-ups."""
from threading import Event, Lock, enumerate as threads
from contextlib import contextmanager, nullcontext

import pytest

from perfsage import native_unit
from perfsage.vnext.case_scheduler import prepared_batches
from perfsage.vnext import native_tools
from test_case_scheduler import jobs


def test_native_owner_enables_bypass_with_publication_callbacks(tmp_path, monkeypatch):
    from threading import Timer
    from perfsage.vnext import native_execution as execution
    from test_native_execution_n01 import _job, _outcome
    head_ready = Event()
    bypassed, retired = [], []
    planned = []
    for ordinal in range(2):
        job = _job()
        job['request']['unit_identity'] = 'unit-' + str(ordinal)
        planned.append(job)

    class Lifecycle:
        residency_limit = None
        stop = Event()

        @contextmanager
        def prefetch(self, *args):
            yield self

        def ready(self, job):
            return job is planned[1] or head_ready.is_set()

        def release(self, job):
            retired.append(job['request']['unit_identity'])

    def execute(request, **kwargs):
        if request['unit_identity'] == 'unit-1':
            bypassed.append(not head_ready.is_set())
            head_ready.set()
        return _outcome(request)

    monkeypatch.setattr(native_unit, 'execute', execute)
    monkeypatch.setattr(execution, 'prepare_sources', lambda *args, **kwargs: ([{'source_id': 's', 'path': 'prepared'}], []))
    monkeypatch.setattr(execution, 'release_sources', lambda *args: None)
    # A broken bypass must fail boundedly, rather than hang the test suite.
    watchdog = Timer(5, head_ready.set)
    watchdog.start()
    try:
        result = execution._execute_jobs(tmp_path, planned, {'budgets': {'max_trace_bytes': 1024}},
            2, nullcontext, lambda: False, resume=False, lifecycle=Lifecycle(), on_unit=lambda *args: None)
    finally:
        head_ready.set()
        watchdog.cancel()
        watchdog.join()
    assert bypassed == [True]
    assert [ref['unit_identity'] for ref in result] == ['unit-0', 'unit-1']
    assert sorted(retired) == ['unit-0', 'unit-1']


def tool_session(directory, monkeypatch, stopped, reserved):
    def native(action, outcome, cancelled, **fields):
        unit = outcome['unit_identity']
        if action == 'prepare':
            return dict(unit_identity=unit)
        if action == 'reserve':
            assert fields['state'].get('spent', 0) == len(reserved)
            reserved.append(int(unit))
            return dict(state={'spent': len(reserved)}, reservation={'unit_identity': unit})
        if action == 'materialize':
            return dict(plan_identity=unit, codrax=[], io={'records': []})
        assert action == 'apply'
        return outcome
    monkeypatch.setattr(native_tools, '_native', native)
    return native_tools.ToolSession(directory, codrax={}, io_conversion={}, cancelled=stopped.is_set)


def test_ready_successors_compute_before_slow_head_but_tool_grants_stay_ordered(tmp_path, monkeypatch):
    head_ready, successors = Event(), Event()
    stopped = Event()
    reserved, started, released, retired = [], [], [], []
    lock = Lock()
    session = tool_session(tmp_path, monkeypatch, stopped, reserved)

    def prepare(job, slots, done):
        with lock:
            started.append(job['id'])
            if len(started) == 2:
                successors.set()
        done()
        return int(session.run(job['id'], {'unit_identity': str(job['id'])}, [])['unit_identity'])

    with prepared_batches(jobs(9, 1), 3, prepare, released.append, lambda: None,
                          ready=lambda job: job['id'] != 0 or head_ready.is_set(),
                          ordered=False, ready_bypass=True, ordered_followup=True,
                          completion_slots=1, deferred_completion=True,
                          retire=lambda job: retired.append(job['id'])) as batches:
        assert successors.wait(5), 'ready successors were blocked by the download head'
        with lock:
            assert set(started) == {1, 2}
        assert reserved == [], 'tool grants bypassed their input predecessor'
        head_ready.set()
        results = [result for _, result in batches]
    assert sorted(results) == sorted(released) == sorted(retired) == list(range(9))
    assert reserved == list(range(9))
    assert not any(t.name.startswith('case-prepare') for t in threads())


def test_bypass_retains_raw_input_capacity_for_missing_head(tmp_path, monkeypatch):
    head_ready, successor, overflow, stopped = Event(), Event(), Event(), Event()
    reserved, released = [], []
    session = tool_session(tmp_path, monkeypatch, stopped, reserved)
    planned = jobs(4, 1)
    for job in planned:
        job['batch']['sources'] = [dict(acquisition_ref=str(job['id']), size_bytes=6 if job['id'] == 0 else 2)]

    def prepare(job, slots, done):
        if job['id'] == 1:
            successor.set()
        if job['id'] == 2:
            overflow.set()
        done()
        return int(session.run(job['id'], {'unit_identity': str(job['id'])}, [])['unit_identity'])

    with prepared_batches(planned, 3, prepare, released.append, lambda: None,
                          byte_capacity=8, max_job_slots=1, completion_slots=1,
                          deferred_completion=True, ordered=False, ordered_followup=True,
                          ready=lambda job: job['id'] != 0 or head_ready.is_set()) as batches:
        assert successor.wait(5)
        assert not overflow.wait(.1), 'successors consumed the missing head input allowance'
        head_ready.set()
        assert sorted(result for _, result in batches) == list(range(4))
    assert reserved == list(range(4))


@pytest.mark.parametrize('failure', ['cancel', 'successor_error', 'head_error'])
def test_waiting_tools_abort_and_drain_on_bypass_failure(tmp_path, monkeypatch, failure):
    head_ready, blocked, stopped = Event(), Event(), Event()
    reserved, retired = [], []
    session = tool_session(tmp_path, monkeypatch, stopped, reserved)
    primary = ValueError('source preparation failed')

    def check():
        if stopped.is_set():
            raise native_unit.NativeUnitCancelled('cancel bypass')

    def prepare(job, slots, done):
        done()
        if job['id'] == 1:
            blocked.set()
        if failure == 'successor_error' and job['id'] == 2:
            assert blocked.wait(5)
            raise primary
        if failure == 'head_error' and job['id'] == 0:
            raise primary
        return session.run(job['id'], {'unit_identity': str(job['id'])}, [])

    expected = native_unit.NativeUnitCancelled if failure == 'cancel' else ValueError
    with pytest.raises(expected) as caught:
        with prepared_batches(jobs(4, 1), 3, prepare, lambda _: None, check,
                              max_job_slots=1, completion_slots=1, deferred_completion=True,
                              ordered=False, ordered_followup=True,
                              ready=lambda job: job['id'] != 0 or head_ready.is_set(),
                              retire=lambda job: retired.append(job['id'])) as batches:
            assert blocked.wait(5)
            if failure == 'cancel':
                stopped.set()
            elif failure == 'head_error':
                head_ready.set()
            # Match the production owner: publish abort before scheduler drain,
            # so successors leave their ordered tool wait on any real failure.
            try:
                list(batches)
            finally:
                stopped.set()
    if failure != 'cancel':
        assert caught.value is primary
    assert 1 in retired and reserved == []
    assert not any(t.name.startswith('case-prepare') for t in threads())
