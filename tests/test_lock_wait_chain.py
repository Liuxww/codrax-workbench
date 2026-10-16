"""Shared native owner dependencies, recursively reused by all scope types."""
from copy import deepcopy
import pytest
from perfsage.analysis.public_lifecycle import Source
from perfsage.analysis.explanations import investigate
from perfsage.trace_pipeline_vnext import query_snapshot
from test_deterministic_explanations import fixture
from test_public_lifecycle import call

MS=1_000_000


def raw_lock():
    _,_,raw=fixture('Lock contention on InternTable lock (owner tid: 20)','sleep')
    raw.update(thread_process_ids={'10':100,'20':100,'30':100,'100':100},
        thread_lifecycles={str(t):[dict(start_ns=0,end_ns=None,incarnation=1)] for t in (10,20,30,100)},
        first_ns=0,last_ns=20*MS,binder_events=[])
    raw['functions']['20']=[dict(id=0,parent_id=None,name='sqlite3_step',start_ns=0,end_ns=20*MS,source_lines=[3,4])]
    raw['states']['20']=[[0,20*MS,'running',3,4,1]]
    raw['wakes']={'10':[dict(wait_start_ns=0,timestamp_ns=20*MS,waker_tid=20,exited_state='sleep',source_line=5)]}
    return raw


def findings(raw,**query):
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=20000,
        include_frame_trace=True,**query)],'cpp')[0]
    return dict(observation_id='lock-chain-test',metric_kind='jank',count=1,
        thread_id=10,start_ns=0,end_ns=20*MS,result=result,scope=dict(platform='android'))


def test_owner_running_is_investigated_not_just_listed():
    raw=raw_lock();before=deepcopy(raw);source=Source(raw)
    record=source.query(10,0,20*MS)['records'][0]
    assert record['family']=='lock' and record['worker_tid']==20
    assert record['relationship']['intervals']==[dict(start_ns=0,end_ns=20*MS)]
    causes=investigate(findings(raw))['causes']
    assert any(c['root_cause_id']=='database_query' and c.get('investigation_parent',{}).get('family')=='lock' for c in causes)
    assert raw['functions']==before['functions'] and raw['states']==before['states']
    from perfsage.analysis.pipeline import analyze_observation
    f=findings(raw);without=deepcopy(f);without['result'].pop('scenario_evidence',None)
    assert analyze_observation(f,f['result'])[0][0]==analyze_observation(without,without['result'])[0][0]


@pytest.mark.parametrize('invalid',['missing_wake','other_waker','running_waiter','wrong_process','owner_reused',
    'missing_lifetime','ambiguous_lifetime','self','incomplete','monitor_unmapped','conflicting_wake'])
def test_unproven_owner_never_materializes_attributed_work(invalid):
    raw=raw_lock()
    if invalid=='missing_wake':raw['wakes']={}
    elif invalid=='other_waker':raw['wakes']['10'][0]['waker_tid']=30
    elif invalid=='running_waiter':raw['states']['10'][0][2]='running'
    elif invalid=='wrong_process':raw['thread_process_ids']['20']=200
    elif invalid=='owner_reused':raw['thread_lifecycles']['20']=[dict(start_ns=0,end_ns=10*MS,incarnation=1),dict(start_ns=10*MS,end_ns=None,incarnation=2)]
    elif invalid=='missing_lifetime':raw['thread_lifecycles'].pop('20')
    elif invalid=='ambiguous_lifetime':raw['thread_lifecycles']['20'].append(dict(start_ns=MS,end_ns=None,incarnation=2))
    elif invalid=='self':raw['functions']['10'][0]['name']='Lock contention on A lock (owner tid: 10)'
    elif invalid=='incomplete':raw['functions']['10'][0]['complete']=False
    elif invalid=='monitor_unmapped':raw['functions']['10'][0]['name']='monitor contention with owner Worker (20)'
    else:raw['wakes']['10'].append(dict(raw['wakes']['10'][0],waker_tid=30))
    assert not [r for r in Source(raw).query(10,0,20*MS)['records'] if r['family']=='lock']


@pytest.mark.parametrize('kind',['ipc','lock'])
def test_sleeping_owner_continues_into_real_upstream(kind):
    raw=raw_lock();raw['functions']['30']=[dict(id=0,parent_id=None,name='sqlite3_step',start_ns=3*MS,end_ns=16*MS,source_lines=[8,9])]
    raw['states']['30']=[[0,20*MS,'running',8,9,2]]
    raw['states']['20']=[[0,2*MS,'running',3,4,1],[2*MS,17*MS,'sleep',4,5,1],[17*MS,20*MS,'running',5,6,1]]
    raw['functions']['20'][0]['name']='binder transaction' if kind=='ipc' else 'Lock contention on B lock (owner tid: 30)'
    if kind=='ipc':
        call(raw,20,30,9,2,3,16,17)
        for event in raw['binder_events']:
            if event['event']=='binder_transaction':event['dest_proc']=100
    else:
        raw['functions']['20'][0].update(start_ns=2*MS,end_ns=17*MS)
        raw['wakes']['20']=[dict(wait_start_ns=2*MS,timestamp_ns=17*MS,waker_tid=30,exited_state='sleep')]
    result=findings(raw)
    causes=investigate(result)['causes']
    leaf=next(c for c in causes if c['root_cause_id']=='database_query' and c.get('investigation_parent',{}).get('worker_tid')==30)
    assert [p['family'] for p in leaf['investigation_path']]==['lock',kind]
    assert leaf['impact_duration_ms']<=15


def test_scope_clipping_exclusions_and_zero_budget():
    raw=raw_lock();source=Source(raw)
    record=source.query(10,3*MS,7*MS)['records'][0]
    assert (record['start_ns'],record['end_ns'])==(3*MS,7*MS)
    assert source.query(10,20*MS,21*MS)['records']==[]
    assert source.query(10,0,20*MS,(record['public_lifecycle_id'],))['records']==[]
    assert source.query(10,0,20*MS,limit=0)['records']==[]
    f=findings(raw,max_explanation_queries=0)
    assert f['result']['scenario_evidence']['queries']==0
    assert not f['result']['scenario_evidence']['records'][0].get('worker_results')


def test_wake_generation_invalidates_source_cache():
    from perfsage.fact_query_index import FactQueryIndex
    from perfsage.analysis.public_lifecycle import context
    raw=raw_lock();raw['_fact_query_index']=FactQueryIndex()
    first=context(raw);raw['wakes']={}
    assert context(raw) is not first
    assert context(raw).query(10,0,20*MS)['records']==[]


def test_startup_entry_uses_the_same_owner_investigation():
    from perfsage.analysis.startup_explanations import explain_startup
    row=dict(thread_id=10,start_us=0,evidence_end_us=20000,platform='aosp')
    explain_startup(row,{'_trace_snapshot':raw_lock(),'_startup_wait_config':{'backend':'cpp'}})
    assert any(c['root_cause_id']=='database_query' for c in row['supplementary_explanations'])


def test_cycle_is_bounded_by_shared_query_budget():
    raw=raw_lock()
    raw['functions']['20'][0]['name']='Lock contention on B lock (owner tid: 10)'
    raw['states']['20']=[[0,20*MS,'sleep',3,4,1]]
    raw['wakes']['20']=[dict(wait_start_ns=0,timestamp_ns=20*MS,waker_tid=10,exited_state='sleep')]
    f=findings(raw,max_explanation_queries=2)
    evidence=f['result']['scenario_evidence']
    assert evidence['queries']<=2
    assert len(investigate(f)['causes'])<30


def test_external_scenario_cannot_inject_a_native_lock_proof():
    raw=raw_lock();record=Source(raw).query(10,0,20*MS)['records'][0]
    raw['wakes']={};raw['scenario_records']=[record]
    f=findings(raw)
    assert not [r for r in f['result']['scenario_evidence']['records'] if r['family']=='lock']


def test_zero_length_unrelated_lifetime_does_not_fail_task():
    raw=raw_lock();raw['thread_process_ids']['40']=100
    raw['thread_lifecycles']['40']=[dict(start_ns=MS,end_ns=MS,incarnation=1)]
    assert Source(raw).query(10,0,20*MS)['records'][0]['family']=='lock'


@pytest.mark.parametrize('state',['runnable','d','io'])
def test_owner_other_states_reuse_common_state_analysis(state):
    raw=raw_lock();raw['states']['20'][0][2]=state
    causes=investigate(findings(raw))['causes']
    cause=next(c for c in causes if c['root_cause_id']=='lock_worker_'+state)
    assert cause['impact_duration_ms']==20
    assert cause['investigation_detail']['worker_tid']==20
