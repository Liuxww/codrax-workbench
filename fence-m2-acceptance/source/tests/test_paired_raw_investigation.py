from copy import deepcopy

from perfsage.vnext.paired_frame_report import project_causes, conclusion_mode




def finding(identity, duration, running, name='work'):
    return dict(observation_id=identity, metric_kind='jank' if identity=='t' else 'jank_reference',
        thread_id=7, start_ns=0, end_ns=duration, scope={'platform':'aosp'}, result=dict(
            unknown_ns=0, states_ns=dict(running=running, sleep=duration-running),
            functions=[dict(id=identity, parent_id=None, name=name, start_ns=0, end_ns=duration,
                            complete=True, scheduler_coverage_complete=True,
                            states_ns=dict(running=running, sleep=duration-running))],
            resource_context=dict(target_running_intervals=[dict(start_ns=0,end_ns=running)])))





























def test_production_engine_joint_investigation_reaches_report(tmp_path,monkeypatch):
    from perfsage.vnext.engine import create_run,analyze_run
    from perfsage.vnext.legacy_report_adapter import adapt
    def trace(path,duration,frame):
        path.write_text('test.app-10 ( 10) [000] .... 1.000000: sched_switch: prev_pid=0 prev_state=R ==> next_pid=10\n'
            'test.app-10 ( 10) [000] .... 1.010000: print: B|10|Choreographer#doFrame %d\n' % frame+
            'test.app-10 ( 10) [000] .... 1.010100: print: B|10|BusinessPaint\n'+
            'test.app-10 ( 10) [000] .... 1.010200: print: E\n'+
            'test.app-10 ( 10) [000] .... 1.011000: print: B|10|RV OnLayout\n'+
            'test.app-10 ( 10) [000] .... %.6f: print: E\n' % (1.01+duration-.001)+
            'test.app-10 ( 10) [000] .... %.6f: print: E\n' % (1.01+duration)+
            'test.app-10 ( 10) [000] .... %.6f: sched_switch: prev_pid=10 prev_state=S ==> next_pid=0\n' % (1.011+duration),encoding='utf-8')
    target=tmp_path/'target.ftrace';baseline=tmp_path/'baseline.ftrace'
    trace(target,.05,101);trace(baseline,.01,201)
    run=create_run([target],tmp_path/'workspace',baseline=[baseline],jank_mode='frame_duration',
                   workers=1,backend='python',tool_dir=tmp_path/'missing-tools')
    result=analyze_run(run,workers=1)
    frame=adapt(result)['frame']['items'][0]
    assert frame['conclusion_mode']=='difference'
    assert frame['difference_results'][0]['root_cause']=='RV OnLayout执行增加'
    assert frame['difference_results'][0]['impact_duration_ms']==40
    assert frame['baseline']['frame_display_name']=='doFrame 201'
