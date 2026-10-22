"""Admission policy for two logical queues sharing one worker budget.

No running engine is resized or interrupted. Unknown input counts use the bulk
queue so incomplete discovery cannot consume the interactive reserve.
"""
from .worker_capacity import analysis_trace_count


def classify(store,request,workers):
    count=analysis_trace_count(store,request)
    return ('bulk' if count is None or count>=2*workers else 'small'),count


def available(lane,workers,used):
    if workers==1:return max(0,1-sum(used.values()))
    # Reserve 10% (rounded up) for arriving small jobs, and at least one for bulk.
    limit=workers-max(1,(workers+9)//10) if lane=='bulk' else workers-1
    return max(0,limit-used.get(lane,0))
