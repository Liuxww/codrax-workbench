from copy import deepcopy
import pytest
from perfsage.analysis.rules import exclusive_function_load


def row(identity,name,a=0,b=100,parent=None,**kwargs):
    return dict(id=identity,name=name,start_ns=a,end_ns=b,parent_id=parent,
                complete=True,scheduler_coverage_complete=True,states_ns={'running':b-a},**kwargs)












def test_incomplete_parent_does_not_get_supported_load_from_complete_transaction():
    parent=row(1,'caller');parent['complete']=False
    assert exclusive_function_load([parent,row(2,'binder transaction',10,90,1)])==[]









