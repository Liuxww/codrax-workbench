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


def test_identity_parsing_is_per_source_not_per_scope_or_frame(tmp_path,monkeypatch):
    original=local_tools.from_source
    calls=[]
    def counted(source):
        calls.append(source['source_id'])
        return original(source)
    monkeypatch.setattr(local_tools,'from_source',counted)
    matching=[];original_match=local_tools._source_matches
    def counted_match(record,source,**kwargs):
        matching.append(source['source_id'])
        return original_match(record,source,**kwargs)
    monkeypatch.setattr(local_tools,'_source_matches',counted_match)
    sources=[dict(source_id=str(i),side='target',business_identity_required=True,
                  path=str(tmp_path/('case_%d'%i)/'hitrace'/'trace.sys')) for i in range(200)]
    records=[dict(side='target',test_case_name='case',test_case_execution_id=str(i),
                  start_us=0,end_us=100,operation_name='open') for i in range(200)]
    observations=[dict(source_id=str(i),start_ns=1000,end_ns=2000) for i in range(200)]*10
    local_tools.apply_scopes(observations,sources,records)
    assert len(calls)==len(sources)
    assert len(matching)==len(records)
    assert all(row['scope']['operation_name']=='open' for row in observations)


def test_clock_conversion_once_per_observation_preserves_estimated_candidates(monkeypatch):
    calls=[]
    def bounds(start,end,alignment,allow_estimate=False):
        calls.append(allow_estimate)
        return (10000,20000) if allow_estimate else None
    monkeypatch.setattr(local_tools,'epoch_bounds',bounds)
    source=dict(source_id='s',side='target',path='trace.ftrace')
    rows=[dict(source_id='s',start_us=0,end_us=100,time_domain='unix',operation_name=str(i))
          for i in range(10)]
    observations=[dict(source_id='s',start_ns=1000,end_ns=2000)]
    local_tools.apply_scopes(observations,[source],rows)
    assert calls==[False,True]
    assert len(observations[0]['scope_candidates'])==10
    assert observations[0]['estimated_unix_start_us']==10
    assert 'scope' not in observations[0]


def test_interval_fast_path_equals_exhaustive_with_boundaries_and_clocks(monkeypatch):
    rng=random.Random(284)
    for domain in ('trace','unix'):
        for clock in ('aligned','estimated','missing'):
            def bounds(start,end,alignment,allow_estimate=False):
                if clock=='aligned' or (clock=='estimated' and allow_estimate):return start+100000,end+100000
                return None
            monkeypatch.setattr(local_tools,'epoch_bounds',bounds)
            rows=[dict(source_id='s',start_us=i*10,end_us=(i+1)*10,time_domain=domain,
                       operation_name=str(i)) for i in range(50)]
            rng.shuffle(rows)
            source=dict(source_id='s',path='trace.ftrace',side='target')
            observations=[dict(source_id='s',start_ns=i*1000,end_ns=(i+rng.randrange(0,14))*1000)
                          for i in range(-20,600)]
            actual=deepcopy(observations);expected=deepcopy(observations)
            local_tools.apply_scopes(actual,[source],rows,include_bounds=True)
            with monkeypatch.context() as patch:
                patch.setattr(local_tools,'_disjoint_scope_index',lambda rows:None)
                local_tools.apply_scopes(expected,[source],rows,include_bounds=True)
            assert actual==expected


def test_interval_fast_path_falls_back_for_ties_overlap_and_mixed_domains():
    rows=[dict(start_us=i*10,end_us=(i+1)*10) for i in range(10)]
    assert local_tools._disjoint_scope_index(rows) is not None
    for extra in (dict(start_us=0,end_us=10),dict(start_us=5,end_us=15),
                  dict(start_us=200,end_us=210,time_domain='unix'),dict(start_us='bad',end_us=10)):
        assert local_tools._disjoint_scope_index(rows+[extra]) is None
    index=local_tools._disjoint_scope_index(rows)
    assert local_tools._scope_rows_near(index,rows,25,29)==[rows[2]]
    assert local_tools._scope_rows_near(index,rows,100,101)==[]


def test_invalid_clock_alignment_still_ignores_catalog_rows():
    source=dict(source_id='s',path='trace.ftrace',clock_alignment=dict(status='aligned',offset_ns='bad'))
    rows=[dict(source_id='s',start_us=i*10,end_us=(i+1)*10,time_domain='unix') for i in range(10)]
    observations=[dict(source_id='s',start_ns=1000,end_ns=2000)]
    local_tools.apply_scopes(observations,[source],rows)
    assert observations==[dict(source_id='s',start_ns=1000,end_ns=2000)]
