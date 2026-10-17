

def frames(side,middle):
    rows=[]
    for i,name in enumerate(('before',middle,'after')):
        rows.append(dict(app_name='app',test_scene_name='case',test_scene_trial_id='id',operation_ordinal='1',
                         trace_path_id=side,function_name=side+str(i),kernel_time=i*20000,
                         _operation_offset_us=i*20000,_behavior_profile={name:1}))
    return rows




















