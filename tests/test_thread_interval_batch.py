"""Thread interval batching, bounded concurrency and exact-window cache reuse."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import BoundedSemaphore
from types import SimpleNamespace

import pytest

from perfsage.analysis_fact_access import PreferredFactProvider
from perfsage.analysis_state import AnalysisState
from perfsage.case_analysis_batch import LimitedProvider
from perfsage.provider_v2 import ProviderSession
from perfsage.provider_v2_bridge import ProviderV2Bridge
from perfsage.thread_work_followup import inspect_thread_work
from perfsage.trace_fact_cache import TraceFactCache
from test_provider_trace_parallel import ControlledProvider, ObservedGate, query


def interval(tid=1, start=100, end=200):
    return dict(thread_id=tid,start_time_us=start,end_time_us=end)


def request(trace='a', *, side='target', tid=1, start=100, end=200):
    return dict(side=side,trace_id=trace,**interval(tid,start,end))


def payload(trace, item):
    return dict(trace_id=trace,**item,function_trees=[dict(function_name='work-'+str(item['thread_id']),
        start_time_us=item['start_time_us'],duration_us=item['end_time_us']-item['start_time_us'],children=[])])


class BatchProvider:
    def __init__(self):
        self.calls=[]
        self.fail=False

    def extract_thread_interval_facts_batch(self, *, side, trace_id, intervals):
        self.calls.append(dict(side=side,trace_id=trace_id,intervals=deepcopy(intervals)))
        if self.fail:
            raise RuntimeError('offline')
        return [payload(trace_id,item) for item in reversed(intervals)]


def cached(provider, tmp_path):
    return ProviderSession(provider,trace_fact_cache=TraceFactCache(tmp_path,
        {side:dict(test_version='v1',test_date='2026-09-22') for side in ('target','baseline')}))


def test_thread_wakeup_tree_example_and_startup_preservation():
    import json
    from pathlib import Path
    from perfsage.startup_provider import convert
    value=json.loads((Path(__file__).resolve().parents[1]/'examples/provider_thread_interval_facts_example.json').read_text(encoding='utf-8'))
    window={k:value[k] for k in ('thread_id','start_time_us','end_time_us')}
    checked=ProviderSession._validate_thread(value,value['trace_id'],window)
    assert checked['wakeup_trees'][0]['children'][0]['children'][0]['thread_id']==789
    facts=convert(checked,dict(process_id=123,application_name='app',start_us=1000000,first_frame_us=1100000,complete_us=1100000))
    assert facts['wakeup_trees']==value['wakeup_trees']
    assert facts['states']==[] # cumulative statistics never become fabricated switches


@pytest.mark.parametrize('fault',['empty','null','thread','range','child_range'])
def test_thread_wakeup_invalid_structure_rejected(fault):
    value=payload('a',interval())
    root=dict(thread_id=1,thread_name='main',start_time_us=100,end_time_us=200,children=[])
    value['wakeup_trees']=[root]
    if fault=='empty':value['wakeup_trees']=[]
    elif fault=='null':value['wakeup_trees']=None
    elif fault=='thread':root['thread_id']=9
    elif fault=='range':root['end_time_us']=210
    else:root['children']=[dict(thread_id=2,thread_name='worker',start_time_us=190,blocked_duration_us=20,children=[])]
    with pytest.raises(ValueError):ProviderSession._validate_thread(value,'a',interval())


def test_thread_wakeup_missing_warns_empty_children_is_valid(caplog):
    value=payload('a',interval())
    ProviderSession._validate_thread(value,'a',interval())
    assert 'WAKEUP_TREES_MISSING' in caplog.text
    caplog.clear()
    value['wakeup_trees']=[dict(thread_id=1,thread_name='main',start_time_us=100,end_time_us=200,children=[])]
    assert ProviderSession._validate_thread(value,'a',interval())['wakeup_trees'][0]['children']==[]
    assert 'WAKEUP_TREES_MISSING' not in caplog.text


def test_same_trace_deduplicated_without_merging_overlapping_intervals():
    provider=BatchProvider()
    session=ProviderSession(provider)
    items=[interval(),interval(2),interval(start=150,end=250),interval()]
    results=session.extract_threads(side='target',trace_id='a',intervals=items)
    assert provider.calls==[dict(side='target',trace_id='a',intervals=items[:3])]
    assert all(result['error'] is None for result in results)
    assert [result['payload'] for result in results]==[payload('a',item) for item in items]
    results[0]['payload']['function_trees'].clear()
    assert results[-1]['payload']['function_trees']
    assert session.extract_thread(**request())==payload('a',items[0])
    assert len(provider.calls)==1


def test_batch_and_single_share_disk_cache_across_runs_only_submit_new_intervals(tmp_path):
    provider=BatchProvider()
    cached(provider,tmp_path).extract_thread(**request())
    items=[interval(),interval(2)]
    results=cached(provider,tmp_path).extract_threads(side='target',trace_id='a',intervals=items)
    assert [r['payload'] for r in results]==[payload('a',item) for item in items]
    assert provider.calls[-1]['intervals']==[interval(2)]
    assert len(provider.calls)==2
    assert cached(object(),tmp_path).extract_thread(**request(tid=2))==payload('a',interval(2))
    cached(provider,tmp_path).extract_thread(**request(side='baseline'))
    assert len(provider.calls)==3


def test_batch_failure_retains_cached_success_no_automatic_single_retry(tmp_path):
    provider=BatchProvider()
    reader=cached(provider,tmp_path)
    reader.extract_thread(**request())
    provider.fail=True
    items=[interval(),interval(2)]
    results=reader.extract_threads(side='target',trace_id='a',intervals=items)
    assert results[0]['error'] is None and isinstance(results[1]['error'],RuntimeError)
    assert results[1]['payload'] is None
    assert len(provider.calls)==2
    provider.fail=False
    assert all(r['error'] is None for r in cached(provider,tmp_path).extract_threads(
        side='target',trace_id='a',intervals=items))
    assert provider.calls[-1]['intervals']==[interval(2)]
    assert len(list(tmp_path.rglob('thread-*.json')))==2


@pytest.mark.parametrize('fault',['missing','duplicate','trace','interval','not_list'])
def test_malformed_batch_is_not_cached_or_retried_as_singles(tmp_path,fault):
    provider=BatchProvider()
    original=provider.extract_thread_interval_facts_batch
    def broken(**args):
        rows=original(**args)
        if fault=='missing': return rows[:1]
        if fault=='duplicate': return [rows[0],rows[0]]
        if fault=='trace': rows[0]['trace_id']='wrong'
        if fault=='interval': rows[0]['end_time_us']+=1
        if fault=='not_list': return {}
        return rows
    provider.extract_thread_interval_facts_batch=broken
    reader=cached(provider,tmp_path)
    results=reader.extract_threads(side='target',trace_id='a',intervals=[interval(),interval(2)])
    assert all(isinstance(row['error'],ValueError) for row in results)
    assert not list(tmp_path.rglob('thread-*.json'))
    assert len(provider.calls)==1
    provider.extract_thread_interval_facts_batch=original
    assert all(row['error'] is None for row in reader.extract_threads(
        side='target',trace_id='a',intervals=[interval(),interval(2)]))
    assert len(provider.calls)==2


def test_legacy_single_interface_keeps_each_interval_and_isolates_failures():
    calls=[]
    class Legacy:
        def extract_thread_interval_facts(self, **args):
            calls.append(args)
            if args['thread_id']==2: raise RuntimeError('unavailable')
            return payload(args['trace_id'],{k:args[k] for k in interval()})
    reader=ProviderSession(Legacy())
    results=reader.extract_threads(side='target',trace_id='a',intervals=[interval(),interval(2),interval(3),interval()])
    assert [row['error'] is None for row in results]==[True,False,True,True]
    assert [row['thread_id'] for row in calls]==[1,2,3]


class ControlledBatchProvider(ControlledProvider):
    def extract_thread_interval_facts_batch(self, *, side, trace_id, intervals):
        self._enter(('thread_batch',side,trace_id,deepcopy(intervals)))
        try:
            if trace_id in self.failures:
                raise RuntimeError('offline')
            return [payload(trace_id,item) for item in reversed(intervals)]
        finally:
            self._leave()


def test_different_traces_parallel_same_trace_batched_and_output_order_retained():
    provider=ControlledBatchProvider()
    bridge=ProviderV2Bridge(ProviderSession(provider),trace_workers=2)
    requests=[request('a'),request('b'),request('a',tid=2),request('a',side='baseline'),request('a')]
    with ThreadPoolExecutor(max_workers=1) as runner:
        future=runner.submit(bridge.extract_threads,requests)
        try:
            assert provider.concurrent.wait(3)
            assert provider.maximum==2
        finally:
            provider.release.set()
        results=future.result(timeout=5)
    assert all(row['error'] is None for row in results)
    assert [row['payload'] for row in results]==[payload(r['trace_id'],{k:r[k] for k in interval()}) for r in requests]
    assert len(provider.calls)==3
    assert next(c[3] for c in provider.calls if c[1:3]==('target','a'))==[interval(),interval(2)]


def test_thread_batches_share_global_gate_with_frame_extraction():
    provider=ControlledBatchProvider(expected_active=1)
    gate=ObservedGate(1,2)
    bridge=ProviderV2Bridge(ProviderSession(provider),trace_workers=2,query_gate=gate)
    with ThreadPoolExecutor(max_workers=2) as runner:
        frames=runner.submit(bridge.query_batch,[query('f','frame-trace')])
        assert provider.concurrent.wait(3)
        threads=runner.submit(bridge.extract_threads,[request('a'),request('a',tid=2)])
        try:
            assert gate.all_attempted.wait(3)
            assert provider.maximum==1
        finally:
            provider.release.set()
        assert frames.result(timeout=5)[0].status=='available'
        assert all(row['error'] is None for row in threads.result(timeout=5))
    assert provider.maximum==1


def test_failed_trace_does_not_stop_other_trace_batches():
    provider=ControlledBatchProvider(blocked=False)
    provider.failures={'bad'}
    bridge=ProviderV2Bridge(ProviderSession(provider),trace_workers=2)
    requests=[request('bad'),request('good')]
    result=bridge.extract_threads(requests)
    assert isinstance(result[0]['error'],RuntimeError) and result[1]['error'] is None
    provider.failures.clear()
    assert all(row['error'] is None for row in bridge.extract_threads(requests))
    assert sum(call[2]=='good' for call in provider.calls)==1


def test_analysis_collects_all_findings_before_batch_and_uses_wrappers_and_cache(tmp_path):
    source=BatchProvider()
    bridge=ProviderV2Bridge(cached(source,tmp_path/'raw'),trace_workers=2)
    reader=SimpleNamespace(trace_provider=PreferredFactProvider(LimitedProvider(bridge,BoundedSemaphore(2))),
                           state=AnalysisState(tmp_path/'analysis.db','case'))
    def member(frame,tid):
        return dict(frame_key=frame,wait_explanation={'code':'dependency_running_load'},wait_change={'target':{
            'node_profiles':[dict(thread_name='worker-'+str(tid),**interval(tid))]}})
    findings=[dict(evidence=[member('a1',1)]),dict(evidence=[member('a2',2),member('b1',3),member('a1',1)])]
    data={'target_by_key':{k:{'trace_path_id':trace} for k,trace in [('a1','a'),('a2','a'),('b1','b')]}}
    expected=deepcopy(findings)
    result=inspect_thread_work(findings,reader,data)
    assert len(source.calls)==2
    assert next(call['intervals'] for call in source.calls if call['trace_id']=='a')==[interval(),interval(2)]
    # Wall-clock-only fixtures retain observations but cannot justify CPU-work advice.
    assert all('action' not in finding for finding in result)
    assert result[0]['thread_work_evidence'][0]['functions'][0]['function_name']=='work-1'
    assert result[1]['thread_work_evidence'][0]['functions'][0]['function_name']=='work-2'
    assert len(result[1]['thread_work_evidence'])==3
    assert inspect_thread_work(expected,reader,data)==result
    assert len(source.calls)==2
