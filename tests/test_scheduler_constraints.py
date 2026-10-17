import pytest
from perfsage.analysis.explanations import investigate


def sample():
    return dict(next_info={'10':[(0,'1,4,3,0,0,14',1),(20_000_000,'1,4,3,0,0,14',9)]},
        states={'10':[(0,20_000_000,'runnable',1,9,None)],
                '20':[(0,20_000_000,'running',1,9,0)]},
        cpu_idle_intervals=[dict(cpu=1,start_ns=0,end_ns=20_000_000)])
























