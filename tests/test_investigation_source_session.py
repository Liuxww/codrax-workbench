"""Native investigation sessions reuse immutable sources, never query budgets."""
import ctypes
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import numpy as np
import pytest

from perfsage.analysis import sleep_source
from perfsage.analysis.decision_kernel import _bound, supports
from perfsage.fact_query_index import FactQueryIndex
from perfsage.trace_pipeline_vnext import query_snapshot
from test_upstream_sleep_investigation import raw_chain


@pytest.fixture
def raw():
    assert supports('perfsage_investigation_source_abi'), 'build the investigation-source kernel'
    value=raw_chain();value['_fact_query_index']=FactQueryIndex()
    return value


def query(raw,tid=10,**options):
    return query_snapshot(raw,[dict(thread_id=tid,start_time_us=0,end_time_us=50000,
        investigation_profile='sleep',**options)],'numpy')[0]


def test_different_roots_and_ordinary_queries_share_one_registered_source(raw,monkeypatch):
    expected=[query(deepcopy(raw_chain()),tid) for tid in (10,20,10)]
    calls=[];binding=sleep_source._bound
    def bound(library,name,signature):
        function=binding(library,name,signature)
        if name!='perfsage_investigation_source_open':return function
        def open_source(*args):calls.append(int(args[4]));return function(*args)
        return open_source
    monkeypatch.setattr(sleep_source,'_bound',bound)
    actual=[]
    for tid in (10,20,10):
        actual.append(query(raw,tid))
        query_snapshot(raw,[dict(thread_id=30,start_time_us=0,end_time_us=50000,
            investigation_profile='running')],'numpy')
    assert actual==expected
    assert calls==[3]


@pytest.mark.parametrize('family',['functions','states','wakes'])
def test_new_generation_reopens_session_and_old_facts_remain_owned(raw,family):
    first=query(raw);index=raw['_fact_query_index'];source=index._investigation_session[5]
    before=deepcopy(first)
    raw[family]=dict(raw[family])
    thread='30' if family!='wakes' else '20'
    raw[family][thread]=list(raw[family][thread])
    if family=='functions':raw['functions']['30']=[dict(raw['functions']['30'][0],name='newDecode')]
    second=query(raw)
    assert index._investigation_session[5] is not source
    assert first==before
    if family!='functions':
        assert second==first
        return
    original=first['sleep_investigation']['top_blocker']['result']['sleep_investigation']['top_blocker']['result']
    changed=second['sleep_investigation']['top_blocker']['result']['sleep_investigation']['top_blocker']['result']
    assert original['functions'][0]['name']=='decode'
    assert changed['functions'][0]['name']=='newDecode'


def test_state_only_source_and_concurrent_execution_keep_independent_budgets(raw):
    raw['functions']={}
    expected=query(raw,max_wakeup_nodes=20)
    source=raw['_fact_query_index']._investigation_session[5]
    assert source.contexts==()
    with ThreadPoolExecutor(max_workers=4) as pool:
        values=list(pool.map(lambda _:query(raw,max_wakeup_nodes=20),range(12)))
    assert all(value==expected for value in values)
    assert raw['_fact_query_index']._investigation_session[5] is source
    restricted=query(raw,max_wakeup_nodes=1)
    assert restricted!=expected
    assert query(raw,max_wakeup_nodes=20)==expected


@pytest.mark.parametrize('invalid',['duplicate','position'])
def test_invalid_source_registration_publishes_no_handle(raw,invalid):
    query(raw);session=raw['_fact_query_index']._investigation_session[5]
    graph=session.graph;rows=np.asarray([[10,0,0],[20,1,1]],dtype=np.int64)
    if invalid=='duplicate':rows[1,0]=10
    else:rows[1,1]=99
    opened=_bound(graph.library,'perfsage_investigation_source_open',
        (sleep_source._VP,sleep_source._VP,sleep_source._VP,sleep_source._IP,
         ctypes.c_size_t,ctypes.POINTER(sleep_source._VP)))
    handle=sleep_source._VP(123)
    assert opened(graph._sleep_source,session.query.handle,session.running.handle,
        rows.ctypes.data_as(sleep_source._IP),len(rows),ctypes.byref(handle))==2
    assert handle.value is None
