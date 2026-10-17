from copy import deepcopy
import random
import pytest
from perfsage.analysis.decision_kernel import supports


@pytest.fixture(autouse=True)
def native_measurements():
    if not supports('perfsage_measure_analysis_scopes'):pytest.skip('unified raw measurement batch ABI unavailable')




def fact(seed=1):
    rng=random.Random(seed);rows=[];runs=[]
    for tid in (3,4):
        rows.append(dict(id='root',parent_id=None,name='doFrame 101',thread_id=tid,
            start_ns=0,end_ns=1000,states_ns={'running':700},complete=True))
        runs.append(dict(thread_id=tid,start_ns=0,end_ns=700))
        for i in range(12):
            a=rng.randrange(800);b=a+rng.randrange(1,150)
            rows.append(dict(id=i,call_identity=i//2,parent_id='root',thread_id=tid,
                name=('work','decode','markFrameSchedEnd')[i%3],start_ns=a,end_ns=b,
                states_ns={'running':min(b-a,25)},complete=i%4!=0))
    return dict(functions=rows,resource_context={'target_running_intervals':runs})








def test_retired_function_only_export_is_not_present():
    from perfsage.interval_ops import native_library
    library=native_library()
    assert library.perfsage_function_measurement_abi()==3
    assert not hasattr(library,'perfsage_measure_function_scopes')




















