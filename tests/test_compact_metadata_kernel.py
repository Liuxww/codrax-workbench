import ctypes
import random
import numpy as np
import pytest
from perfsage.interval_ops import native_library
from perfsage.analysis.decision_kernel import supports,_bound


@pytest.fixture(autouse=True)
def requires_kernel():
    if not supports('perfsage_compact_metadata'):pytest.skip('compact metadata kernel unavailable')


def records(count):
    dtype=np.dtype(dict(names=('stamp','tid','line','kind'),formats=('<i8','<i8','<u4','<u8'),
        offsets=(1,9,18,23),itemsize=35))
    rows=np.zeros(count,dtype=dtype);rng=random.Random(138)
    for index in range(count):
        rows[index]=(rng.randrange(-5,10),rng.randrange(-4,8),rng.randrange(0,2**32),rng.randrange(0,6))
    rows.flags.writeable=False
    return rows


def reference(rows):
    observed={};kinds={}
    for index,row in enumerate(rows):
        tid=int(row['tid']);value=(int(row['stamp']),int(row['line']))
        if tid:observed[tid]=min(observed.get(tid,value),value)
        kinds.setdefault(int(row['kind']),index)
    return [[[tid,*value] for tid,value in sorted(observed.items())],
            [[kind,index] for kind,index in sorted(kinds.items())]]








