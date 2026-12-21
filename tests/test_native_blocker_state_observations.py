"""Bounded blocker facts through the production unit API, without call markers."""
import hashlib
import pytest
from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config,_source
from test_native_priority_semantics import _trace,_finding


def trace(path,kind='io',*,start=.999,wake=1.050,file=False):
    _trace(path,waiting=20,worker=20)
    rows=path.read_text(encoding='utf8').splitlines()
    rows=[row for row in rows if not ('0.999000000:' in row and 'CookieMonsterCl-20' in row) and
          not ('1.080000000:' in row and 'next_pid=20' in row)]
    if kind=='running' or file:
        rows.append('wk-20 ( 20) [001] .... %.9f: sched_switch: prev_pid=90 prev_prio=40 prev_state=R ==> next_pid=20 next_prio=20'%(start if kind=='running' else .999))
    if kind!='running':
        if file:start=1.020
        rows.append('wk-20 ( 20) [001] .... %.9f: sched_switch: prev_pid=20 prev_prio=20 prev_state=D ==> next_pid=90 next_prio=40'%start)
        if kind=='io':rows.append('busy-90 ( 90) [001] .... %.9f: sched_blocked_reason: pid=20 iowait=1 caller=io_schedule'%(start+.000001))
        if file:rows.append('wk-20 ( 20) [001] .... 1.019000000: mm_filemap_add_to_page_cache: dev 123:456 ino 0x123 page=abc pfn=1 ofs=0')
        rows.extend(['busy-90 ( 90) [001] .... %.9f: sched_wakeup: pid=20 prio=20 success=1 target_cpu=1'%wake,
            'busy-90 ( 90) [001] .... %.9f: sched_switch: prev_pid=90 prev_prio=40 prev_state=R ==> next_pid=20 next_prio=20'%(wake+.000001)])
    rows.sort(key=lambda row:float(row.split(' .... ')[1].split(':',1)[0]))
    path.write_text('\n'.join(rows)+'\n',encoding='utf8');return path


def execute(root,path,*,constraints=None,budget=None,cancelled=None):
    text=path.read_text(encoding='utf8')
    if 'Choreographer#doFrame 9' not in text:
        path.write_text('com.example.guest10-10 (10) [000] .... 0.997000000: print: B|10|Choreographer#doFrame 9\n'
            'com.example.guest10-10 (10) [000] .... 0.998000000: print: E\n'+text,encoding='utf8')
    config=_config();config['frame_platform']='aosp'
    if constraints is not None:config['constraints']=constraints
    if budget:config['budgets'].update(budget)
    descriptor=_source('blocker-state',path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    manifest=dict(run_id='blocker-state',config=config,sources=[descriptor],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'blocker-state','blocker-state',native_unit.implementation_identity())
    request['input_assets']=[dict(descriptor,cache_directory=str(root/'facts'))]
    outcome=native_unit.execute(request,**({} if cancelled is None else dict(cancelled=cancelled)))
    return next(f for f in outcome['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==10)


def child(finding):return finding['sleep_investigation']['top_blocker']['result']
def root(finding):return finding['primary_conclusion']['sleep_detail']['root_cause']


def test_io_without_file_remains_existing_measured_wait(tmp_path):
    finding=execute(tmp_path,trace(tmp_path/'io.ftrace',wake=1.080));value=child(finding)
    assert not value['functions']
    assert value['primary_conclusion']['mechanism']=='io_blocking'
    assert value['primary_conclusion']['status']=='supported'
    assert value['primary_conclusion']['io_detail']['file'] is None
    assert root(finding)['status']=='supported'


def test_mixed_scope_keeps_both_observations_and_parent_contribution(tmp_path):
    finding=execute(tmp_path,trace(tmp_path/'mixed.ftrace'));value=child(finding)
    observation=value['blocker_state_observation']
    assert observation['scheduler_selection_ref']=='native_scheduler_selection'
    assert observation['selected_states']==['io','running']
    assert [(row['state'],row['observed_ns']) for row in observation['components']]==[('io',48_000_000),('running',39_999_000)]
    assert observation['summary']=='IO等待、CPU执行'
    assert observation['causal_claim'] is False
    assert finding['primary_conclusion']['sleep_detail']['blocker_state_observation']==observation
    assert finding['primary_conclusion']['sleep_detail']['contribution_ns']<=88_000_000
    assert root(finding)['mechanism']=='io_blocking'  # precise observed IO remains primary


def test_tiny_unknown_does_not_disable_observed_io(tmp_path):
    finding=execute(tmp_path,trace(tmp_path/'tiny.ftrace',start=1.002029167));value=child(finding)
    # Trace timestamps are truncated to microseconds at ingestion.
    assert value['query_coverage']['complete'] is False and value['unknown_ns']==29_000
    assert value['primary_conclusion']['status']=='supported'
    assert value['primary_conclusion']['io_detail']['impact_duration_ns']==47_971_000
    assert root(finding)['status']=='supported'
    assert value['blocker_state_observation']['coverage']['unknown_ns']==29_000


def test_complete_running_without_calls_shares_thread_high_load(tmp_path):
    finding=execute(tmp_path,trace(tmp_path/'running.ftrace','running'));value=child(finding)
    assert value['query_coverage']['complete'] and not value['functions']
    primary=value['primary_conclusion']
    assert primary['mechanism']=='thread_high_load' and primary['status']=='supported'
    assert primary['function'] is None and primary['function_detail'] is None
    assert primary['causal_claim'] is False and primary['impact_duration_ns']==88_000_000
    assert primary['observed_work_ns']==88_000_000
    assert value['blocker_state_observation']['summary']=='CPU执行'
    assert root(finding)['root_cause_display']['title']==primary['title']
    title=finding['primary_conclusion']['root_cause_display']['title']
    assert title.endswith('线程高负载')


def test_d_without_lock_is_observed_wait_never_supported_lock(tmp_path):
    finding=execute(tmp_path,trace(tmp_path/'d.ftrace','d'));value=child(finding)
    assert not (value['primary_conclusion']['mechanism']=='lock_contention' and value['primary_conclusion']['status']=='supported')
    observation=value['blocker_state_observation']
    assert observation['components'][0]['label']=='不可中断阻塞等待'
    assert '锁竞争' not in observation['summary']
    title=finding['primary_conclusion']['root_cause_display']['title']
    assert '锁竞争' not in title


def test_large_unknown_never_claims_complete_scope_or_high_load(tmp_path):
    finding=execute(tmp_path,trace(tmp_path/'gap.ftrace',start=1.070,wake=1.080));value=child(finding)
    assert value['query_coverage']['complete'] is False
    assert value['unknown_ns']==68_000_000
    observation=value['blocker_state_observation']
    assert observation['coverage']['complete'] is False and observation['coverage']['unknown_ns']==68_000_000
    assert sum(row['observed_ns'] for row in observation['components'])<=20_000_000
    assert value['primary_conclusion']['mechanism']!='thread_high_load'


def test_existing_device_inode_identity_is_retained_without_filename(tmp_path):
    value=child(execute(tmp_path,trace(tmp_path/'file.ftrace',wake=1.080,file=True)))
    detail=value['primary_conclusion']['io_detail']
    assert '123:456' in str(detail) and '0x123' in str(detail)
    observed=value['blocker_state_observation']['components']
    assert any('123:456' in str(row.get('io_detail')) and '0x123' in str(row.get('io_detail')) for row in observed if row['state']=='io')


def test_excluded_io_is_not_promoted_by_fallback(tmp_path):
    value=child(execute(tmp_path,trace(tmp_path/'excluded.ftrace',start=1.002029167),constraints=dict(exclude_mechanisms=['io_blocking'])))
    assert not(value['primary_conclusion']['mechanism']=='io_blocking' and value['primary_conclusion']['status']=='supported')
    observation=value.get('blocker_state_observation') or {}
    assert not any(row['state']=='io' for row in observation.get('components',[]))


def test_thread_constraint_and_zero_depth_do_not_start_fallback_investigation(tmp_path):
    path=trace(tmp_path/'guard.ftrace')
    finding=execute(tmp_path,path,constraints=dict(allowed_thread_ids=[10]))
    assert not (finding.get('primary_conclusion',{}).get('sleep_detail') or {}).get('blocker_state_observation')
    other=tmp_path/'depth';other.mkdir()
    finding=execute(other,path,budget=dict(max_wakeup_depth=0))
    assert not (finding.get('primary_conclusion',{}).get('sleep_detail') or {}).get('blocker_state_observation')


def test_incomplete_running_keeps_measured_high_load(tmp_path):
    value=child(execute(tmp_path,trace(tmp_path/'partial-running.ftrace','running',start=1.050)))
    assert value['query_coverage']['complete'] is False and value['unknown_ns']==48_000_000
    assert value['primary_conclusion']['mechanism']=='thread_high_load'
    observation=value['blocker_state_observation']
    assert observation['coverage']['complete'] is False and observation['summary']=='CPU执行'
    assert observation['components'][0]['observed_ns']==40_000_000


def test_real_work_function_precedes_thread_fallback(tmp_path):
    path=trace(tmp_path/'work.ftrace','running')
    rows=path.read_text(encoding='utf8').splitlines()+[
        'wk-20 ( 20) [001] .... 1.003000000: print: B|20|knownCompute',
        'wk-20 ( 20) [001] .... 1.089000000: print: E|20']
    rows.sort(key=lambda row:float(row.split(' .... ')[1].split(':',1)[0]))
    path.write_text('\n'.join(rows)+'\n',encoding='utf8')
    finding=execute(tmp_path,path);value=child(finding)
    assert value['primary_conclusion']['mechanism']=='function_load'
    assert value['primary_conclusion']['function']=='knownCompute'
    assert value['primary_conclusion']['status']=='supported'
    assert not value.get('blocker_state_observation')


def test_explicit_thread_high_load_exclusion_survives_shared_fallback(tmp_path):
    value=child(execute(tmp_path,trace(tmp_path/'excluded-work.ftrace','running'),
        constraints=dict(exclude_mechanisms=['thread_high_load'])))
    assert value['primary_conclusion']['mechanism']!='thread_high_load'
    assert not any(row['state']=='running' for row in (value.get('blocker_state_observation') or {}).get('components',[]))


def test_pre_cancel_then_restore_keeps_the_same_bounded_scope(tmp_path):
    path=trace(tmp_path/'cancel.ftrace')
    with pytest.raises(native_unit.NativeUnitCancelled):execute(tmp_path,path,cancelled=lambda:True)
    finding=execute(tmp_path,path);value=child(finding)
    assert value['primary_conclusion']['status']=='supported'
    assert value['blocker_state_observation']['coverage']['requested_ns']==88_000_000


def test_disjoint_contribution_ranges_do_not_treat_bounding_gaps_as_missing(tmp_path):
    path=trace(tmp_path/'disjoint.ftrace','running')
    rows=path.read_text(encoding='utf8').splitlines()+[
        'wk-20 ( 20) [001] .... 1.040000000: sched_wakeup: pid=10 prio=20 success=1 target_cpu=0',
        'other-40 ( 40) [000] .... 1.042000000: sched_switch: prev_pid=40 prev_prio=40 prev_state=R ==> next_pid=10 next_prio=20',
        'com.example.guest10-10 ( 10) [000] .... 1.052000000: sched_switch: prev_pid=10 prev_prio=20 prev_state=S ==> next_pid=40 next_prio=40']
    rows.sort(key=lambda row:float(row.split(' .... ')[1].split(':',1)[0]))
    path.write_text('\n'.join(rows)+'\n',encoding='utf8')
    value=child(execute(tmp_path,path))
    assert value['query_coverage']['complete'] and value['query_coverage']['requested_ns']==76_000_000
    assert value['end_ns']-value['start_ns']==88_000_000
    assert value['primary_conclusion']['mechanism']=='thread_high_load'
    observation=value['blocker_state_observation']
    assert observation['range_count']==2 and observation['coverage_basis']=='exact_dependency_contribution_ranges'
    assert observation['components'][0]['observed_ns']==76_000_000
