"""Running priority display through the production native ABI and report projection."""
import hashlib
import sqlite3
import pytest

from test_native_parallel_1_sources_scopes import _execute, _source, _make_official_export
from test_native_frame_render_scope import execute as execute_frames, joint_trace
from perfsage.vnext.native_preview_projection import preview_window


def runs(chart,tid=100):
    return [e for t in chart['tracks'] if t['kind']=='state' and t['thread_id']==tid
            for e in t['events'] if e['name'].lower()=='running']


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_running_priority_changes_are_source_local_and_half_open(tmp_path, platform):
    path=tmp_path/'priority.ftrace'
    def line(stamp,kind,body):
        return f'com.example.app-100 (100) [000] .... {stamp:.9f}: {kind}: {body}\n'
    path.write_text(''.join([
        line(.990,'sched_switch','prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=0'),
        line(1.000,'print','B|100|Choreographer#doFrame 42'),
        line(1.030,'sched_pi_setprio','comm=com.example.app pid=100 oldprio=0 newprio=120'),
        line(1.030,'sched_pi_setprio','comm=com.example.app pid=100 oldprio=120 newprio=110'),
        line(1.080,'sched_switch','prev_pid=100 prev_prio=90 prev_state=S ==> next_pid=0 next_prio=120'),
        line(1.090,'sched_switch','prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100'),
        line(1.095,'sched_switch','prev_pid=100 prev_prio=90 prev_state=S ==> next_pid=0 next_prio=120'),
        line(1.100,'print','E|100'),
        line(1.110,'print','C|100|tail|1'),
    ]),encoding='utf-8')
    source=_source('priority',path,platform=platform,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='priority',kind='fence-gap',start_ms=1000,end_ms=1100,
             thread_id=100,application_name='com.example.app',platform=platform)
    analysis=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']
    chart=analysis['window_calculations'][0]['raw_trace_window']
    event=next(e for e in runs(chart) if e['start_ns']<=1000000000<e['end_ns'])
    spans=event['priority_segments']
    assert [s['priority'] for s in spans]==[0,110]
    assert spans[0]['observed_ns']==990000000
    assert spans[0]['source']=='sched_switch'
    assert spans[1]['source']=='sched_pi_setprio'
    assert spans[0]['end_ns']==spans[1]['start_ns']==1030000000
    assert spans[-1]['end_ns']==event['end_ns']==1080000000
    assert all(s['source_ref']>0 for s in spans)
    unrecorded=next(e for e in runs(chart) if e['start_ns']==1090000000)
    assert [s['priority'] for s in unrecorded['priority_segments']]==[None]
    projected=preview_window(chart)
    shown=next(e for e in runs(projected) if e['id']==event['id'])
    assert shown['priority_segments'][0]['start_ms']==shown['start_ms']
    assert shown['priority_segments'][1]['start_ms']==(1030000000-chart['start_ns'])/1e6


def test_ordinary_frame_preview_projects_recorded_priority(tmp_path):
    path=joint_trace(tmp_path/'ordinary.ftrace')
    analysis=execute_frames(tmp_path,[_source('ordinary',path,platform='all')],'guest')
    finding=next(row for row in analysis['findings'] if row.get('thread_id')==100 and row.get('frame_trace_window'))
    events=runs(preview_window(finding['frame_trace_window']))
    assert events
    for event in events:
        assert [span['priority'] for span in event['priority_segments']]==[120]


@pytest.mark.parametrize('has_priority',[False,True])
def test_sql_running_uses_its_own_sched_slice(tmp_path,has_priority):
    path=tmp_path/'sched.db';_make_official_export(path)
    if has_priority:
        with sqlite3.connect(path) as db:
            db.executescript('CREATE TABLE sched_slice(id,ts,dur,itid,cpu,priority);'
                             'INSERT INTO sched_slice VALUES(42,1000000000,50000000,1,0,115);')
    source=_source('missing',path,format='openharmony_sys_export',platform='aosp',
                   sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row=dict(row=2,source_id='missing',kind='fence-gap',start_ms=1010,end_ms=1040,
             thread_id=1000,application_name='com.example.app')
    chart=_execute(tmp_path,[source],kind='fence-gap',rows=[row])['analysis']['window_calculations'][0]['raw_trace_window']
    event=next(e for t in chart['tracks'] if t['kind']=='state' for e in t['events'] if e['name']=='running')
    assert event['priority_segments']==[dict(start_ns=event['start_ns'],end_ns=event['end_ns'],
        priority=115 if has_priority else None,observed_ns=1000000000 if has_priority else None,
        source_ref=42 if has_priority else None,source='sched_slice' if has_priority else None)]
