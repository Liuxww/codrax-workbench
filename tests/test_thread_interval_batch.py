"""Thread interval batching, bounded concurrency and exact-window cache reuse."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import BoundedSemaphore
from types import SimpleNamespace

import pytest

from perfsage.analysis_state import AnalysisState
from perfsage.provider_v2 import ProviderSession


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


