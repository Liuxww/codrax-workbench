"""Source-owned indexes, bounded concurrency and ordered startup projection."""
from pathlib import Path
from copy import deepcopy
from threading import Barrier, Lock,Event
from types import SimpleNamespace

from perfsage import startup_pipeline as pipeline
from perfsage.trace_pipeline_vnext import query_snapshot
from test_startup_wait_analysis import fixture


def test_loaded_snapshot_reuses_query_operators(monkeypatch,tmp_path):
    _,facts=fixture();raw=facts['_trace_snapshot']
    raw['first_ns']=0
    queries=[dict(thread_id=10,start_time_us=0,end_time_us=10000,
                  analysis_depth='shallow',investigation_profile='none'),
             dict(thread_id=10,start_time_us=0,end_time_us=20000,
                  analysis_depth='deep',investigation_profile='sleep')]
    expected=query_snapshot(deepcopy(raw),queries,'python')
    source=dict(status='observed',format='text_ftrace',sha256='a'*64)
    monkeypatch.setattr(pipeline,'scan',lambda *a,**k:[SimpleNamespace(to_dict=lambda:source)])
    class Cache:
        def __init__(self,*args):pass
        def run(self,*args):return SimpleNamespace(value=raw,cache_hit=False)
    monkeypatch.setattr(pipeline,'StageCache',Cache)
    loaded,_=pipeline._parse_cached(tmp_path/'capture.ftrace',tmp_path/'cache')
    assert loaded['_trace_snapshot'] is raw and raw['_query_index_owned'] is True
    first=query_snapshot(raw,queries,'python')
    index=raw['_fact_query_index']
    operators=dict(index._operators)
    assert operators
    second=query_snapshot(raw,queries,'python')
    assert first==second==expected
    assert all(index._operators[key][4] is value[4] for key,value in operators.items())


def test_distinct_sources_use_private_runtime_views(monkeypatch,tmp_path):
    barrier=Barrier(2);lock=Lock();active=set();sequence=[]
    owner={};other={}
    facts_a={'_trace_snapshot':owner};facts_alias={'_trace_snapshot':owner}
    facts_b={'_trace_snapshot':other}
    rows=[dict(trace_path=str(tmp_path/name),startup_id=name) for name in ('a','alias','b')]
    facts={str(Path(row['trace_path']).resolve()):value
           for row,value in zip(rows,(facts_a,facts_alias,facts_b))}
    def describe(row,value):
        key=id(value['_trace_snapshot'])
        with lock:
            assert key not in active
            active.add(key);sequence.append(row['startup_id'])
        if row['startup_id']!='alias':barrier.wait(timeout=5)
        with lock:active.remove(key)
        return dict(startup_id=row['startup_id'])
    monkeypatch.setattr(pipeline,'describe_startup',describe)
    output=list(pipeline._describe_records(rows,facts,2))
    assert [(i,result['startup_id']) for i,result,error in sorted(output)]==[(0,'a'),(1,'alias'),(2,'b')]
    assert sequence.index('a')<sequence.index('alias')


def test_independent_launches_in_same_trace_overlap_without_copying_records(monkeypatch,tmp_path):
    barrier=Barrier(2)
    functions={'10':[{'name':'shared'}]}
    raw={'functions':functions}
    source={'_trace_snapshot':raw}
    rows=[dict(trace_path=str(tmp_path/'same'),startup_id=str(i)) for i in range(2)]
    seen=[]
    def describe(row,value):
        private=value['_trace_snapshot']
        assert private is not raw and private['functions'] is functions
        assert '_startup_wait_query_cache' not in value
        value['_startup_wait_query_cache']={'own':row['startup_id']}
        seen.append(private['_fact_query_index'])
        barrier.wait(timeout=5)
        return dict(startup_id=row['startup_id'])
    monkeypatch.setattr(pipeline,'describe_startup',describe)
    output=list(pipeline._describe_records(rows,{str((tmp_path/'same').resolve()):source},2))
    assert len(output)==2 and seen[0] is not seen[1]
    assert '_startup_wait_query_cache' not in source


def test_startup_fact_view_preserves_crossing_spans_and_raw_snapshot():
    from perfsage.startup_fact_view import StartupFactView
    spans=[dict(start_us=0,end_us=5),dict(start_us=5,end_us=15),dict(start_us=15,end_us=20)]
    facts={'slices':spans,'states':spans,'_trace_snapshot':{'shared':True}}
    view=StartupFactView(facts).for_startup(dict(start_us=5,complete_us=15))
    assert view['slices']==[spans[1]] and view['slices'][0] is spans[1]
    assert view['_trace_snapshot'] is facts['_trace_snapshot']


def test_slow_first_launch_does_not_prevent_refilling_idle_worker(monkeypatch,tmp_path):
    released=Event()
    rows=[dict(trace_path=str(tmp_path/'same'),startup_id=str(i)) for i in range(3)]
    def describe(row,facts):
        if row['startup_id']=='0':assert released.wait(5)
        if row['startup_id']=='2':released.set()
        return row
    monkeypatch.setattr(pipeline,'describe_startup',describe)
    result=list(pipeline._describe_records(rows,{str((tmp_path/'same').resolve()):{}},2))
    assert sorted(index for index,_,_ in result)==[0,1,2]


def test_per_startup_failure_does_not_drop_other_instances(monkeypatch,tmp_path):
    rows=[dict(trace_path=str(tmp_path/'same'),startup_id=name) for name in ('bad','good')]
    facts={str((tmp_path/'same').resolve()):{}}
    def describe(row,value):
        if row['startup_id']=='bad':raise ValueError('bad interval')
        return row
    monkeypatch.setattr(pipeline,'describe_startup',describe)
    output=list(pipeline._describe_records(rows,facts,4))
    assert output[0]==(0,None,'bad interval')
    assert output[1]==(1,rows[1],None)
