

def fixture():
    scope = dict(app_name='app', test_scene_name='case', test_scene_trial_id='1', operation_ordinal=1)
    data = dict(target_jank_keys={'t'}, target_by_key={'t':scope}, matches={'t':{'baseline_frame_key':'b'}})
    observations = [dict(side=side, frame_key=key, available=['io','caller','load','priority'],
        values=[dict(kind='io',name='cache.db',value=count),
                dict(kind='priority',name='worker',value=priority)])
        for side,key,count,priority in [('target','t',8,60),('baseline','b',2,80)]]
    return observations,data








