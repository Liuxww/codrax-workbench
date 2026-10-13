import pickle
import random
import pytest
from perfsage import fact_span_kernel
from perfsage.fact_query_index import FactQueryIndex


def test_native_span_index_preserves_nested_duplicate_boundary_order(monkeypatch):
    rng=random.Random(930)
    rows=[dict(a=rng.randrange(-100,1000),b=rng.randrange(-100,1000),owners=[rng.randrange(3)])
          for _ in range(700)]
    rows.extend([rows[0],dict(a=-100,b=10000,owners=[0,0,1])])
    build=fact_span_kernel.build
    if build([(r['a'],r['b'],i,r) for i,r in enumerate(rows)]) is None:
        pytest.skip('new native span kernel not installed')
    native=FactQueryIndex();reference=FactQueryIndex()
    for _ in range(100):
        a=rng.randrange(-100,1100);b=rng.randrange(-100,1100);owner=rng.randrange(3)
        for inclusive in (False,True):
            for positions in (False,True):
                options=dict(threads=lambda row:row['owners'],bounds=lambda row:(row['a'],row['b']),
                    include_end=inclusive,return_positions=positions)
                actual=native.span_rows('test',rows,owner,a,b,**options)
                monkeypatch.setattr(fact_span_kernel,'build',lambda rows:None)
                expected=reference.span_rows('test',rows,owner,a,b,**options)
                monkeypatch.setattr(fact_span_kernel,'build',build)
                assert actual==expected
    # Fractional bounds must not be rounded into integer query semantics.
    for owner in range(3):
        options=dict(threads=lambda row:row['owners'],bounds=lambda row:(row['a'],row['b']))
        assert native.span_rows('test',rows,owner,20.5,100.5,**options)==reference.span_rows(
            'test',rows,owner,20.5,100.5,**options)
    restored=pickle.loads(pickle.dumps(native))
    assert restored._spans=={}


def test_native_span_index_does_not_truncate_unusual_record_types():
    row=(float('nan'),9.8,0,None)
    assert fact_span_kernel.build([row]*128) is None


def test_float_microsecond_index_preserves_exact_boundaries():
    rows=[(157588794.246+i/8,157588794.246+(i+1)/8,i,None) for i in range(200)]
    index=fact_span_kernel.build(rows)
    if index is None:pytest.skip('floating span kernel not installed')
    for a,b in ((rows[15][0],rows[30][1]),(157588794.25,157588798.3)):
        for inclusive in (False,True):
            assert index.query(a,b,inclusive)==[position for left,right,position,_ in rows
                if left<b and (right>=a if inclusive else right>a)]
    assert index.query(2**53+1,2**53+2,False) is None


def test_cold_reference_group_promotes_without_changing_generation():
    rows=[dict(a=i*100,b=i*100+90) for i in range(300)]
    index=FactQueryIndex()
    for query in range(300):
        a=(query%300)*100;b=a+50
        actual=index.span_rows('test',rows,1,a,b,threads=lambda row:(1,),bounds=lambda row:(row['a'],row['b']))
        assert actual==[row for row in rows if row['a']<b and row['b']>a]
        if query==254:assert not isinstance(index._spans['test'][2][1],fact_span_kernel.SpanIndex)
    if fact_span_kernel.build([(r['a'],r['b'],i,r) for i,r in enumerate(rows)]) is None:
        pytest.skip('new native span kernel not installed')
    assert isinstance(index._spans['test'][2][1],fact_span_kernel.SpanIndex)
    replacement=[dict(a=0,b=100)]
    assert index.span_rows('test',replacement,1,10,20,threads=lambda row:(1,),
                          bounds=lambda row:(row['a'],row['b']))==replacement
    assert index._spans['test'][3][1]==1
