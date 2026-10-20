import gc
import random
import pytest
from perfsage.interval_ops import StateDurationOperator,LIMIT
from perfsage.analysis import state_buffer_kernel


def test_native_selected_columns_have_exact_values_and_own_lifetime(monkeypatch):
    rng=random.Random(752);states=('running','sleep','runnable','d','io')
    for offset in (0,LIMIT-100000):
        rows=[];cursor=offset
        for _ in range(500):
            left=cursor+rng.randrange(10);cursor=left+rng.randrange(1,30)
            rows.append((left,cursor,rng.choice(states+('exited',))))
        operator=StateDurationOperator(rows,states)
        result=state_buffer_kernel.build(operator._packed,0)
        if result is None:pytest.skip('selected column kernel not installed')
        for state in states:
            native=operator.selected_buffers(state)
            with monkeypatch.context() as patch:
                patch.setattr(state_buffer_kernel,'build',lambda *args:None)
                reference=StateDurationOperator(rows,states).selected_buffers(state)
            assert [column.tolist() for column in native]==[column.tolist() for column in reference]
            assert all(not column.flags.writeable for column in native)
        retained=operator.selected_buffers('running')
        expected=[column.tolist() for column in retained]
        del operator;gc.collect()
        assert [column.tolist() for column in retained]==expected


def test_empty_selected_columns_still_have_zero_prefix():
    operator=StateDurationOperator([],('running',))
    assert [column.tolist() for column in operator.selected_buffers('running')]==[[],[],[0]]
