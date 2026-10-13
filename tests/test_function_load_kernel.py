import random
import pytest
from perfsage.analysis.function_load import aggregate_exclusive_load
from perfsage.analysis import function_load_kernel
from perfsage.analysis.rules import _merged_duration


def test_native_exclusive_accounting_matches_reference(monkeypatch):
    rng=random.Random(413)
    original=function_load_kernel.exclusive_values
    fused=function_load_kernel.fused_aggregate_values
    for scheduler in (False,True):
        for offset in (0,10**18):
            rows=[]
            for i in range(250):
                a=offset+rng.randrange(1000);b=a+rng.randrange(200)
                rows.append(dict(id=[i//2],parent_id=[rng.randrange(130)],name='call'+str(i%9),
                    start_ns=a,end_ns=b,states_ns=dict(running=rng.randrange(100)),
                    complete=i%7!=0,scheduler_coverage_complete=i%11!=0))
            rows.extend([dict(id='wrapper',parent_id=[3],name='marker',complete=True),
                         dict(id=None,parent_id='wrapper',name='anonymous',complete=True,
                              start_ns=offset,end_ns=offset+100,states_ns=dict(running=70))])
            states=[dict(start_ns=offset+i,end_ns=offset+i+20) for i in range(0,1000,30)] if scheduler else []
            policy=lambda row:row['name']!='marker'
            monkeypatch.setattr(function_load_kernel,'exclusive_values',lambda *args:None)
            monkeypatch.setattr(function_load_kernel,'fused_aggregate_values',lambda *args:None)
            expected=aggregate_exclusive_load(rows,states,_merged_duration,is_work=policy)
            monkeypatch.setattr(function_load_kernel,'exclusive_values',original)
            monkeypatch.setattr(function_load_kernel,'fused_aggregate_values',fused)
            if original(rows,{},[],lambda x:tuple(x) if isinstance(x,list) else x) is None:
                pytest.skip('new native kernel not installed')
            assert aggregate_exclusive_load(rows,states,_merged_duration,is_work=policy)==expected


def test_adapter_out_of_range_values_keep_reference_fallback():
    row=dict(id=1,start_ns=-1,end_ns=2,states_ns=dict(running=3))
    assert function_load_kernel.exclusive_values([row],{},[],lambda x:x) is None
