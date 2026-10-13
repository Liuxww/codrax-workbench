import random

from perfsage.analysis.function_load import _RunningCoverage, measure_exclusive_call, aggregate_exclusive_load
from perfsage.analysis.rules import _merged_duration


def test_running_union_cumulative_measure_matches_nested_intersections():
    rng=random.Random(457)
    for _ in range(200):
        running=[(rng.randrange(100),rng.randrange(100)) for _ in range(30)]
        running=[(min(a,b),max(a,b)) for a,b in running]
        children=[dict(start_ns=rng.randrange(120),end_ns=rng.randrange(120)) for _ in range(20)]
        row=dict(id='parent',name='work',start_ns=10,end_ns=90,states_ns=dict(running=60))
        child_bounds=[(max(10,c['start_ns']),min(90,c['end_ns'])) for c in children]
        wall,merged=_merged_duration(child_bounds)
        expected,_=_merged_duration([(max(a,x),min(b,y)) for a,b in merged for x,y in running])
        actual=measure_exclusive_call(row,{'parent':children},running,_merged_duration)
        assert actual['running_ns']==max(0,60-expected)
        assert actual['wall_ns']==max(0,80-wall)


def test_coverage_half_open_boundaries_and_large_integer_precision():
    base=10**18
    coverage=_RunningCoverage([(base+10,base+20),(base+30,base+40)],_merged_duration)
    assert coverage.covered([(base,base+10),(base+20,base+30)])==0
    assert coverage.covered([(base+15,base+35)])==10
    assert coverage.covered([(base,base+50)])==20


def test_missing_scheduler_fallback_and_duplicate_call_contract():
    rows=[dict(id='p',name='parent',start_ns=0,end_ns=100,complete=True,states_ns=dict(running=50)),
          dict(id='c',parent_id='p',name='child',start_ns=10,end_ns=30,complete=False,states_ns=dict(running=20))]
    result=aggregate_exclusive_load(rows,None,_merged_duration)
    assert result[0]['running_ns']==30 and result[0]['calls']==1
    duplicated=aggregate_exclusive_load([rows[0],dict(rows[0])],[],_merged_duration)
    assert duplicated[0]['calls']==1 and duplicated[0]['running_ns']==100


def test_running_union_is_built_once_for_whole_function_batch(monkeypatch):
    # This assertion concerns the reference path; the native kernel owns its union.
    monkeypatch.setattr('perfsage.analysis.function_load_kernel.exclusive_values',lambda *args:None)
    monkeypatch.setattr('perfsage.analysis.function_load_kernel.fused_aggregate_values',lambda *args:None)
    calls=[]
    # The batch constructs its own bounds; count the recognizable nonempty union.
    running_bounds=[(0,10),(20,30)]
    def counted(rows):
        if rows==running_bounds:calls.append(True)
        return _merged_duration(rows)
    rows=[dict(id=i,name='leaf',start_ns=0,end_ns=30,complete=True,states_ns=dict(running=20)) for i in range(100)]
    aggregate_exclusive_load(rows,[dict(start_ns=a,end_ns=b) for a,b in running_bounds],counted)
    assert len(calls)==1
