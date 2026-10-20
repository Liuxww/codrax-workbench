import json

import pytest

from perfsage.vnext.window_report import build_fence_window_payload, render_fence_window_report






def test_regular_jank_run_reports_runnable_blocker_priority_inversion(tmp_path):
    from perfsage.vnext.engine import create_run,analyze_run
    path=tmp_path/'ordinary-jank.trace'
    def line(stamp,tid,name,cpu,event,body):
        return '%s-%d ( %d) [%03d] .... %s: %s: %s\n' % (name,tid,tid,cpu,stamp,event,body)
    path.write_text(
        line('0.999000',30,'other',0,'sched_switch','prev_pid=30 prev_prio=120 prev_state=R ==> next_pid=10 next_prio=110')+
        line('1.000000',10,'main',0,'print','B|10|Choreographer#doFrame 1')+
        line('1.001000',10,'main',0,'print','B|10|postAndWait')+
        line('1.002000',10,'main',0,'sched_switch','prev_pid=10 prev_prio=110 prev_state=S ==> next_pid=30 next_prio=120')+
        line('1.002000',20,'worker',1,'sched_switch','prev_pid=20 prev_prio=120 prev_state=R ==> next_pid=40 next_prio=100')+
        line('1.050000',40,'busy',1,'sched_switch','prev_pid=40 prev_prio=100 prev_state=R ==> next_pid=20 next_prio=120')+
        line('1.051000',20,'worker',1,'sched_wakeup','pid=10 prio=110 success=1 target_cpu=0')+
        line('1.052000',30,'other',0,'sched_switch','prev_pid=30 prev_prio=120 prev_state=R ==> next_pid=10 next_prio=110')+
        line('1.054000',10,'main',0,'print','E|10')+
        line('1.060000',10,'main',0,'print','E|10')+
        line('1.061000',10,'main',0,'sched_switch','prev_pid=10 prev_prio=110 prev_state=R ==> next_pid=30 next_prio=120'),
        encoding='utf-8')
    run=create_run([path],tmp_path/'workspace',workers=1,jank_mode='frame_duration')
    result=analyze_run(run,workers=1)
    roots=[hypothesis for finding in result['findings']
           for hypothesis in finding.get('hypotheses',[])+finding.get('validation_hypotheses',[])]
    assert any(hypothesis.get('status')=='supported' and
               (hypothesis.get('sleep_detail') or {}).get('root_cause',{}).get('mechanism')=='priority_inversion'
               for hypothesis in roots)




