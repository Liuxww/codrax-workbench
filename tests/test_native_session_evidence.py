"""Selected-scope assembly parity; this is not full migration acceptance."""
import hashlib

import pytest

from perfsage.native_analysis import execute
from perfsage.trace_pipeline_vnext import snapshot,query_snapshot
from perfsage.analysis.rules import analyze_observation
from test_sys_native_facts import capture,sw

BASE=1_000_000_000


def source(tmp_path,kind):
    names={'java':'monitor contention at Reader.java:42','gc':'WaitForGC',
           'network':'getaddrinfo','d':'work','io':'work','runnable':'work','running':'work'}
    rows=[(0,'sched_switch',1,sw(0,1)),(1,'print',1,{'buf':'B|1|'+names[kind]})]
    if kind=='io':rows.append((5,'mm_filemap_add_to_page_cache',1,dict(dev='8:0',ino=42,order=2)))
    if kind!='running':
        state='D' if kind in ('d','io') else 'R' if kind=='runnable' else 'S'
        rows.append((10,'sched_switch',1,sw(1,0,state)))
        if kind in ('d','io'):
            rows.append((11,'sched_blocked_reason',1,dict(pid=1,caller='wait_for_lock+0x10',io_wait=int(kind=='io'))))
        if kind!='runnable':rows.append((90,'sched_wakeup',2,dict(pid=1,success=1)))
        rows.append((91,'sched_switch',1,sw(0,1)))
    rows.extend([(99,'print',1,dict(buf='E')),(100,'sched_switch',1,sw(1,0))])
    return capture(tmp_path/(kind+'.sys'),[(t*1_000_000,k,tid,f) for t,k,tid,f in rows])


def run(path,policy=None,platform='linux'):
    return execute([dict(path=path,identity=path.name,platform=platform)],
        [dict(source=0,tid=1,start_ns=BASE,end_ns=BASE+100_000_000)],policy=policy)['results'][0]


@pytest.mark.parametrize('kind',['running','java','d','io','runnable','gc','network'])
def test_native_selected_evidence_matches_existing_root(tmp_path,kind):
    path=source(tmp_path,kind)
    actual=run(path)
    raw=snapshot(path,hashlib.sha256(path.read_bytes()).hexdigest(),dict(lexer_backend='python'))
    old=query_snapshot(raw,[dict(thread_id=1,start_time_us=BASE//1000,
        end_time_us=(BASE+100_000_000)//1000,analysis_depth='deep')],'cpp')[0]
    hypotheses,_,_=analyze_observation(dict(observation_id='oracle',thread_id=1,start_ns=BASE,
        end_ns=BASE+100_000_000,evidence_refs=[]),old)
    assert actual['states_ns']==old['states_ns']
    assert actual['unknown_ns']==old['unknown_ns']
    assert actual['primary_conclusion']['mechanism']==hypotheses[0]['mechanism']
    assert actual['primary_conclusion']['status']==hypotheses[0]['status']
    assert actual['primary_conclusion']['candidate_impact_ns']==hypotheses[0]['candidate_impact_ns']
    if kind=='java':assert actual['evidence']['java_lock']['caller']=='Reader.java:42'
    if kind=='d':assert actual['evidence']['d_waits'][0]['caller']=='wait_for_lock'
    if kind=='io':assert actual['evidence']['io_files'][0]['file']=='dev 8:0 ino 42'
    if kind=='gc':assert actual['evidence']['gc'][0]['kind']=='gc_completion_wait'
    if kind=='network':
        assert actual['evidence']['network'][0]['mechanism']=='network_dns'
        assert actual['primary_conclusion']['mechanism']=='synchronous_wait'


def test_priority_policy_is_platform_specific(tmp_path):
    path=source(tmp_path,'runnable')
    policy=dict(aosp_low_priority_threshold=119)  # Existing rule requires strictly greater than threshold.
    assert run(path,policy,'aosp')['primary_conclusion']['mechanism']=='priority_insufficiency'
    assert run(path,policy,'harmony')['primary_conclusion']['mechanism']=='cpu_scheduling_delay'


def test_missing_scheduler_cannot_become_supported(tmp_path):
    path=source(tmp_path,'running')
    actual=execute([dict(path=path,identity='one')],
        [dict(source=0,tid=999,start_ns=BASE,end_ns=BASE+100_000_000)])['results'][0]
    assert actual['unknown_ns']==100_000_000
    assert actual['primary_conclusion']['mechanism']=='unknown'
    assert actual['primary_conclusion']['status']=='insufficient'


@pytest.mark.parametrize('field,value',[('max_events',-1),('max_bytes',True),('max_record_bytes',2**64)])
def test_binding_does_not_wrap_invalid_source_budgets(tmp_path,field,value):
    path=source(tmp_path,'running')
    with pytest.raises(ValueError,match=field):
        execute([dict(path=path,identity='one',**{field:value})],
            [dict(source=0,tid=1,start_ns=BASE,end_ns=BASE+1)])


def test_source_roles_and_request_order_survive_native_execution(tmp_path):
    first=source(tmp_path,'running');second=source(tmp_path,'d')
    sources=[dict(path=first,identity='target',dataset_identity='target-A',execution_identity='run-2'),
             dict(path=second,identity='baseline',dataset_identity='base-B',execution_identity='run-1',side=1)]
    windows=[dict(source=index,tid=1,start_ns=BASE,end_ns=BASE+100_000_000) for index in (1,0,1)]
    document=execute(sources,windows);result=document['results']
    assert [r['source_identity'] for r in result]==['baseline','target','baseline']
    assert [r['side'] for r in result]==['baseline','target','baseline']
    assert result[0]['execution_identity']=='run-1'
    assert result[1]['dataset_identity']=='target-A'
    assert result[0]['primary_conclusion']==result[2]['primary_conclusion']
    assert [(m['thread_index_count'],m['window_count']) for m in document['source_metrics']]==[(1,1),(1,2)]


def test_binder_wrapper_transfers_running_to_its_parent(tmp_path):
    rows=[(0,'sched_switch',1,sw(0,1)),(1,'print',1,dict(buf='B|1|parentWork')),
        (2,'print',1,dict(buf='B|1|binder transaction')),(90,'print',1,dict(buf='E')),
        (99,'print',1,dict(buf='E')),(100,'sched_switch',1,sw(1,0))]
    path=capture(tmp_path/'binder.sys',[(t*1_000_000,k,tid,f) for t,k,tid,f in rows])
    primary=run(path)['primary_conclusion']
    assert primary['mechanism']=='function_load'
    assert primary['function']=='parentWork'


def test_subthreshold_running_does_not_use_marker_wall_time(tmp_path):
    path=source(tmp_path,'running')
    primary=run(path,dict(function_load_min_duration_ms=200))['primary_conclusion']
    assert primary['status']=='insufficient'
    assert primary['mechanism']=='unknown'


def test_known_supplementary_function_does_not_replace_primary(tmp_path):
    rows=[(0,'sched_switch',1,sw(0,1)),(1,'print',1,dict(buf='B|1|parentWork')),
        (2,'print',1,dict(buf='B|1|sqlite3_step')),(10,'print',1,dict(buf='E')),
        (99,'print',1,dict(buf='E')),(100,'sched_switch',1,sw(1,0))]
    path=capture(tmp_path/'database.sys',[(t*1_000_000,k,tid,f) for t,k,tid,f in rows])
    actual=run(path)
    assert actual['primary_conclusion']['function']=='parentWork'
    supplementary=actual['evidence']['supplementary']
    assert len(supplementary)==1
    assert {key:supplementary[0][key] for key in ('mechanism','impact_ns','calls','supplementary')}==dict(
        mechanism='database_query',impact_ns=8_000_000,calls=1,supplementary=True)
    assert supplementary[0]['markers'][0]['name']=='sqlite3_step'
    assert supplementary[0]['markers'][0]['evidence_refs']==['trace-line:3']


def test_public_layout_requires_parent_context(tmp_path):
    def collect(parent):
        rows=[(0,'sched_switch',1,sw(0,1)),(1,'print',1,dict(buf='B|1|'+parent)),
            (2,'print',1,dict(buf='B|1|FlushLayoutTask')),(90,'print',1,dict(buf='E')),
            (99,'print',1,dict(buf='E')),(100,'sched_switch',1,sw(1,0))]
        path=capture(tmp_path/(parent.split(':')[0]+'.sys'),[(t*1_000_000,k,tid,f) for t,k,tid,f in rows])
        return run(path)['evidence']['public_mechanisms']
    assert collect('UITaskScheduler::FlushTask')[0]['mechanism']=='oh_ui_layout_execution'
    assert collect('unrelatedParent')==[]
