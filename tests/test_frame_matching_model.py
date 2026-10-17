

def population(count=80):
    return [dict(app_name='app',thread_id=1,trace_path_id='t',kernel_time=i*20000,
                 _operation_offset_us=i*20000,_behavior_profile={'unique%d'%i:{},'common':{}},
                 _behavior_anchors=(('unique%d'%i,0),)) for i in range(count)]








