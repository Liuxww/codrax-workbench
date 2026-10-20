"""Native selection order matches the live historical Python key exactly."""
import random
from perfsage.analysis.diagnostic_counters import delegation_order


def test_candidate_order_matches_oracle_for_large_integer_and_float_windows():
    randomizer=random.Random(119)
    rows=[]
    for index in range(500):
        start=randomizer.randrange(-100000,100000)
        end=start+randomizer.randrange(-100,100000)
        if index%3==0:start+=.125;end+=randomizer.choice((.25,.75))
        rows.append(dict(observation_id='frame%d'%index,count=randomizer.choice((0,1,2,2.5)),start_ns=start,end_ns=end))
    rows.extend(dict(observation_id=name,count=10,start_ns=0,end_ns=end) for name,end in
        [('a',10**100),('z',10**100+1),('整数',2**53+1),('浮点',float(2**53)),('小数a',1.125),('小数z',1.875)])
    expected=sorted(rows,key=lambda row:(-float(row.get('count') or 0),
        -max(0,row.get('end_ns',0)-row.get('start_ns',0)),row['observation_id']))
    actual=delegation_order(rows)
    assert [id(row) for row in actual]==[id(row) for row in expected]


def test_order_is_stable_and_preserves_unicode_and_empty_population():
    rows=[dict(observation_id=name,count=1,start_ns=0,end_ns=1) for name in ('😀','中','é','a','a')]
    expected=sorted(rows,key=lambda row:row['observation_id'])
    assert [id(row) for row in delegation_order(rows)]==[id(row) for row in expected]
    assert delegation_order([])==[]


def test_i64_path_preserves_duration_difference_larger_than_signed_i64():
    rows=[dict(observation_id='middle',count=1,start_ns=-(1<<63),end_ns=0),
          dict(observation_id='largest',count=1,start_ns=-(1<<63),end_ns=(1<<63)-1),
          dict(observation_id='negative',count=1,start_ns=10,end_ns=0)]
    assert [row['observation_id'] for row in delegation_order(rows)]==['largest','middle','negative']
