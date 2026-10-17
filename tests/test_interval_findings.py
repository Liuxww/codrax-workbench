

def data():
    result={}
    for side in ('target','baseline'):
        result[side+'_events']=[dict(timestamp=t,status='input',type='click',thread_name='app') for t in (0,100)]
        result[side+'_frames']=[dict(trace_path_id=side,function_name=str(t),kernel_time=t,process_name='app') for t in (10,20,110,120)]
    result['target_jank_keys']={'target::10','target::20'}
    result['baseline_jank_keys']={'baseline::110','baseline::120'}
    return result










