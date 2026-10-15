import random
import pytest
from perfsage.analysis.diagnostic_counters import reduce
from perfsage.vnext.case_checkpoint import merge_diagnostics,_extend_diagnostics


def test_native_integer_and_mixed_float_reduction_preserves_order():
    random.seed(17)
    groups=[[random.randint(-10**50,10**50) for _ in range(50)] for _ in range(12)]
    groups.extend([[2**150,1,-2**150],[-4,2.25,2],[1e16,1.0,-1e16],[True,2],[]])
    expected=[]
    for group in groups:
        value=0
        for item in group:value+=item
        expected.append(value)
    assert reduce(groups)==expected
    assert [type(value) for value in reduce(groups)]==[type(value) for value in expected]


def test_checkpoint_diagnostics_keep_metadata_lists_and_incremental_counts():
    result=dict(submitted=10**80,status='completed',rows=[{'old':True}])
    _extend_diagnostics(result,[dict(submitted=3,status='failed',rows=[{'new':True}],
        ineligible_reasons={'disabled':2}),dict(submitted=0.5,ineligible_reasons={'disabled':True})])
    assert result['submitted']==10**80+3+0.5
    assert result['status']=='partial' and result['ineligible_reasons']=={'disabled':3}
    assert result['rows']==[{'old':True},{'new':True}]
    assert merge_diagnostics([dict(target_population=6,investigation_frames=2,coverage_ratio=0)])['coverage_ratio']==round(2/6,4)


def test_native_reducer_rejects_non_numeric_columns():
    with pytest.raises(TypeError):reduce([['unknown']])


def test_inventory_positive_difference_and_original_row_limit():
    from perfsage.analysis.diagnostic_counters import positive_difference
    from perfsage.vnext.case_checkpoint import operation_frames
    assert positive_difference(10**100,10**99)==10**100-10**99
    assert positive_difference(0,100)==0
    payloads=[dict(operation_frames=dict(rows=[dict(source_id='s')]*3,omitted=10**70,unscoped=1)),
              dict(operation_frames=dict(rows=[dict(source_id='s')]*2,omitted=2,unscoped=2))]
    value=operation_frames(payloads,limit=4)
    assert len(value['rows'])==4 and value['omitted']==10**70+3 and value['unscoped']==3
