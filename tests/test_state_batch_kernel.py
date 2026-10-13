from concurrent.futures import ThreadPoolExecutor
import random
import pytest
from perfsage.interval_ops import StateDurationOperator,LIMIT
from perfsage.analysis.state_batch_kernel import batches


def test_cross_thread_batches_preserve_half_open_duplicates_and_order():
    rng=random.Random(521);operators=[]
    for offset in (0,LIMIT-100000):
        for _ in range(100):
            rows=[];cursor=offset
            for _ in range(100):
                a=cursor+rng.randrange(10);cursor=a+rng.randrange(1,30)
                rows.append((a,cursor,rng.choice(['running','sleep','runnable','exited'])))
            operators.append(StateDurationOperator(rows,('running','sleep','runnable')))
    windows=[]
    for offset in (0,LIMIT-100000):
        for _ in range(400):
            a=offset+rng.randrange(4000);windows.append((a,a+rng.randrange(40)))
    windows.extend(windows[:30]);windows.extend([(0,0),(LIMIT,LIMIT)])
    output=batches(operators,windows,'numpy')
    if output is None:pytest.skip('cross-thread state kernel not installed')
    values=[(index,row.tolist()) for index,row in output]
    assert values==[(i,operator.query_state(windows,'running','python')) for i,operator in enumerate(operators)]
    assert all(operator._arrays is None for operator in operators)
    # The same packed facts are shared by concurrent read-only queries.
    def query():return [(i,row.tolist()) for i,row in batches(operators,windows,'cpp')]
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert all(value==values for value in pool.map(lambda _:query(),range(2)))


def test_reference_backend_and_custom_operator_are_not_bypassed():
    operators=[StateDurationOperator([],['running'])]*2
    assert batches(operators,[(0,10)],'python') is None
    assert batches([object(),object()],[(0,10)],'numpy') is None
