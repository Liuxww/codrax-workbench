import os
import random
import pytest
from perfsage.interval_ops import StateDurationOperator,LIMIT

BACKENDS=['numpy']+(['cpp'] if os.environ.get('PERFSAGE_INTERVAL_LIBRARY') else [])


def test_packed_rows_preserve_projection_and_input_identity():
    rows=[(0,10,'running'),(10,20,'exited'),(20,30,'sleep')]
    operator=StateDurationOperator(iter(rows),('running','sleep'))
    assert operator.rows==[(0,10,0),(20,30,1)]
    assert len(operator._packed)==6 and operator._packed.itemsize==8
    assert rows==[(0,10,'running'),(10,20,'exited'),(20,30,'sleep')]


@pytest.mark.parametrize('backend',BACKENDS)
def test_selected_state_matches_full_independent_queries(backend):
    rng=random.Random(821)
    states=('running','runnable','sleep','d','io')
    for offset in (0,LIMIT-100000):
        rows=[];cursor=offset
        for _ in range(300):
            start=cursor+rng.randrange(5);cursor=start+rng.randrange(1,50)
            rows.append((start,cursor,rng.choice(states+('exited',))))
        windows=[]
        for _ in range(300):
            start=offset+rng.randrange(20000)
            windows.append((start,start+rng.randrange(100)))
        operator=StateDurationOperator(rows,states)
        expected=operator.query(windows,'python')
        for code,state in enumerate(states):
            assert operator.query_state(windows,state,backend).tolist()==[r[code] for r in expected]
        assert operator._arrays is None


@pytest.mark.parametrize('backend',BACKENDS)
def test_single_state_preserves_empty_missing_and_duplicate_windows(backend):
    operator=StateDurationOperator([(0,10,'running'),(10,20,'sleep'),(20,30,'running')],
                                   ('running','sleep','io'))
    windows=[(10,20),(9,21),(0,0),(30,40),(9,21)]
    assert operator.query_state(windows,'running',backend).tolist()==[0,2,0,0,2]
    assert operator.query_state(windows,'io',backend).tolist()==[0]*5
    assert operator.query_state([],'running',backend).shape==(0,)
    assert StateDurationOperator([],['running']).query_state([(0,10)],'running',backend).tolist()==[0]
    starts,ends,prefix=operator._selected_arrays[0]
    assert len(starts)==len(ends)==2 and len(prefix)==3


def test_selected_query_keeps_validation_contract():
    operator=StateDurationOperator([],['running'])
    for windows in ([(2,1)],[(-1,1)],[(True,5)],[(0,LIMIT+1)]):
        with pytest.raises(ValueError):operator.query_state(windows,'running')
    with pytest.raises(ValueError):operator.query_state([],'unknown')
    with pytest.raises(ValueError):operator.query_state([],'running','invalid')


def test_native_constructor_preserves_error_precedence_and_integer_validation():
    from perfsage.interval_ops import integer
    import numpy as np
    assert integer(np.int64(12))==12
    for value in (False,True,1.0,-1,LIMIT+1):
        with pytest.raises(ValueError):integer(value)
    rows=[(i*10,i*10+5,'running') for i in range(80)]
    rows[10]=(1,2,'running')
    rows[-1]=(800,800,'running')
    with pytest.raises(ValueError,match='positive duration'):StateDurationOperator(rows,['running'])
    rows[-1]=(800,801,'running')
    with pytest.raises(ValueError,match='sorted and nonoverlapping'):StateDurationOperator(rows,['running'])


def test_competitors_do_not_build_all_state_prefixes():
    from perfsage.trace_pipeline_vnext import _measure_competitors,CompetitorWindows,STATES
    rows=[(0,10,'running'),(10,20,'sleep'),(20,30,'running')]
    operator=StateDurationOperator(rows,STATES)
    raw=dict(states={'1':[],'2':rows},thread_names={'2':'worker'},priorities={})
    plan=CompetitorWindows([0],[(0,30)],[(0,10),(20,30)],[0,0])
    main,runnable=_measure_competitors(raw,'1',plan,[(0,30)],'numpy',lambda _:operator)
    assert main[0][0]['running_ns']==runnable[0][2]['running_ns']==20
    assert operator._arrays is None
    assert list(operator._selected_arrays)==[0]
def test_small_full_state_batches_keep_unknown_exit_and_boundaries():
    from perfsage.interval_ops import StateDurationOperator,LIMIT
    states=('running','runnable','sleep','d','io')
    for offset in (0,LIMIT-1000):
        rows=[(offset+i*100,offset+i*100+70,state) for i,state in enumerate(states+('exited',))]
        operator=StateDurationOperator(rows,states)
        for count in (1,8,16,17):
            windows=[(offset+i*20,offset+i*20+35) for i in range(count)]
            windows+=[(offset,offset)]
            assert operator.query(windows,'numpy').tolist()==operator.query(windows,'python')
