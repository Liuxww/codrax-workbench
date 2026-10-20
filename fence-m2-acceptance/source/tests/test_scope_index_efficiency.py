"""Indexed scope lookup must retain the exhaustive source matching contract."""
import random
from copy import deepcopy

from perfsage.vnext import local_tools


def test_source_index_matches_exhaustive_order(tmp_path):
    rng=random.Random(431)
    sources=[]
    for i in range(60):
        case='case_%d' % (i//4)
        sources.append(dict(source_id='s%d'%i,side=('target' if i%2 else 'baseline'),
            path=str(tmp_path/case/'hitrace'/('t%d.ftrace'%i)),business_identity_required=True))
    for i in range(60,80):
        sources.append(dict(source_id='s%d'%i,side='target',
            path=str(tmp_path/'legacy'/('t%d.ftrace'%i))))
    sources.append(dict(source_id='unknown',side='target',path=str(tmp_path/'missing'/'t.ftrace'),
                        business_identity_required=True))
    by_id={row['source_id']:row for row in sources}
    records=[]
    for i in range(500):
        record=dict(side=rng.choice(['target','baseline']),test_case_name='case',
                    test_case_execution_id=str(rng.randrange(15)),start_us=i,end_us=i+1)
        mode=rng.randrange(6)
        if mode==0:record['source_id']='s%d'%rng.randrange(85)
        if mode==1:record['data_directory']=str(tmp_path/'legacy')
        if mode==2:record['trace_id']='t%d.ftrace'%rng.randrange(60,80)
        if mode==3:record['_unresolved_source']=True
        if mode==4:record.update(test_case_name=' case ',execution_id=record.pop('test_case_execution_id'))
        records.append(record)
    expected={key:[] for key in by_id}
    for record in records:
        keys=[record['source_id']] if record.get('source_id') in by_id else by_id
        for key in keys:
            if local_tools._source_matches(record,by_id[key]):expected[key].append(record)
    actual,_=local_tools._index_scope_records(by_id,records)
    assert actual==expected
    assert all(a is b for key in actual for a,b in zip(actual[key],expected[key]))
