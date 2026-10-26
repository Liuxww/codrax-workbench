"""Execution cutoff only; committed units and native reduction retain authority."""
import json
import math
import logging
import os
from time import time,monotonic
from threading import Lock
from concurrent.futures import ThreadPoolExecutor,wait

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


def _observe_memory(sample,root_pid,budget):
    # The submitted task owns only scalar policy and the shared OS sampler,
    # never a run context, Trace, outcome or publication callback.
    started=monotonic()
    used,available=sample(root_pid)
    finished=monotonic()
    if finished-started>=.5:
        LOG.warning('stage=delivery_memory_sample status=slow root_pid=%s '
            'elapsed_s=%.6f uss_bytes=%s available_bytes=%s budget_bytes=%s',
            root_pid,finished-started,used,available,budget)
    return used,available,finished


class _ComputationCheck:
    """One scoped observer; native polls never wait for a periodic USS walk."""
    def __init__(self,cancel_check,memory,policy,sample):
        self.cancel_check=cancel_check;self.policy=policy;self.sample=sample
        self.root_pid=memory.get('root_pid');self.budget=memory.get('memory_bytes')
        self.next_sample=0.;self.initialized=False;self.pressure=None
        self.lock=Lock();self.pool=None;self.pending=None;self.closed=False

    def _check_control(self):
        self.cancel_check();check_cutoff(self.policy)
        if self.pressure is not None:raise DeliveryCutoffReached(self.pressure,reason='memory_pressure')

    def _accept(self,observation):
        used,available,finished=observation
        self.next_sample=finished+.5
        if available<=0 or used>=self.budget*9//10:
            self.pressure=(
                'memory headroom reserved for report finalization '
                '(used_uss_bytes=%s, budget_bytes=%s, cutoff_bytes=%s, available_bytes=%s, root_pid=%s)'
                %(used,self.budget,self.budget*9//10,available,self.root_pid))
            raise DeliveryCutoffReached(self.pressure,reason='memory_pressure')

    def _consume(self):
        future=self.pending;self.pending=None
        self._accept(future.result())  # Keep the original sampling exception.

    def __call__(self):
        self._check_control()
        if self.budget is None:return
        if not self.lock.acquire(blocking=False):return
        try:
            if self.closed:raise RuntimeError('computation guard is closed')
            if not self.initialized:
                # The caller primes this before any analysis unit is admitted.
                observation=_observe_memory(self.sample,self.root_pid,self.budget)
                self._check_control();self._accept(observation)
                self.initialized=True
                return
            if self.pending is not None:
                if not self.pending.done():return
                self._consume()
            if monotonic()<self.next_sample:return
            self._check_control()
            if self.pool is None:
                self.pool=ThreadPoolExecutor(max_workers=1,thread_name_prefix='delivery-uss')
            self.pending=self.pool.submit(_observe_memory,self.sample,self.root_pid,self.budget)
        finally:self.lock.release()

    def finish(self):
        """Settle the last observation before order publication/reduction."""
        started=monotonic();had_pending=self.pending is not None;status='failed'
        try:
            self._check_control()
            with self.lock:
                if self.pending is not None:
                    while not self.pending.done():
                        self._check_control();wait((self.pending,),timeout=.1)
                    self._check_control();self._consume()
            self._check_control();status='completed'
        finally:
            if had_pending:
                LOG.warning('stage=delivery_memory_settle status=%s elapsed_s=%.6f root_pid=%s',
                            status,monotonic()-started,self.root_pid)

    def close(self):
        # USS OS calls cannot be interrupted safely. Join the single owned
        # observer on every exit; never leave a sampler attached to a later job.
        with self.lock:
            if self.closed:return
            self.closed=True;pool=self.pool
        if pool is not None:
            started=monotonic();pool.shutdown(wait=True,cancel_futures=True)
            elapsed=monotonic()-started
            if elapsed>=.5:
                LOG.warning('stage=delivery_memory_close status=slow elapsed_s=%.6f root_pid=%s',
                            elapsed,self.root_pid)

    def __enter__(self):return self
    def __exit__(self,*exc):self.close()


def computation_check(cancel_check,run,workers,policy):
    """Keep USS admission/thresholds; observe periodic samples off hot callbacks."""
    from ..parse_admission import settings,memory_sample
    return _ComputationCheck(cancel_check,settings(run.parent,workers=workers),policy,memory_sample)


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
