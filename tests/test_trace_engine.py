"""Registered fact generations preserve the existing independent oracle."""
import gc
import random
import pickle
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from perfsage.analysis.decision_kernel import supports
from perfsage.interval_ops import StateDurationOperator

STATES = ('running', 'runnable', 'sleep', 'd', 'io')


@pytest.fixture
def facts():
    if not supports('perfsage_trace_context_abi'):
        pytest.skip('registered Trace engine unavailable')
    rng = random.Random(831)
    states = [(i*1000, (i+1)*1000, rng.choice(STATES+('exited',))) for i in range(500)]
    functions = [dict(id=i, parent_id=None if i%9==0 else i-1, name='function'+str(i%17),
        start_ns=rng.randrange(400)*1000, end_ns=rng.randrange(400,600)*1000,
        marker_complete=i%13!=0) for i in range(250)]
    functions.append(dict(id='empty', name='empty', start_ns=10, end_ns=10))
    return functions, StateDurationOperator(states, STATES)













