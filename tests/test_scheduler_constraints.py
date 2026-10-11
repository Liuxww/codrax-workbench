import pytest
from perfsage.next_info import parse_next_info, constraint_context
from perfsage.analysis.scheduler_constraints import scheduler_constraint_causes
from perfsage.analysis.explanations import investigate


def sample():
    return dict(next_info={'10':[(0,'1,4,3,0,0,14',1),(20_000_000,'1,4,3,0,0,14',9)]},
        states={'10':[(0,20_000_000,'runnable',1,9,None)],
                '20':[(0,20_000_000,'running',1,9,0)]},
        cpu_idle_intervals=[dict(cpu=1,start_ns=0,end_ns=20_000_000)])


def finding(raw=None):
    return dict(thread_id=10,start_ns=0,end_ns=20_000_000,
                result=dict(resource_context=constraint_context(raw or sample(),10,0,20_000_000)))


def test_six_field_snapshot_mapping():
    info=parse_next_info('3fff,4,3,0,0,14')
    assert info['allowed_cpus']==list(range(14))
    assert (info['load'],info['sched_group'],info['ices_boost'],info['smt_expel'],info['cgroup_id'])==(4,3,False,0,14)


def test_absent_policy_and_thread_identity_are_noop():
    assert scheduler_constraint_causes({'result':{}})==[]


@pytest.mark.parametrize('token',['0xfff,0,0x0,0','1,4,3,0,0,14,99','0,4,3,0,0',
                                 '1,1025,3,0,0','1,4,99,0,0','1,4,3,2,0','1,x,3,0,0'])
def test_unverified_or_malformed_format_is_not_evidence(token):
    assert parse_next_info(token) is None


def test_observed_restricted_wait_is_not_claimed_as_savings():
    causes=scheduler_constraint_causes(finding())
    assert len(causes)==1 and causes[0]['impact_duration_ms']==20
    assert '不是可节省' in causes[0]['evidence']
    assert causes[0]['investigation_detail']['epochs'][0]['cgroup_id']==14


@pytest.mark.parametrize('change',['no_idle','allowed_idle','unknown_busy','all_allowed','barrier','last_sample'])
def test_policy_alone_never_promoted(change):
    raw=sample()
    if change=='no_idle':raw['cpu_idle_intervals']=[]
    elif change=='allowed_idle':raw['cpu_idle_intervals'][0]['cpu']=0
    elif change=='unknown_busy':raw['states']['20']=[]
    elif change=='all_allowed':raw['next_info']['10']=[(0,'3,4,3,0,0,14',1),(20_000_000,'3,4,3,0,0,14',9)]
    elif change=='barrier':raw['next_info']['10'].insert(1,(10_000_000,'bad',5))
    elif change=='last_sample':raw['next_info']['10']=raw['next_info']['10'][:1]
    assert scheduler_constraint_causes(finding(raw))==[]


def test_half_open_clipping_and_union():
    raw=sample();raw['cpu_idle_intervals']=[dict(cpu=1,start_ns=5_000_000,end_ns=10_000_000)]*2
    f=finding(raw);causes=scheduler_constraint_causes(f)
    assert causes[0]['impact_duration_ms']==5
    assert constraint_context(raw,10,20_000_000,30_000_000)=={}


def test_small_impact_and_non_regressing_comparison_are_silent():
    f=finding()
    assert scheduler_constraint_causes(f,{'mechanism_min_impact_ms':21})==[]
    f['comparison']=dict(status='paired',state_delta_ns={'runnable':0})
    assert scheduler_constraint_causes(f)==[]


def test_common_investigation_path_appends_constraint_explanation():
    f=finding()
    causes=investigate(f,include_existing=False)['causes']
    assert any(c['root_cause_id']=='cpu_affinity_wait' for c in causes)


def test_state_evidence_marks_real_scheduler_block_not_a_function():
    from perfsage.analysis.explanations import mark_explanations
    causes=scheduler_constraint_causes(finding())
    chart={'tracks':[dict(thread_key='10',kind='state',events=[dict(id='wait',name='Runnable',start_ms=0,end_ms=20)])]}
    marked=mark_explanations(chart,0,20_000_000,causes)
    assert marked['evidence_events'][0]['id']=='wait'
    assert len(marked['tracks'])==1


def test_text_parser_preserves_snapshot_and_missing_snapshot_barrier(tmp_path):
    from perfsage.native_trace import TextTraceSession
    from perfsage.trace_pipeline_vnext import snapshot,file_digest,query_snapshot
    p=tmp_path/'info.ftrace'
    p.write_text(' app-10 (10) [000] .... 1.000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=10 next_prio=120 next_info=1,4,3,0,0,14\n'
                 ' app-10 (10) [000] .... 1.010000: sched_switch: prev_comm=app prev_pid=10 prev_prio=120 prev_state=R ==> next_comm=idle next_pid=0 next_prio=120\n'
                 ' idle-0 (0) [000] .... 1.020000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=10 next_prio=120\n')
    session=TextTraceSession(p,lexer_backend='python')
    assert session.next_info[10][0][1]=='1,4,3,0,0,14'
    assert session.next_info[10][1][1]==''
    raw=snapshot(p,file_digest(p))
    assert raw['next_info']['10'][0][1]=='1,4,3,0,0,14'
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=1_000_000,end_time_us=1_020_000)],'python')[0]
    assert not result['resource_context'].get('next_info_epochs')


def test_native_compact_index_keeps_policy_payload_and_barrier(tmp_path):
    from perfsage.native_trace import CompactTraceIndex, build_compact_trace_index,trace_lexer_library
    from perfsage.trace_pipeline_vnext import compact_snapshot
    try:library=trace_lexer_library(True)
    except Exception:pytest.skip('native library unavailable')
    if not hasattr(library,'perfsage_build_trace_index'):pytest.skip('compact ABI unavailable')
    p=tmp_path/'info.ftrace'
    p.write_text(' app-10 (10) [000] .... 1.000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=10 next_prio=120 next_info=1,4,3,0,0,14\n'
                 ' app-10 (10) [000] .... 1.010000: sched_switch: prev_comm=app prev_pid=10 prev_prio=120 prev_state=R ==> next_comm=idle next_pid=0 next_prio=120\n'
                 ' idle-0 (0) [000] .... 1.020000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=10 next_prio=120\n')
    path=tmp_path/'index.bin'
    build_compact_trace_index(p,path)
    with CompactTraceIndex(path) as index:
        raw=compact_snapshot(index,windows=[(1_005_000_000,1_015_000_000)])
    assert raw['next_info']['10'][0][1]=='1,4,3,0,0,14'
    assert raw['next_info']['10'][1][1]==''
