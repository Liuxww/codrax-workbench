import os
import random
import pytest
from perfsage.interval_ops import StateDurationOperator,interval_pairs,LIMIT

BACKENDS=['numpy']+(['cpp'] if os.environ.get('PERFSAGE_INTERVAL_LIBRARY') else [])


@pytest.mark.parametrize('backend',BACKENDS)
def test_randomized_queries_match_independent_oracle(backend):
    rng=random.Random(8172); states=('running','runnable','sleep','d')
    for offset in (0,10**18):
        rows=[]; cursor=offset
        for i in range(500):
            a=cursor+rng.randrange(0,100); cursor=a+rng.randrange(1,1000)
            rows.append((a,cursor,rng.choice(states)))
        windows=[(offset+rng.randrange(0,cursor-offset+1000),rng.randrange(1,5000)) for _ in range(300)]
        windows=[(a,a+length) for a,length in windows]
        op=StateDurationOperator(rows,states)
        assert op.query(windows,backend).tolist()==op.query(windows,'python')


@pytest.mark.parametrize('backend',BACKENDS)
def test_half_open_gaps_large_integer_and_empty(backend):
    op=StateDurationOperator([(LIMIT-20,LIMIT-10,'run')],['run'])
    windows=[(LIMIT-10,LIMIT),(LIMIT-15,LIMIT-12),(LIMIT-30,LIMIT)]
    assert op.query(windows,backend).tolist()==[[0,10],[3,0],[10,20]]
    assert op.query([],backend).shape==(0,2)
    assert StateDurationOperator([],['run']).query([(0,10)],backend).tolist()==[[0,10]]


@pytest.mark.parametrize('rows',[
    [(0,10,'r'),(5,20,'r')],[(10,20,'r'),(0,5,'r')],[(1,1,'r')],
    [(0.5,3,'r')],[(True,3,'r')],[(0,LIMIT+1,'r')]])
def test_rejects_ambiguous_or_overflow_inputs(rows):
    with pytest.raises(ValueError): StateDurationOperator(rows,['r'])


def test_invalid_query_and_backend():
    op=StateDurationOperator([],['r'])
    for window in [(2,1),(-1,5),(True,5),(0,1.5),(0,LIMIT+1)]:
        with pytest.raises(ValueError): op.query([window])
    with pytest.raises(ValueError): op.query([(0,1)],'invalid')


@pytest.mark.parametrize('backend',BACKENDS)
def test_zero_duration_query_is_empty_evidence_and_preserves_batch_order(backend):
    op=StateDurationOperator([(0,10,'r')],['r'])
    result=op.query([(4,4),(2,7),(10,10)],backend)
    values=result if backend=='python' else result.tolist()
    assert values==[[0,0],[5,0],[0,0]]


@pytest.mark.parametrize('backend',BACKENDS)
def test_sparse_interval_pairs_match_independent_oracle_with_half_open_boundaries(backend):
    rng=random.Random(9901)
    functions=[];queries=[]
    for _ in range(150):
        start=rng.randrange(0,10_000);functions.append((start,start+rng.randrange(1,600)))
    for _ in range(120):
        start=rng.randrange(0,10_000);queries.append((start,start+rng.randrange(1,900)))
    assert interval_pairs(functions,queries,backend)==interval_pairs(functions,queries,'python')
    assert interval_pairs([(0,10),(10,20)],[(10,11)],backend)==[(0,1)]
    assert interval_pairs([],queries,backend)==[]


@pytest.mark.parametrize('max_cells', [1, 3, 2_000_000])
def test_indexed_pairs_keep_enclosing_spans_duplicates_and_original_order(max_cells):
    functions = [(100, 110), (0, LIMIT), (5, 20), (5, 20), (20, 30), (1, 2)]
    queries = [(20, 21), (LIMIT-1, LIMIT), (10, 100), (0, 1), (30, 100)]
    assert interval_pairs(functions, queries, 'numpy', max_cells) == interval_pairs(
        functions, queries, 'python')


@pytest.mark.parametrize('backend',['python']+BACKENDS)
def test_empty_pairs_never_overlap_and_original_indices_are_preserved(backend):
    functions=[(3,3),(0,10),(5,5),(10,20),(0,10)]
    queries=[(4,4),(5,8),(10,10),(10,11)]
    assert interval_pairs(functions,queries,backend)==[(1,1),(1,4),(3,3)]
    assert interval_pairs([(5,5)],[(0,10)],backend)==[]
    assert interval_pairs([(0,10)],[(5,5)],backend)==[]


@pytest.mark.parametrize('backend',['python']+BACKENDS)
def test_reversed_pairs_stay_invalid_even_alongside_empty_rows(backend):
    with pytest.raises(ValueError,match='function interval.*index 1: start=9 end=8'):
        interval_pairs([(0,0),(9,8)],[(0,10)],backend)
    with pytest.raises(ValueError,match='query interval.*index 1: start=9 end=8'):
        interval_pairs([(0,10)],[(0,0),(9,8)],backend)
    with pytest.raises(ValueError,match='unknown interval backend'):
        interval_pairs([(0,0)],[(0,0)],'invalid')


@pytest.mark.parametrize('backend',['python']+BACKENDS)
def test_causal_blocker_points_do_not_abort_or_become_positive_functions(backend):
    from perfsage.trace_pipeline_vnext import _collect_causal_frame_functions,STATES
    raw={'functions':{'2':[{'name':'point','start_ns':1,'end_ns':1},
                           {'name':'work','start_ns':2,'end_ns':8}]}}
    sleep={'blocker_ranking':[{'thread_id':2,'contribution_ns':3_000_000,
                              'intervals':[{'start_ns':0,'end_ns':10}]}]}
    operator=StateDurationOperator([(0,10,STATES[0])],STATES)
    result=_collect_causal_frame_functions(raw,sleep,backend,lambda tid:operator)
    assert [item['name'] for item in result[0]['functions']]==['work']
    assert result[0]['functions'][0]['end_ns']-result[0]['functions'][0]['start_ns']==6


@pytest.mark.parametrize('backend',['python']+BACKENDS)
def test_linked_render_points_do_not_abort_or_become_function_evidence(backend):
    from perfsage.trace_pipeline_vnext import _collect_linked_render_functions,STATES
    raw={'thread_process_ids':{'1':17,'2':17},'thread_names':{'1':'UI','2':'RenderThread'},
         'functions':{'2':[{'name':'DrawFrames 4','start_ns':0,'end_ns':10},
                           {'name':'point','start_ns':2,'end_ns':2},
                           {'name':'work','start_ns':3,'end_ns':8}]}}
    operator=StateDurationOperator([(0,10,STATES[0])],STATES)
    result=_collect_linked_render_functions(raw,'1',4,0,10,backend,lambda tid:operator)
    assert [item['name'] for item in result]==['DrawFrames 4','work']
