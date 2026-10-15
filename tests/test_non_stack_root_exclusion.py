"""Counters/async markers cannot supply function cost or blocking attribution."""
from copy import deepcopy
import pytest

from perfsage.trace_markers import is_non_stack_marker
from perfsage.analysis import rules
from perfsage.trace_pipeline_vnext import _blocked_leaf, query_snapshot
from perfsage.vnext.population_discovery import _leaf
from perfsage.startup_analysis import describe_startup


def call(identity,name,parent=None,**fields):
    return dict(id=identity,parent_id=parent,name=name,start_ns=0,end_ns=20_000_000,
                complete=True,marker_complete=True,states_ns={'running':20_000_000},**fields)


@pytest.mark.parametrize('marker',[
    {'name':'print C|10|decodeImage|42'}, {'name':'print S|10|decodeImage|42'},
    {'name':'print F|10|decodeImage|42'}, {'name':'H:print: C cpu load'},
    {'name':'C|10|decodeImage|42'}, {'name':'S|10|decodeImage|42'},
    {'name':'F|10|decodeImage|42'}, {'name':'decodeImage','marker_type':'C'},
    {'name':'decodeImage','marker_type':'S'}, {'name':'decodeImage','marker_type':'F'},
    {'name':'decodeImage','async_marker':True}, {'name':'decodeImage','kind':'counter'},
    {'name':'decodeImage','ph':'F'}])
def test_markers_never_supply_exclusive_cost_or_primary_root(marker):
    bad=call(1,'unused');bad.update(marker)
    good=call(2,'realWork');good['end_ns']=12_000_000;good['states_ns']={'running':12_000_000}
    rows=[bad,good];original=deepcopy(rows)
    assert is_non_stack_marker(bad)
    assert [r['name'] for r in rules._exclusive_function_load(rows)]==['realWork']
    observation=dict(observation_id='frame',thread_id=10,start_ns=0,end_ns=20_000_000,evidence_refs=['trace'])
    result=dict(states_ns={'running':20_000_000},unknown_ns=0,functions=rows)
    hypotheses,_,_=rules.analyze_observation(observation,result)
    assert hypotheses[0]['function']=='realWork'
    assert _leaf({'result':result})=='realwork'
    assert _blocked_leaf(rows,0,20_000_000)['name']=='realWork'
    assert rows==original


def test_ignored_wrapper_does_not_remove_real_descendant_cost():
    parent=call(1,'doFrame')
    marker=call(2,'print C|10|load|42',1)
    child=call(3,'realWork',2);child.update(start_ns=2_000_000,end_ns=18_000_000,states_ns={'running':16_000_000})
    loads={r['name']:r for r in rules._exclusive_function_load([parent,marker,child])}
    assert loads['doFrame']['running_ns']==4_000_000 and loads['realWork']['running_ns']==16_000_000
    assert _blocked_leaf([parent,marker,child],0,20_000_000)['name']=='realWork'


def test_marker_only_evidence_is_not_a_function_root_or_java_lock():
    marker=call(1,'print S monitor contention at Reader.java:42')
    assert rules._exclusive_function_load([marker])==[]
    assert _blocked_leaf([marker],0,20_000_000) is None
    sleeping=rules.analyze_observation(dict(observation_id='marker-sleep',thread_id=10,start_ns=0,end_ns=20_000_000),
        dict(states_ns={'sleep':20_000_000},functions=[marker]))[0]
    assert all(row['mechanism']!='java_lock' for row in sleeping)
    assert not is_non_stack_marker({'name':'print Cache'})
    assert not is_non_stack_marker({'name':'FlushLayoutTask'})
    observation=dict(observation_id='marker-only',thread_id=10,start_ns=0,end_ns=20_000_000)
    hypotheses,_,_=rules.analyze_observation(observation,
        dict(states_ns={'running':20_000_000},functions=[marker]))
    assert hypotheses[0]['mechanism']=='unknown' and hypotheses[0]['status']=='insufficient'


def test_cached_sleep_marker_name_and_identity_cannot_bind_a_root():
    marker=call(1,'asyncWork',async_marker=True)
    observation=dict(observation_id='sleep',thread_id=10,start_ns=0,end_ns=20_000_000)
    result=dict(states_ns={'sleep':20_000_000},sleep_investigation=dict(
        segments=[dict(start_ns=0,end_ns=20_000_000)],top_blocker=dict(
            thread_id=20,thread_name='worker',contribution_ns=20_000_000,
            representative_segment=dict(blocked_function='print S|10|fake|42',blocked_function_id=9),
            result=dict(states_ns={'running':20_000_000},functions=[marker]))))
    hypotheses,_,_=rules.analyze_observation(observation,result)
    root=hypotheses[0]
    assert root['status']=='insufficient'
    assert root['sleep_detail']['blocked_function']=='主线程函数'
    assert root['sleep_detail']['blocked_function_id'] is None
    assert root['sleep_detail']['analysis_diagnostic']['complete_function_count']==0


def test_text_trace_query_and_warm_cache_preserve_facts_without_marker_roots(tmp_path):
    from perfsage.trace_pipeline_vnext import run_trace
    def line(stamp,event,body):
        return 'main-10 ( 100) [000] .... %s: %s: %s\n' % (stamp,event,body)
    path=tmp_path/'markers.trace'
    path.write_text(
        line('1.000000','sched_switch','prev_pid=0 prev_state=R ==> next_pid=10')+
        line('1.000001','print','B|10|Choreographer#doFrame 1')+
        line('1.000002','print','S|10|decodeImage|42')+
        line('1.001000','print','B|10|print C|10|fakeCost|1')+
        line('1.002000','print','B|10|realWork')+
        line('1.070000','print','E')+
        line('1.080000','print','C|10|load|99')+
        line('1.099000','print','E')+
        line('1.100000','print','F|10|decodeImage|42')+
        line('1.100001','print','E')+
        line('1.110000','sched_switch','prev_pid=10 prev_state=S ==> next_pid=0'),encoding='utf-8')
    query=dict(thread_id=10,start_time_us=1_000_001,end_time_us=1_100_001,analysis_depth='deep')
    entry=dict(path=str(path),side='target',trace_id='synthetic',queries=[query])
    observation=dict(observation_id='frame',thread_id=10,start_ns=1_000_001_000,end_ns=1_100_001_000)
    results=[]
    for _ in range(2):
        run=run_trace(entry,tmp_path/'cache',backend='python')
        result=run['results'][0];results.append(result)
        assert any(row.get('async_marker') for row in result['functions'])
        hypotheses,_,_=rules.analyze_observation(observation,result)
        assert hypotheses[0]['function']=='realWork'
        assert {row['name'] for row in rules._exclusive_function_load(result['functions'])}=={
            'realWork','Choreographer#doFrame 1'}
    assert results[0]==results[1]
    assert all(row['cache_hit'] for row in run['metrics'] if row['stage'] in ('parse','query'))


def test_actual_query_retains_async_facts_but_root_excludes_them():
    raw=dict(states={'10':[(0,20_000_000,'running',1,2,0)]},thread_names={'10':'main'},
             functions={'10':[call(1,'asyncWork',async_marker=True),call(2,'realWork')]},
             wakes={},priorities={},cpu_frequencies={},cpu_frequency_limits={},blocked_reasons={},
             binder_events=[],io_events=[],interrupts=[],cpu_idle={},quality=[],first_ns=0,last_ns=20_000_000)
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=20000,analysis_depth='deep')],'python')[0]
    assert any(f.get('async_marker') for f in result['functions'])
    assert all(r['name']=='realWork' for r in rules._exclusive_function_load(result['functions']))


def test_startup_features_and_budget_exclude_print_markers():
    row=dict(side='target',startup_id='1',trace_id='trace',application_name='app',trace_path='unused',
             process_id=10,start_us=0,response_us=1000,first_frame_us=100000,complete_us=150000)
    span=dict(id=1,thread_id=10,thread_name='app',process_id=10,thread_role='main',
              name='realWork',path=['realWork'],start_us=2000,end_us=22000,depth=0)
    slices=[span]+[dict(span,id=i+2,name='print '+m+'|10|fakeWork|42',
                       path=['print '+m+'|10|fakeWork|42'],end_us=90000) for i,m in enumerate('CSF')]
    facts=dict(start_us=0,end_us=2200000,diagnostics={},states=[],slices=slices)
    output=describe_startup(row,facts)
    assert {s['name'] for s in output['slices']}=={'realWork'}
    assert all(not is_non_stack_marker(s) for s in output['time_budget'])
    assert len(facts['slices'])==4
