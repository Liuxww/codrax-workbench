

def finding(trial, start, end):
    return dict(problem_id=str(trial)+'-'+str(start), title='异常区间：decode增加 10 ms',
        scope=dict(test_scene_name='case',atom_scene_operation='open',test_scene_trial_id=trial),
        impact=dict(affected_frames=1, affected_frame_keys=[str(trial)+'-'+str(start)]),
        interval_trace_evidence=dict(trial=trial,start_ms=start,end_ms=end),
        operation_comparison=dict(basis='interval_population',metrics=[dict(label='decode',unit='ms',
            target_values=[20],baseline_values=[10])]))




