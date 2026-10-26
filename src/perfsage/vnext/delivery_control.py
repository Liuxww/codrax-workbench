"""Execution cutoff only; committed units and native reduction retain authority."""
import json
import math
import logging
import os
from time import time,monotonic
from threading import Lock

LOG=logging.getLogger(__name__)


class DeliveryCutoffReached(RuntimeError):
    code='delivery_cutoff_reached'
    def __init__(self,message,*,reason='delivery_deadline'):
        super().__init__(message);self.reason=reason


def report_reserve_seconds(budget):
    """Reserve useful publication time even for short deployment deadlines."""
    return min(1800,budget/2,max(30,budget/10))


def delivery_policy():
    value=json.loads(os.environ.get('CODRAX_DELIVERY_POLICY','{}'))
    if not isinstance(value,dict):raise ValueError('invalid delivery deadline policy')
    if not value:return {}
    deadline=value.get('deadline');reserve=value.get('reserve_seconds')
    if (type(deadline) not in (int,float) or not math.isfinite(deadline) or
            type(reserve) not in (int,float) or not math.isfinite(reserve) or reserve<0):
        raise ValueError('invalid delivery deadline policy')
    return dict(deadline=deadline,reserve_seconds=reserve,cutoff=deadline-reserve)


def check_cutoff(policy):
    if policy and time()>=policy['cutoff']:
        raise DeliveryCutoffReached('analysis cutoff reached; finalizing committed units')


def computation_check(cancel_check,run,workers,policy):
    """Leave finalization headroom using the runtime's existing memory sampler."""
    from ..parse_admission import settings,memory_sample
    memory=settings(run.parent,workers=workers);budget=memory.get('memory_bytes')
    next_sample=0.
    sampling=Lock()
    def check():
        nonlocal next_sample
        cancel_check();check_cutoff(policy)
        now=monotonic()
        if budget is None or now<next_sample:return
        # All native pollers share this checker. Never queue another process-
        # tree USS walk behind a slow one or block their cancellation checks.
        if not sampling.acquire(blocking=False):return
        try:
            started=monotonic()
            if started<next_sample:return
            used,available=memory_sample(memory.get('root_pid'))
            finished=monotonic()
            # A scan can exceed the interval; its start is not a safe deadline
            # for the next scan. Failed observations remain immediately due.
            next_sample=finished+.5
            if finished-started>=.5:
                LOG.warning('stage=delivery_memory_sample status=slow root_pid=%s '
                    'elapsed_s=%.6f uss_bytes=%s available_bytes=%s budget_bytes=%s',
                    memory.get('root_pid'),finished-started,used,available,budget)
            cancel_check();check_cutoff(policy)
            if available<=0 or used>=budget*9//10:
                raise DeliveryCutoffReached(
                    'memory headroom reserved for report finalization '
                    '(used_uss_bytes=%s, budget_bytes=%s, cutoff_bytes=%s, available_bytes=%s, root_pid=%s)'
                    %(used,budget,budget*9//10,available,memory.get('root_pid')),
                    reason='memory_pressure')
        finally:sampling.release()
    return check


def recover_committed(root,jobs,sources,*,reason):
    """Use only existing validated references; never manufacture a receipt."""
    from .native_checkpoints import _saved
    references=[];covered=set()
    for job in jobs:
        reference=_saved(root,job['request'],resume=True)
        if reference:
            references.append(reference)
            covered.update(row['source_id'] for row in reference['source_identities'])
    message=('Analysis stopped to preserve memory for report finalization' if reason=='memory_pressure' else
             'Not processed before the report delivery cutoff')
    excluded=[dict(row,status='failed',error_code=reason,retryable=True,error=message)
              for row in sources if row['source_id'] not in covered]
    return references,excluded
