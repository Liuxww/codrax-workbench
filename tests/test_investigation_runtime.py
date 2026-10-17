from copy import deepcopy

import pytest

from perfsage.vnext.investigation_runtime import InvestigationJob, InvestigationRuntime, window_input
from perfsage.analysis.paired_facts import _attach_pair_comparison
from test_paired_raw_investigation import finding


def observations():
    rows=[]
    for source in ('second','first'):
        target=finding('t',100_000_000,100_000_000)
        baseline=finding('b',5_000_000,5_000_000)
        target.update(source_id=source,observation_id=source+'-t',side='target')
        baseline.update(source_id=source+'-base',observation_id=source+'-b',side='baseline')
        _attach_pair_comparison(target,baseline)
        rows.append((target,baseline))
    return rows


def test_thread_root_and_pair_outputs_match_serial_in_input_order():
    pairs=observations()
    jobs=[InvestigationJob(target,{}, {}) for target,_ in pairs]
    original=deepcopy(pairs)
    with InvestigationRuntime(1) as serial:
        expected=list(serial.compute_many(jobs))
        expected_pairs=list(serial.pairs(pairs,{},{}))
    # Presentation payload must never reach calculation workers.
    for pair in pairs:
        for row in pair:
            for field in ('frame_trace','frame_trace_window','frame_timeline','continuation'):
                row['result'][field]=lambda:None
    with InvestigationRuntime(2) as parallel:
        assert list(parallel.pairs(pairs,{},{}))==expected_pairs
        assert list(parallel.compute_many(jobs))==expected
    for (target,_),(before,_) in zip(pairs,original):
        assert window_input(target)==before


def test_workers_borrow_facts_in_process_without_serialization(monkeypatch):
    from perfsage.vnext import investigation_runtime as module
    from concurrent.futures import ThreadPoolExecutor
    jobs=[InvestigationJob(target,{}, {}) for target,_ in observations()]
    objects={job.observation['source_id']:job.observation['result']['functions'] for job in jobs}
    def evaluate(payloads,cancel_path):
        return [observation['result']['functions'] is objects[observation['source_id']]
                for _,observation,_,_,_ in payloads]
    monkeypatch.setattr(module,'evaluate_source',evaluate)
    with InvestigationRuntime(2) as runtime:
        assert list(runtime.compute_many(jobs))==[True,True]
        assert isinstance(runtime.pool,ThreadPoolExecutor)


def test_invocations_isolate_descriptor_replacement_but_borrow_numeric_columns():
    from perfsage.analysis.trace_context import FunctionRows
    from perfsage.analysis.mechanism_kernel import MechanismFacts
    rows=FunctionRows([{'name':'function'}]);columns=object();rows._native_scope=columns
    first=MechanismFacts({'functions':rows});second=MechanismFacts({'functions':rows})
    assert first['functions'] is not rows and second['functions'] is not first['functions']
    assert first['functions'][0] is rows[0]
    assert first['functions']._native_scope is columns
    first['functions']._native_scope=object()
    assert second['functions']._native_scope is columns and rows._native_scope is columns


def test_transport_excludes_real_chart_fields_without_copying_or_mutating_facts():
    target=observations()[0][0]
    chart={'payload':'x'*(2*1024*1024)}
    timeline=[{'timestamp_ns':1}]
    target['result'].update(frame_trace_window=chart,frame_timeline=timeline)
    projected=window_input(target)
    assert 'frame_trace_window' not in projected['result']
    assert 'frame_timeline' not in projected['result']
    assert projected['result']['functions'] is target['result']['functions']
    assert projected['result']['resource_context'] is target['result']['resource_context']
    assert target['result']['frame_trace_window'] is chart
    assert target['result']['frame_timeline'] is timeline


def test_single_source_uses_parent_and_cancellation_is_checked():
    pairs=observations()
    calls=[]
    jobs=[InvestigationJob(pairs[0][0],{}, {},compute=lambda:calls.append(1) or 'value')]
    with InvestigationRuntime(16) as runtime:
        assert list(runtime.compute_many(jobs))==['value']
        assert runtime.pool is None
    def cancel():raise RuntimeError('cancelled')
    with InvestigationRuntime(2,check=cancel) as runtime:
        with pytest.raises(RuntimeError,match='cancelled'):
            list(runtime.compute_many(jobs))
    assert calls==[1]


def test_large_single_source_splits_bounded_payloads_and_preserves_results():
    target=observations()[0][0]
    jobs=[InvestigationJob(dict(target,observation_id='frame-'+str(i)),{}, {})
          for i in range(19)]
    with InvestigationRuntime(1) as runtime:
        expected=list(runtime.compute_many(jobs))
    with InvestigationRuntime(2) as runtime:
        assert list(runtime.compute_many(jobs))==expected
        assert runtime.pool is not None


def test_run_pool_is_reused_across_executions_and_capacity_is_restored():
    jobs=[InvestigationJob(target,{}, {}) for target,_ in observations()]
    with InvestigationRuntime(2) as runtime:
        with runtime.capacity(1):
            expected=list(runtime.compute_many(jobs))
            assert runtime.pool is None
        assert runtime._capacity==2
        assert list(runtime.compute_many(jobs))==expected
        pool=runtime.pool
        assert list(runtime.compute_many(jobs))==expected
        assert runtime.pool is pool
        with pytest.raises(ValueError):
            with runtime.capacity(1): raise ValueError('failed execution')
        assert runtime._capacity==2


def test_concurrent_borrowers_keep_independent_capacity_on_one_shared_pool():
    """Case executions borrow one run-owned pool; slots stay per execution."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    with ThreadPoolExecutor(max_workers=2,thread_name_prefix='shared-roots') as shared:
        runtime=InvestigationRuntime(4,executor=shared)
        assert runtime.pool is shared
        first_entered=Event();second_holding=Event();first_read=Event();observed=[]
        def first():
            with runtime.capacity(1):
                first_entered.set()
                assert second_holding.wait(timeout=10)
                observed.append((1,runtime._capacity))
                first_read.set()
        def second():
            assert first_entered.wait(timeout=10)
            with runtime.capacity(2):
                second_holding.set()
                assert first_read.wait(timeout=10)
                observed.append((2,runtime._capacity))
        with ThreadPoolExecutor(max_workers=2) as callers:
            for future in (callers.submit(first),callers.submit(second)):
                future.result(timeout=10)
        # Both borrowers hold slots at once, so a shared instance value would
        # make each observe the other borrower's slots instead of its own.
        assert sorted(observed)==[(1,1),(2,2)]
        assert runtime._capacity==4


def test_concurrent_first_use_claims_one_pool(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from perfsage.vnext import investigation_runtime as module
    jobs=[InvestigationJob(target,{}, {}) for target,_ in observations()]
    monkeypatch.setattr(module,'evaluate_source',lambda payloads,cancel_path:[True for _ in payloads])
    created=[];real=module.ThreadPoolExecutor
    def counting(*args,**kwargs):
        pool=real(*args,**kwargs);created.append(pool);return pool
    monkeypatch.setattr(module,'ThreadPoolExecutor',counting)
    runtime=InvestigationRuntime(2);barrier=Barrier(2);used=[]
    def compute():
        barrier.wait(timeout=10)
        assert list(runtime.compute_many(jobs))==[True,True]
        used.append(runtime.pool)
    with ThreadPoolExecutor(max_workers=2) as callers:
        for future in [callers.submit(compute) for _ in range(2)]:
            future.result(timeout=10)
    assert len(created)==1
    assert runtime.pool is created[0] and all(row is created[0] for row in used)
    runtime.pool.shutdown(wait=True)


def test_absolute_only_root_is_computed_once_with_independent_validation(monkeypatch):
    from perfsage.analysis import pipeline
    target=observations()[0][0]
    target['comparison']={}
    absolute=dict(target,comparison={})
    expected=pipeline.analyze_observation(absolute,absolute,{}, {})[0]
    calls=[];original=pipeline.analyze_observation
    def record(*args,**kwargs):
        calls.append(1)
        return original(*args,**kwargs)
    monkeypatch.setattr(pipeline,'analyze_observation',record)
    result=pipeline.observation_hypotheses(target,{}, {})
    assert calls==[1]
    assert result['validation_hypotheses']==expected
    result['validation_hypotheses'][0]['status']='changed'
    assert result['hypotheses'][0]['status']!='changed'


def test_cached_roots_are_published_by_parent_and_hits_do_not_spawn(tmp_path):
    from perfsage.stage_cache_vnext import StageCache
    jobs=[InvestigationJob(target,{}, {}) for target,_ in observations()]
    cache_jobs=[({'observation':job.observation},job) for job in jobs]
    with InvestigationRuntime(2) as runtime:
        cache=StageCache(tmp_path/'roots.sqlite',compute_many=runtime.compute_many)
        first=cache.run_many('roots','unchanged',cache_jobs)
        assert runtime.pool is not None
    with InvestigationRuntime(2) as runtime:
        cache.compute_many=runtime.compute_many
        second=cache.run_many('roots','unchanged',cache_jobs)
        assert runtime.pool is None
    assert [row.value for row in first]==[row.value for row in second]
    assert all(row.cache_hit for row in second)


@pytest.mark.parametrize('count',[0,3])
def test_pair_adapter_rejects_wrong_cardinality(count):
    from perfsage.analysis.paired import attach_pair_investigations
    pairs=observations()
    with pytest.raises(ValueError,match='result count mismatch'):
        attach_pair_investigations([row for pair in pairs for row in pair],
                                  compute_pairs=lambda *args:iter([{}]*count))
