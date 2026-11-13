"""Bulk native admission must spend its lease on runnable independent units."""
from contextlib import nullcontext
from threading import Event, Lock

import pytest

from perfsage import native_unit
from perfsage.vnext import native_execution as execution
from test_native_execution_n01 import _job, _outcome


@pytest.mark.parametrize('workers,count,sources', [(32,40,4),(8,20,4),(43,53,8),(43,53,20)])
@pytest.mark.parametrize('tools_enabled', [False, True])
def test_bulk_admits_only_units_with_source_weighted_minimum(tmp_path, monkeypatch, workers, count, sources,tools_enabled):
    full = Event()
    lock = Lock()
    allocations = {}
    released = []
    admissions = []
    jobs = []
    minimum=min(workers,4,(sources+3)//4)
    concurrent_units=workers//minimum
    for index in range(count):
        job = _job()
        job['request']['unit_identity'] = 'unit-%03d' % index
        job['request']['manifest']['sources'] *= sources
        jobs.append(job)

    def execute(request, **kwargs):
        with lock:
            allocations[request['unit_identity']] = request['execution_slots']
            if len(allocations) >= concurrent_units:
                full.set()
        assert full.wait(3), 'units with sufficient reserved slots did not enter compute'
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
    assert sorted(released) == expected  # Independent completed units retire first.
    assert allocations == dict.fromkeys(expected, minimum)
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


@pytest.mark.parametrize('workers,count,expected', [
    (31,8,[4]*7+[3]), (32,31,[2]+[1]*30), (31,16,[2]*15+[1]),
    (7,2,[4,3]), (1,1,[1]), (5,2,[1,4]),
])
def test_remainder_slots_fill_lease_without_blocking_independent_units(tmp_path,monkeypatch,workers,count,expected):
    full=Event();lock=Lock();allocations={};active=0;peak=0
    jobs=[]
    for index in range(count):
        job=_job();job['request']['unit_identity']='unit-%03d'%index
        job['request']['manifest']['sources']*=1 if expected[index]==1 and workers==5 else 4
        jobs.append(job)
    def execute(request,**kwargs):
        nonlocal active,peak
        unit=request['unit_identity'];slots=request['execution_slots']
        with lock:
            allocations[unit]=slots;active+=slots;peak=max(peak,active)
            if len(allocations)==count:full.set()
        try:
            assert full.wait(3),'rounded slot limits stranded the lease or blocked independent units'
            return _outcome(request)
        finally:
            with lock:active-=slots
    monkeypatch.setattr(native_unit,'execute',execute)
    monkeypatch.setattr(execution,'prepare_sources',lambda *args,**kwargs:([],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *args:None)
    refs=execution._execute_jobs(tmp_path,jobs,{'budgets':{'max_trace_bytes':1024}},
        workers,nullcontext,lambda:False,resume=False)
    assert [allocations[job['request']['unit_identity']] for job in jobs]==expected
    assert peak==workers and active==0
    assert [ref['unit_identity'] for ref in refs]==[job['request']['unit_identity'] for job in jobs]


def test_real_native_three_and_four_slots_preserve_business_result(tmp_path):
    from test_native_source_residency import request,business_result
    value=request(tmp_path,count=6,workers=3)
    three=native_unit.execute(value)
    four=native_unit.execute(dict(value,execution_slots=4))
    assert business_result(three)==business_result(four)


@pytest.mark.parametrize('invalid',[True,0,-1,1.5])
def test_scheduler_rejects_invalid_per_job_slot_policy_before_compute(invalid):
    from perfsage.vnext.case_scheduler import prepared_batches
    with pytest.raises(ValueError,match='slot_limit'):
        with prepared_batches([_job()],31,lambda *args:pytest.fail('invalid lease executed'),
            lambda *args:None,lambda:None,max_job_slots=4,slot_limit=lambda job:invalid):pass
