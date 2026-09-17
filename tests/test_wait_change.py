from copy import deepcopy
from types import SimpleNamespace
from examples.wait_change_fixture import record,scenarios
from perfsage.wait_change import dependency_profile,compare_dependencies,enrich_wait_findings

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
    assert all(p['result_type']=='phenomenon' and not p['root_causes'] and 'verification' not in p for p in result)
    assert len({p['action'] for p in result})==3
