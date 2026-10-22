from copy import deepcopy
from perfsage.vnext.operation_saved_evidence import project,markup


def test_saved_evidence_is_scoped_and_keeps_io_wait_and_lock_hold_distinct():
    def finding(side,operation,factor):
        return dict(side=side,source_id=side,observation_id=side,scope=dict(application='app',
            test_case_name='case',operation_index=operation,operation_name='tap'),
            result=dict(unknown_ns=0,states_ns=dict(running=4e6*factor,runnable=2e6*factor)),
            hypotheses=[dict(status='supported',mechanism='io_wait',io_detail=dict(file='/saved/file',impact_duration_ns=1e6*factor)),
                        dict(status='supported',mechanism='lock_contention',impact_duration_ns=3e6*factor,
                             wait_detail=dict(marker='lock',owner_thread_name='worker',hold_duration_ns=5e6*factor))])
    result=dict(findings=[finding('target',1,2),finding('baseline',1,1)])
    before=deepcopy(result)
    rows=project(result)[('app','case',1,'tap')]
    assert rows['IO文件'][0]['target_ns']==2e6
    assert rows['IO文件'][0]['delta_ns']==1e6
    assert rows['锁与阻塞'][0]['target_ns']==6e6
    assert rows['锁与阻塞'][1]['target_ns']==10e6
    assert result==before
    html=markup({},rows)
    assert '已保存等待影响' in html and '显式持锁时长' in html
    result['findings'][1]['scope']['operation_index']=2
    assert project(result)[('app','case',1,'tap')]['IO文件'][0]['baseline_samples']==0


def test_operation_uses_shared_io_projection_for_saved_application_evidence():
    from perfsage.analysis.result_formatting import saved_io_objects
    cause=dict(status='supported',mechanism='sleep_dependency',sleep_detail=dict(
        blocker_state_observation=dict(schema='native-blocker-state-observation/1',components=[
            dict(io_detail=dict(dev='8,0',ino_text='123',impact_duration_ns=4_000_000))])))
    finding=dict(side='target',source_id='s',observation_id='o',
        scope=dict(application='app',test_case_name='case',operation_index=1,operation_name='tap'),
        hypotheses=[cause])
    expected=saved_io_objects(cause)
    row=project(dict(findings=[finding]))[('app','case',1,'tap')]['IO文件'][0]
    assert expected[0]['file'] in row['name'] and row['target_ns']==4_000_000
    assert row['baseline_samples']==0
