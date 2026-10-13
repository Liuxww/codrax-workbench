from copy import deepcopy
from collections import Counter

import pytest
from perfsage.vnext import cross_frame_anomaly as anomaly
from test_vnext_cross_frame_anomaly import observation, with_normal_controls


@pytest.mark.parametrize('paired',[False,True])
def test_discovery_matches_uncached_facts_with_duplicate_ids(monkeypatch,paired):
    rows=with_normal_controls([observation(str(i),3,6_000_000) for i in range(8)])
    for i,row in enumerate(rows):
        row['result']['functions'].extend([
            dict(row['result']['functions'][0],id=2,name='layout 123',
                 start_ns=row['start_ns']+40_000_000,end_ns=row['start_ns']+70_000_000),
            dict(row['result']['functions'][0],id=3,name='layout 456',
                 start_ns=row['start_ns']-10_000_000,end_ns=row['end_ns']+10_000_000)])
        row['result']['resource_context']={'top_running_threads':[
            {'thread_name':'worker','thread_id':7,'running_ns':i*1_000_000}]}
    rows.append(dict(deepcopy(rows[0]),observation_id=rows[-1]['observation_id']))
    original=deepcopy(rows)
    actual=anomaly.discover(rows,paired)
    monkeypatch.setattr(anomaly,'_AnomalyFacts',lambda:None)
    assert actual==anomaly.discover(rows,paired)
    assert rows==original


def test_function_phase_index_matches_clipping_and_float_arithmetic():
    row=observation('a',3,6_000_000)
    row['result']['functions']=[
        dict(name='layout 123',start_ns=0,end_ns=130_000_000),
        dict(name='layout 456',start_ns=140_000_000,end_ns=250_000_000),
        dict(name='empty',start_ns=190_000_000,end_ns=180_000_000),
        dict(name='zeros',start_ns=0,end_ns=0)]
    facts=anomaly._AnomalyFacts()
    for name in (anomaly.normalize_name('layout 123'),'empty','zeros','missing'):
        assert facts.function_phase(row,name)==anomaly._function_phase(row,name)


def test_repeated_patterns_extract_each_resource_record_once(monkeypatch):
    rows=with_normal_controls([observation(str(i),3,6_000_000) for i in range(8)])
    counts=Counter();original=anomaly._resource_features
    def counted(row):
        counts[id(row)]+=1
        return original(row)
    monkeypatch.setattr(anomaly,'_resource_features',counted)
    for row in rows:
        row['comparison']['resource_delta']={'io_duration_delta_ns':4_000_000,
                                           'interrupt_delta_ns':{'irq':2_000_000}}
    assert len(anomaly.discover(rows,True))>=4
    assert counts and max(counts.values())==1


def test_scope_filter_runs_once_per_scope_not_per_pattern(monkeypatch):
    rows=with_normal_controls([observation(str(i),3,6_000_000) for i in range(8)])
    counts=Counter();original=anomaly._control_scope_matches
    def counted(row,scope):
        counts[(id(row),scope)]+=1
        return original(row,scope)
    monkeypatch.setattr(anomaly,'_control_scope_matches',counted)
    assert len(anomaly.discover(rows,True))==2
    assert max(counts.values())==1


def test_stage_queries_preserve_half_open_bounds_nesting_and_preferred_function():
    row={'start_ns':0,'end_ns':100,'result':{'functions':[
        {'name':'animation','start_ns':0,'end_ns':100},
        {'name':'layout','start_ns':20,'end_ns':40},
        {'name':'measure','start_ns':20,'end_ns':40},
        {'name':'draw','start_ns':40,'end_ns':60},
        {'name':'input','start_ns':60,'end_ns':60},
        {'name':'layout','start_ns':80,'end_ns':70}]}}
    facts=anomaly._AnomalyFacts()
    for stamp in (-1,0,19,20,39,40,59,60,70,80,99,100):
        for preferred in (None,'layout','animation'):
            assert facts.stage(row,stamp,preferred)==anomaly._stage_at(row,stamp,preferred)
