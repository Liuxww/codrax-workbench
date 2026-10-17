from copy import deepcopy


def finding(pid, case='case', op=1, frames=('f1',), duration=10):
    return dict(problem_id=pid, title='Worker等待增加',
        scope=dict(app_name='app', test_scene_name=case, operation_ordinal=op),
        impact=dict(affected_frames=len(frames), affected_frame_keys=list(frames)),
        wait_change_evidence=dict(kind='running_increase'),
        action='检查Worker计算任务',
        evidence=[dict(frame_key=k, signature=['wait','main','Worker'], value_us=duration*1000) for k in frames])














