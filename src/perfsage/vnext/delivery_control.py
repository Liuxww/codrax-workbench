"""Explicit time cutoff only; memory limits remain owned by runtime admission."""
import json
import math
import os
from time import time


class DeliveryCutoffReached(RuntimeError):
    code='delivery_cutoff_reached'
    def __init__(self,message,*,reason='delivery_deadline'):
        super().__init__(message);self.reason=reason


def report_reserve_seconds(budget):
    """Reserve useful publication time for an explicitly configured deadline."""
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


class _ComputationCheck:
    """Keep cancellation/deadline checks and the existing caller lifetime contract."""
    def __init__(self,cancel_check,policy):
        self.cancel_check=cancel_check;self.policy=policy;self.closed=False

    def __call__(self):
        if self.closed:raise RuntimeError('computation guard is closed')
        self.cancel_check();check_cutoff(self.policy)

    def finish(self):self()
    def close(self):self.closed=True
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()


def computation_check(cancel_check,run,workers,policy):
    """No USS sampling or soft-budget cutoff in native/checkpoint callbacks."""
    return _ComputationCheck(cancel_check,policy)


def recover_committed(root,jobs,sources,*,reason,load_reference=None):
    """Use only existing validated references; never manufacture a receipt."""
    from .native_checkpoints import _saved
    references=[];covered=set()
    for job in jobs:
        reference=(load_reference(root,job['request'],identity=job.get('request_identity')) if load_reference is not None else
                   _saved(root,job['request'],resume=True))
        if reference:
            references.append(reference)
            covered.update(row['source_id'] for row in reference['source_identities'])
    # Preserve diagnostics when reading historical memory-pressure failures.
    message=('Analysis stopped to preserve memory for report finalization' if reason=='memory_pressure' else
             'Not processed before the report delivery cutoff')
    excluded=[dict(row,status='failed',error_code=reason,retryable=True,error=message)
              for row in sources if row['source_id'] not in covered]
    return references,excluded
