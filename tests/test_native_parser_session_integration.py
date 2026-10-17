"""Agent 1 parser/fact contracts through the actual single native execution."""
import ctypes

import pytest

from test_native_fact_contract_followup import _trace


WINDOW=dict(source=0,tid=1,start_ns=1_000_000_000,end_ns=1_100_000_000)


def trace(path):
    return _trace(path,[
        (0,'sched_switch',1,dict(prev_pid=0,next_pid=1,prev_state='R')),
        (1_000_000,'print',1,dict(buf=b'B|1|worker-\xff')),
        (99_000_000,'print',1,dict(buf=b'E')),
        (100_000_000,'sched_switch',1,dict(prev_pid=1,next_pid=0,prev_state='S')),
    ])










