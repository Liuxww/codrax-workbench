

def frame(side,time=20000,name='work'):
    return dict(app_name='app',test_scene_name='case',test_scene_trial_id='1',operation_ordinal='1',
        trace_path_id=side,function_name=side,kernel_time=time,_operation_offset_us=time,
        _behavior_profile={name:dict(count=1,duration_ms=10)})


def event(meaning,time=10000,kind='click'):
    return dict(type=kind,status='input' if kind=='click' else kind,semantic_identity=meaning,timestamp=time)












