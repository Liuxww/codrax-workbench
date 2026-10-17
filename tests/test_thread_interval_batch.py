"""Thread interval batching, bounded concurrency and exact-window cache reuse."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import BoundedSemaphore
from types import SimpleNamespace

import pytest

from perfsage.analysis_state import AnalysisState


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










