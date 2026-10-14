"""Source-owned persistent frequency facts keep existing collection semantics."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import json
import pickle
import random
from types import SimpleNamespace
import pytest
from perfsage.analysis import frequency_timeline as kernel
from perfsage.analysis.decision_kernel import supports
from perfsage.fact_query_index import FactQueryIndex
from perfsage.trace_pipeline_vnext import _collect_frequency_evidence


@pytest.fixture(autouse=True)
def native_required():
    if not supports('perfsage_frequency_timeline_create'):pytest.skip('frequency timeline kernel unavailable')


def collect(raw,a,b,backend='native',index=None,need=True):
    window=SimpleNamespace(start_ns=a,end_ns=b,policy=SimpleNamespace(need_supply=need),
        runtime=SimpleNamespace(raw=raw,backend=backend,fact_index=index or FactQueryIndex()))
    evidence=SimpleNamespace(resource_context={})
    _collect_frequency_evidence(window,evidence)
    return evidence.resource_context


def test_all_cpu_windows_match_reference_with_duplicates_carry_and_empty_ranges():
    rng=random.Random(987)
    for _ in range(100):
        raw={}
        for name,width in (('cpu_frequencies',3),('cpu_frequency_limits',4)):
            raw[name]={str(cpu):[(stamp,*([rng.choice((None,True,-1,100,200.5))] if width==3 else
                [rng.randrange(100),rng.randrange(200)]),rng.randrange(1000))
                for stamp in sorted(rng.randrange(-10,100) for _ in range(rng.randrange(20)))] for cpu in (2,0,1)}
        original=deepcopy(raw);windows=[(rng.randrange(-10,50),rng.randrange(50,110)),(10,10),(50,60)]
        timeline=kernel.register(raw['cpu_frequencies'],raw['cpu_frequency_limits'])
        actual=timeline.query(windows)
        expected=[collect(raw,a,b,'python') for a,b in windows]
        assert actual==expected and raw==original
        assert json.dumps(actual)==json.dumps(expected) # Scalar types and object key order.


def test_scope_collection_uses_one_query_and_no_per_cpu_point_queries(monkeypatch):
    raw={'cpu_frequencies':{cpu:[(0,100,1),(10,200,2)] for cpu in range(8)},
         'cpu_frequency_limits':{cpu:[(0,0,300,3)] for cpu in range(8)}}
    expected=collect(raw,5,15,'python');index=FactQueryIndex();calls=[]
    bound=kernel._bound
    def tracked(library,name,args):
        function=bound(library,name,args)
        if name!='perfsage_frequency_timeline_query':return function
        def execute(*values):calls.append(values[2]);return function(*values)
        return execute
    monkeypatch.setattr(kernel,'_bound',tracked)
    def forbidden(*args):raise AssertionError('registered collection repeated per-CPU point query')
    monkeypatch.setattr(index,'timeline_prior',forbidden)
    monkeypatch.setattr(index,'timeline_rows',forbidden)
    assert collect(raw,5,15,index=index)==expected
    assert collect(raw,5,15,index=index)==expected and calls==[1,1]


def test_generation_replacement_rebuilds_without_invalidating_previous_query():
    frequencies={0:[(0,100,1)]};limits={};index=FactQueryIndex()
    first=index.frequency_timelines(frequencies,limits,'native')
    assert index.frequency_timelines(frequencies,limits,'native') is first
    frequencies[0]=[(0,200,2)]
    second=index.frequency_timelines(frequencies,limits,'native')
    assert second is not first
    assert first.query([(0,10)])[0]['cpu_frequency_intervals'][0]['frequency']==100
    assert second.query([(0,10)])[0]['cpu_frequency_intervals'][0]['frequency']==200
    restored=pickle.loads(pickle.dumps(index))
    assert restored._frequency_timelines is None


def test_unsorted_fractional_and_out_of_range_inputs_keep_original_path():
    for points in ([(10,100,1),(0,200,2)],[(0.5,100,1)],[(10**18,100,1)]):
        raw={'cpu_frequencies':{0:points},'cpu_frequency_limits':{}}
        assert kernel.register(raw['cpu_frequencies'],{}) is None
        assert collect(raw,0,20)==collect(raw,0,20,'python')
    raw={'cpu_frequencies':{0:[(0,100,1),(10,200,2)]},'cpu_frequency_limits':{}}
    assert collect(raw,0.5,20)==collect(raw,0.5,20,'python')
    assert collect(raw,False,True)==collect(raw,False,True,'python')
    boolean_stamps={'cpu_frequencies':{0:[(False,100,1),(True,200,2)]},'cpu_frequency_limits':{}}
    assert json.dumps(collect(boolean_stamps,0,3))==json.dumps(collect(boolean_stamps,0,3,'python'))


def test_shared_source_supports_concurrent_readers_and_query_failure_cleanup(monkeypatch):
    timeline=kernel.register({0:[(0,100,1),(10,200,2)]},{})
    windows=[(i,i+20) for i in range(30)]
    expected=[timeline.query([window])[0] for window in windows]
    with ThreadPoolExecutor(max_workers=8) as pool:
        actual=list(pool.map(lambda window:timeline.query([window])[0],windows))
    assert actual==expected
    bound=kernel._bound;freed=[]
    def tracked(library,name,args):
        function=bound(library,name,args)
        if name=='perfsage_frequency_timeline_result_free':
            def free(handle):freed.append(bool(handle));return function(handle)
            return free
        if name=='perfsage_frequency_timeline_view':return lambda *values:2
        return function
    monkeypatch.setattr(kernel,'_bound',tracked)
    with pytest.raises(RuntimeError,match='invalid frequency timeline output'):timeline.query([(0,10)])
    assert freed==[True]


def test_unrequested_frequency_has_no_registration_side_effect(monkeypatch):
    index=FactQueryIndex()
    def forbidden(*args):raise AssertionError('unrequested supply registered facts')
    monkeypatch.setattr(index,'frequency_timelines',forbidden)
    assert collect({},0,10,index=index,need=False)==dict(cpu_frequency_points=[],
        cpu_frequency_intervals=[],cpu_frequency_limit_intervals=[])
