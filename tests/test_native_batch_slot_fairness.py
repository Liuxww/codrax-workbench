"""Bulk native admission must spend its lease on runnable independent units."""
from contextlib import nullcontext
from threading import Event, Lock

import pytest

from perfsage import native_unit
from perfsage.vnext import native_execution as execution
from test_native_execution_n01 import _job, _outcome


@pytest.mark.parametrize('workers,count', [(32, 40), (8, 20)])
@pytest.mark.parametrize('tools_enabled', [False, True])
def test_bulk_admits_full_lease_before_any_multisource_unit_finishes(tmp_path, monkeypatch, workers, count, tools_enabled):
    full = Event()
    lock = Lock()
    allocations = {}
    released = []
    admissions = []
    jobs = []
    for index in range(count):
        job = _job()
        job['request']['unit_identity'] = 'unit-%03d' % index
        job['request']['manifest']['sources'] *= 4
        jobs.append(job)

    def execute(request, **kwargs):
        with lock:
            allocations[request['unit_identity']] = request['execution_slots']
            if len(allocations) >= workers:
                full.set()
        assert full.wait(3), 'source-count reservations blocked independent native units'
        return _outcome(request)

    monkeypatch.setattr(native_unit, 'execute', execute)
    monkeypatch.setattr(execution, 'prepare_sources', lambda *args, **kwargs: ([], []))
    monkeypatch.setattr(execution, 'release_sources', lambda run, value, lifecycle: released.append(value['unit_id']))
    config = {'budgets': {'max_trace_bytes': 1024}, 'codrax': {'enabled': tools_enabled}}
    if tools_enabled:
        from perfsage.vnext import native_tools

        def native_tools_call(action, outcome, cancelled, **fields):
            if action == 'apply':
                return outcome
            if action == 'prepare':return {'unit_identity': outcome['unit_identity']}
            if action == 'materialize':return dict(
                plan_identity=outcome['unit_identity'], codrax=[], io={'records': []})
            # Exercise the real ordered ToolSession and journal, with a small
            # deterministic stand-in for the native budget reservation rule.
            assert fields['state'].get('reserved', 0) == len(admissions)
            admissions.append(outcome['unit_identity'])
            assert action == 'reserve'
            return dict(state={'reserved': len(admissions)}, reservation={'unit_identity': outcome['unit_identity']})

        monkeypatch.setattr(native_tools, '_native', native_tools_call)
    result = execution._execute_jobs(tmp_path, jobs, config,
                                     workers, nullcontext, lambda: False, resume=False)
    expected = [job['request']['unit_identity'] for job in jobs]
    assert [ref['unit_identity'] for ref in result] == expected
    assert released == expected
    assert allocations == dict.fromkeys(expected, 1)
    assert admissions == (expected if tools_enabled else [])


@pytest.mark.parametrize('count,expected', [(1, 4), (2, 4), (8, 4), (16, 2), (32, 1)])
def test_small_batch_retains_bounded_inner_parallelism(tmp_path, monkeypatch, count, expected):
    allocations = []
    jobs = []
    for index in range(count):
        job = _job()
        job['request']['unit_identity'] = 'unit-%03d' % index
        job['request']['manifest']['sources'] *= 4
        jobs.append(job)

    def execute(request, **kwargs):
        allocations.append(request['execution_slots'])
        return _outcome(request)

    monkeypatch.setattr(native_unit, 'execute', execute)
    monkeypatch.setattr(execution, 'prepare_sources', lambda *args, **kwargs: ([], []))
    monkeypatch.setattr(execution, 'release_sources', lambda *args: None)
    execution._execute_jobs(tmp_path, jobs, {'budgets': {'max_trace_bytes': 1024}},
                            32, nullcontext, lambda: False, resume=False)
    assert allocations == [expected] * count


@pytest.mark.parametrize('count', [4, 8])
def test_real_native_one_slot_preserves_multisource_business_result(tmp_path, count):
    from copy import deepcopy
    from test_native_source_residency import request, business_result

    value = request(tmp_path, count=count, workers=4)
    before = deepcopy(value)
    wide = native_unit.execute(value)
    narrow = native_unit.execute(dict(value, execution_slots=1))
    assert value == before
    assert business_result(wide) == business_result(narrow)
    assert wide['analysis']['findings']
