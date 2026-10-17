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






def test_startup_fact_view_preserves_crossing_spans_and_raw_snapshot():
    from perfsage.startup_fact_view import StartupFactView
    spans=[dict(start_us=0,end_us=5),dict(start_us=5,end_us=15),dict(start_us=15,end_us=20)]
    facts={'slices':spans,'states':spans,'_trace_snapshot':{'shared':True}}
    view=StartupFactView(facts).for_startup(dict(start_us=5,complete_us=15))
    assert view['slices']==[spans[1]] and view['slices'][0] is spans[1]
    assert view['_trace_snapshot'] is facts['_trace_snapshot']
