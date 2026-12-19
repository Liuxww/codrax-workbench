"""Startup objective admission is absolute; frame admission stays proportional."""
import pytest
from test_native_parallel_1_sources_scopes import _execute,_source


def workload(path,duration_ns,work_ns,*,startup=True):
    rows=[]
    def event(ns,tid,pid,name,body):
        rows.append((ns,len(rows),'%s-%d ( %d) [000] .... %d.%09d: %s\n'%(
            name,tid,pid,ns//1_000_000_000,ns%1_000_000_000,body)))
    def span(start,end,tid,pid,name,label):
        event(start,tid,pid,name,'print: B|%d|%s'%(pid,label))
        event(end,tid,pid,name,'print: E')
    begin=1_000_000_000;end=begin+duration_ns
    name='com.example.app'
    event(begin-40_000_000,100,100,name,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    if startup:
        span(begin-30_000_000,begin-29_000_000,2,2,'launcher','publishMotionEvent(inputChannel=com.launcher/home, action=1)')
        span(begin-20_000_000,begin-19_000_000,1,1,'system_server','startActivityInner')
        span(begin-10_000_000,begin-9_000_000,100,100,name,'bindApplication')
        span(begin,begin+1_000_000,100,100,name,'activityStart')
        span(begin+2_000_000,begin+3_000_000,100,100,name,'activityResume')
    else:
        span(begin,end,100,100,name,'Choreographer#doFrame 7')
        span(begin,begin+100_000,100,100,name,'Choreographer#onVsync 7')
    span(begin+10_000_000,begin+10_000_000+work_ns,100,100,name,'makeApplication')
    if startup:
        span(end-10_000_000,end,100,100,name,'Choreographer#doFrame 7')
        span(end-9_000_000,end-7_000_000,100,100,name,'draw')
        event(end-5_000_000,100,100,name,'print: C|100|QueuedBuffer - com.example.app/surface|1')
    event(end+10_000_000,100,100,name,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    path.write_text(''.join(row[2] for row in sorted(rows)),encoding='utf-8')
    return path


@pytest.mark.parametrize('duration_ns',[200_000_000,675_139_000,3_000_000_000])
@pytest.mark.parametrize('work_ns',[9_999_999,10_000_000,66_181_000])
def test_startup_admission_does_not_scale_with_total_or_running_duration(tmp_path,duration_ns,work_ns):
    path=workload(tmp_path/'startup.ftrace',duration_ns,work_ns)
    analysis=_execute(tmp_path,[_source('startup',path)],kind='startup')['analysis']
    finding=analysis['startup_calculations']['findings'][0]
    primary=finding['primary_conclusion']
    assert finding['conclusion_impact_policy']=='startup-absolute-impact/1'
    assert primary['impact_threshold_ns']==10_000_000
    if work_ns>=10_000_000:
        assert primary['status']=='supported'
        assert primary['function']=='makeApplication'
        assert primary['impact_duration_ns']==work_ns
    else:
        assert not any(h.get('status')=='supported' and h.get('function')=='makeApplication' for h in finding['hypotheses'])


@pytest.mark.parametrize('duration_ns',[200_000_000,675_139_000,3_000_000_000])
def test_ordinary_frames_keep_the_exact_five_percent_gate(tmp_path,duration_ns):
    path=workload(tmp_path/'frame.ftrace',duration_ns,66_181_000,startup=False)
    analysis=_execute(tmp_path,[_source('frame',path)])['analysis']
    finding=next(f for f in analysis['findings'] if f['thread_id']==100)
    assert finding['conclusion_impact_policy']=='frame-scope-ratio/2'
    assert finding['primary_conclusion']['impact_threshold_ns']==(duration_ns+19999)//20000*1000


def test_fence_frames_share_the_five_percent_gate(tmp_path):
    from perfsage import native_unit
    from test_native_window_direct import request
    analysis=native_unit.execute(request(tmp_path))['analysis']
    findings=analysis['window_calculations'][0]['details']
    assert findings
    for finding in findings:
        assert finding['conclusion_impact_policy']=='frame-scope-ratio/2'
        assert finding['primary_conclusion']['impact_threshold_ns']==(
            finding['end_ns']-finding['start_ns']+19999)//20000*1000


def test_long_wall_time_without_scheduler_evidence_is_not_confirmed(tmp_path):
    path=workload(tmp_path/'unmeasured.ftrace',675_139_000,66_181_000)
    path.write_text(''.join(line for line in path.read_text(encoding='utf-8').splitlines(True)
        if 'sched_switch:' not in line),encoding='utf-8')
    analysis=_execute(tmp_path,[_source('unmeasured',path)],kind='startup')['analysis']
    finding=analysis['startup_calculations']['findings'][0]
    assert finding['conclusion_impact_policy']=='startup-absolute-impact/1'
    assert not any(h.get('status')=='supported' and h.get('function')=='makeApplication'
        for h in finding['hypotheses'])


def test_startup_uses_known_function_running_despite_scheduler_gap(tmp_path):
    path = workload(tmp_path/'partial-startup.ftrace', 675_139_000, 66_181_000)
    rows = path.read_text(encoding='utf8').replace(
        '0.960000000:', '1.020000000:').splitlines(keepends=True)
    rows.sort(key=lambda line: float(line.split('.... ')[1].split(':')[0]))
    path.write_text(''.join(rows), encoding='utf8')
    analysis = _execute(tmp_path, [_source('partial-startup', path)], kind='startup')['analysis']
    finding = analysis['startup_calculations']['findings'][0]
    assert finding['unknown_ns'] > 0
    assert finding['primary_conclusion']['status'] == 'supported'
    assert finding['primary_conclusion']['function'] == 'makeApplication'
    assert finding['primary_conclusion']['impact_duration_ns'] == 56_181_000
