from copy import deepcopy
from types import SimpleNamespace
from examples.wait_change_fixture import record,scenarios
from perfsage.wait_change import dependency_profile,compare_dependencies,enrich_wait_findings,_wait_explanation

SIG=['wait','main','RenderWorker']


def test_equal_total_different_states_have_different_directions():
    kinds=[compare_dependencies(dependency_profile(s['target'],SIG),dependency_profile(s['baseline'],SIG))['kind']
           for s in scenarios()]
    assert kinds==['running_increase','runnable_increase','io_increase',
                   'more_waits+running_increase','new_dependency','insufficient_evidence']


def test_slice_gap_does_not_become_zero_state():
    raw=record([('running',4),('runnable',4)])
    raw['raw_facts'][0]['roots'][0]['children'][0]['scheduler_slices'].pop()
    p=dependency_profile(raw,SIG)
    assert p['duration_ms']==8 and p['states_ms'] is None
    assert compare_dependencies(p,dependency_profile(record([('running',4)]),SIG))['kind']=='duration_change_unexplained'


def test_partial_interval_totals_are_consumed_without_fabricating_missing_states():
    target=record([('running',4),('runnable',4)])
    base=record([('running',4)])
    for raw,totals in ((target,{'running':4000,'runnable':4000}),(base,{'running':4000,'runnable':0})):
        node=raw['raw_facts'][0]['roots'][0]['children'][0]
        node['scheduler_slices']=[]; node['scheduler_totals_us']=totals
    t,b=dependency_profile(target,SIG),dependency_profile(base,SIG)
    assert t['states_ms']=={'running':4,'runnable':4}
    assert t['state_basis']==['interval_totals']
    assert compare_dependencies(t,b)['kind']=='runnable_increase'
    assert 'sleep' not in compare_dependencies(t,b)['state_delta_ms']
    target['raw_facts'][0]['roots'][0]['children'][0]['scheduler_totals_us']['running']=9000
    assert dependency_profile(target,SIG)['states_ms'] is None


def test_overlapping_same_thread_dependencies_not_double_counted():
    raw=record([('running',4)])
    duplicate=deepcopy(raw['raw_facts'][0]['roots'][0]['children'][0]); duplicate['node_id']='duplicate'
    raw['raw_facts'][0]['roots'][0]['children'].append(duplicate)
    assert dependency_profile(raw,SIG) is None


def test_states_clipped_to_dependency_window():
    raw=record([('running',8)])
    raw['raw_facts'][0]['roots'][0]['children'][0]['dependency_start_time_us']=2000
    raw['raw_facts'][0]['roots'][0]['children'][0]['dependency_end_time_us']=6000
    p=dependency_profile(raw,SIG)
    assert p['duration_ms']==p['states_ms']['running']==4


def test_public_provider_totals_explain_demo_wait_growth():
    from examples.full_analysis_provider import FullAnalysisProvider
    from perfsage.provider_v2 import ProviderSession
    from perfsage.provider_v2_bridge import ProviderV2Bridge
    from perfsage.trace_context import TraceQuery
    provider=ProviderV2Bridge(ProviderSession(FullAnalysisProvider()))
    profiles=[]
    for side in ('target','baseline'):
        q=TraceQuery(side,{'trace_path_id':side+'-trace-2-0','function_name':'0-4'},'frame_wakeup_tree','traverse',side=side)
        r=provider.query_batch([q])[0]
        profiles.append(dependency_profile(dict(status=r.status,complete=True,raw_facts=r.facts),['wait','地图','TileWorker']))
    change=compare_dependencies(*profiles)
    assert change['kind']=='runnable_increase+sleep_increase'
    assert profiles[0]['duration_ms']==90 and profiles[1]['duration_ms']==8
    assert round(change['state_delta_ms']['runnable'],2)==65.6
    assert change['state_delta_ms']['running']==0
    assert change['causal_claim'] is False


def test_different_mechanisms_split_members_and_do_not_claim_root():
    cache={}; matches={}; evidence=[]
    for i,s in enumerate(scenarios()[:3]):
        t,b=str(i),'b'+str(i)
        cache[('target',t,'frame_wakeup_tree')]=s['target']
        cache[('baseline',b,'frame_wakeup_tree')]=s['baseline']
        matches[t]={'baseline_frame_key':b}
        evidence.append(dict(frame_key=t,signature=SIG,value_us=4000))
    result=enrich_wait_findings([dict(problem_id='p',evidence=evidence,verification={'hit_frame_keys':['0','1','2']})],
        SimpleNamespace(_cache=cache),{'matches':matches},'difference')
    assert len(result)==3
    assert all(p['impact']['affected_frames']==1 and p['impact']['expected_benefit_frames'] is None for p in result)
    assert all(p['result_type']=='phenomenon' and not p['root_causes'] and len(p['verification']['hit_frame_keys'])==1 for p in result)
    assert len({p['action'] for p in result})==3


def test_runnable_is_explained_by_priority_or_same_frame_competition():
    profile={'thread_names':['Worker']}
    priority_observation={'values':[
        {'kind':'priority','name':'svc / Worker','value':60},
        {'kind':'priority','name':'App','value':80},
    ]}
    result=_wait_explanation('runnable_increase',profile,priority_observation,'App')
    assert result['code']=='priority_inversion'
    assert '疑似优先级反转' in result['title']

    competition_observation={'values':[
        {'kind':'running','name':'App','value':7},
        {'kind':'load','name':'system / BusyWorker','value':24},
    ]}
    result=_wait_explanation('runnable_increase',profile,competition_observation,'App')
    assert result['code']=='runnable_unresolved'  # absent own load is not zero
    competition_observation['values'].append({'kind':'load','name':'Worker','value':5})
    result=_wait_explanation('runnable_increase',profile,competition_observation,'App')
    assert result['code']=='cpu_competition'
    assert result['competitors'][0]['thread']=='system / BusyWorker'
    assert result['title']=='Worker等待CPU增加，疑似与system / BusyWorker竞争CPU'


def test_sleep_follows_dependency_tree_to_active_owner():
    profile={'thread_names':['TileWorker'],'upstream_profiles':[{
        'thread_name':'MapDataWorker','thread_id':12,'duration_ms':12,
        'states_ms':{'running':9,'runnable':2,'sleep':1},'children':[],
    }]}
    result=_wait_explanation('sleep_increase',profile,None,'App')
    assert result['code']=='sleep_blocked_by_running'
    assert result['title']=='TileWorker阻塞应用线程：MapDataWorker主要处于Running'


def test_unexplained_scheduler_state_is_not_fabricated_as_root_cause():
    runnable=_wait_explanation('runnable_increase',{'thread_names':['Worker']},None,'App')
    sleeping=_wait_explanation('sleep_increase',{'thread_names':['Worker'],'upstream_profiles':[]},None,'App')
    assert runnable['code']=='runnable_unresolved'
    assert sleeping['code']=='sleep_upstream_missing'
