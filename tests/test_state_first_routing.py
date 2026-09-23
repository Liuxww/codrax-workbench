from perfsage.wait_change import analyze_dependency_states
from perfsage.analysis_directions import scan_directions
from perfsage.operation_investigation import state_resource_routes


def node(name,states,children=()):
    return dict(thread_name=name,thread_id=name,start_time_us=0,end_time_us=10000,
                duration_ms=10,states_ms=states,children=list(children))


def test_sleep_recurses_all_branches_and_reuses_state_specific_rules():
    nodes=[node('SleepOwner',{'sleep':10},[
        node('CpuOwner',{'running':8,'runnable':2}),
        node('SleepAgain',{'sleep':10},[node('IoOwner',{'io':7,'d':3})])])]
    observations={'values':[dict(kind='io',name='data.db',thread_name='IoOwner',value=4)]}
    rows=analyze_dependency_states(nodes,observations,path=['App'])
    assert {(r['node']['thread_name'],r['state']) for r in rows}=={
        ('SleepOwner','sleep'),('CpuOwner','running'),('CpuOwner','runnable'),
        ('SleepAgain','sleep'),('IoOwner','io'),('IoOwner','d')}
    io=next(r for r in rows if r['state']=='io')
    assert io['path']==['App','SleepOwner','SleepAgain','IoOwner']
    assert io['analysis_targets']==['io_files']
    assert io['explanation']['io_files']==['data.db']
    d=next(r for r in rows if r['state']=='d')
    assert d['analysis_targets']==['blocking_lock','lock_owner']
    assert d['explanation']['lock_confirmed'] is False
    assert next(r for r in rows if r['state']=='runnable')['analysis_targets']==['thread_priority','cpu_scheduling']


def test_supply_drop_without_running_increase_does_not_trigger_function_route():
    data=dict(target_by_key={'t':{'running_time':5,'mean_supply':.1}},
              baseline_by_key={'b':{'running_time':5,'mean_supply':.9}},
              target_jank=[],baseline_jank=[],matches={'t':{'baseline_frame_key':'b'}})
    assert not any(r['measurements'] for r in scan_directions(data,'difference'))


def test_resources_only_deepen_the_corresponding_increased_state():
    base=dict(trace_path_id='b',function_name='f',running_time=5,runnable_time=1,io_cost=0,interrupt_sleep_time=0)
    target=dict(base,trace_path_id='t',running_time=5,runnable_time=6)
    data=dict(target_by_key={'t::f':target},target_jank=[],baseline_jank=[])
    assert state_resource_routes('load',['t::f'],data,[base])=={'frame_wakeup_tree':['t::f']}
    assert not state_resource_routes('io',['t::f'],data,[base])
    assert not state_resource_routes('caller',['t::f'],data,[base])
    target['io_cost']=5
    assert state_resource_routes('io',['t::f'],data,[base])=={'frame_wakeup_tree':['t::f']}


def test_missing_upstream_stays_unresolved():
    result=analyze_dependency_states([node('Missing',{'sleep':10})],None)
    assert result[0]['status']=='upstream_missing'


def test_sleep_increase_with_unchanged_running_only_routes_wakeup():
    from test_operation_first import dataset, prepared
    from perfsage.operation_investigation import directions, seeds
    data=dataset(count=4,janks=2)
    for side in ('target','baseline'):
        for table in ('frames','jank_frames'):
            for row in data[side][table]:
                row.update(running_time=5,rt_running_time=0,sleep_time=100 if side=='target' else 0)
    data=prepared(data)
    plans=seeds(data,{},directions(data,'difference'))
    assert {p['evidence_plan']['fact_type'] for p in plans}=={'frame_wakeup_tree'}


def test_recursive_running_branches_drive_actual_thread_queries():
    from types import SimpleNamespace
    from perfsage.thread_work_followup import inspect_thread_work
    class Provider:
        def __init__(self): self.calls=[]
        def extract_thread(self,**request):
            self.calls.append(request)
            return {'function_trees':[]}
    provider=Provider()
    routes=analyze_dependency_states([node('A',{'running':3}),node('B',{'running':5}),node('C',{'io':7})],None)
    finding={'evidence':[dict(frame_key='f',wait_explanation={'code':'sleep_blocked_by_io','state_analysis':routes})]}
    inspect_thread_work([finding],SimpleNamespace(trace_provider=provider),{'target_by_key':{'f':{'trace_path_id':'trace'}}})
    assert {r['thread_id'] for r in provider.calls}=={'A','B'}
