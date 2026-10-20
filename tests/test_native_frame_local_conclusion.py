"""Synthetic legal ftrace through actual native unit and report projections."""
from copy import deepcopy
from pathlib import Path
import pytest
from test_native_frame_report_parity import execute
from test_native_parallel_1_sources_scopes import _source
from perfsage.vnext.legacy_report_adapter import adapt


def trace(path, *, leaf=False, runnable=False, partial=False):
    rows=[]
    def event(stamp,tid,name,body):
        rows.append((stamp,'%s-%d (%d) [000] .... %.9f: %s\n' % (name,tid,tid,stamp,body)))
    if not partial:
        event(.99,0,'swapper','sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    else:
        event(.99,0,'swapper','sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=worker next_pid=200 next_prio=120')
    event(1,100,'com.example.app','print: B|100|Choreographer#doFrame 42')
    if leaf:event(1.001,100,'com.example.app','print: B|100|measure')
    if runnable:
        event(1.002,100,'com.example.app','sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=R ==> next_comm=worker next_pid=200 next_prio=120')
        event(1.098,200,'worker','sched_switch: prev_comm=worker prev_pid=200 prev_prio=120 prev_state=S ==> next_comm=com.example.app next_pid=100 next_prio=120')
    if partial:
        event(1.05,200,'worker','sched_switch: prev_comm=worker prev_pid=200 prev_prio=120 prev_state=S ==> next_comm=com.example.app next_pid=100 next_prio=120')
    if leaf:event(1.099,100,'com.example.app','print: E')
    event(1.1,100,'com.example.app','print: E')
    event(1.11,100,'com.example.app','sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path.write_text(''.join(row for _,row in sorted(rows)),encoding='utf8')
    return path


@pytest.mark.parametrize('case,eligible,mechanism',[
    ('uninstrumented',True,'thread_high_load'),('leaf',False,None),
    ('runnable',False,None),('partial',False,None)])
def test_actual_native_scope_and_report_keep_observation_separate(tmp_path,case,eligible,mechanism):
    path=trace(tmp_path/(case+'.ftrace'),leaf=case=='leaf',runnable=case=='runnable',partial=case=='partial')
    analysis=execute(tmp_path,[_source('s',path,platform='guest')],'guest')
    row=next(f for f in analysis['findings'] if f.get('metric_kind')=='jank' and f.get('side')=='target')
    local=row['frame_local_conclusion']
    print(dict(case=case,source_status=(row.get('source_status') or {}).get('status'),
        eligible=local['eligible'],reason=local['reason'],states=row.get('states_ns')))
    assert local['eligible'] is eligible, dict(source_status=row.get('source_status'),
        states=row.get('states_ns'),local=local)
    if eligible:
        assert local['conclusion']['mechanism']==mechanism
        assert local['conclusion']['function'] is None
        assert local['observed_running_ns']==100_000_000
        assert local['causal_claim'] is False and local['regression_impact_ns'] is None
    if case=='leaf':
        assert row['hypotheses'][0]['status']=='supported'
        assert row['hypotheses'][0]['function']=='measure'
        assert local['reason']=='published_cause_has_priority'
    if case=='runnable':
        assert row['states_ns']['runnable']>row['states_ns']['running']
        assert local['reason'] in ('running_not_selected_or_below_threshold','published_cause_has_priority')
    if case=='partial':
        assert row['unknown_ns']>0 and local['reason']=='scope_coverage_incomplete'
    before=deepcopy(analysis)
    report=adapt(analysis)
    frame=next(f for f in report['frame']['items'] if f['frame_key']==row['observation_id'])
    assert ('frame_local_observation' in frame['target']) is eligible
    assert analysis==before
