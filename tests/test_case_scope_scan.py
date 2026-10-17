from perfsage.analysis_state import AnalysisState


def prepared():
    rows = [dict(app_name='app', test_scene_name='case', test_scene_trial_id=trial,
                 operation_ordinal=op, function_name=str(i), trace_path_id=trial,
                 kernel_time=i*16000, function_cost=30, is_display=True)
            for trial in ('1','2') for op, i in ((1,1),(1,2),(2,100),(2,101))]
    data = {'scope': {'app_name':'app','test_scene_name':'case'}, 'matches': {}}
    for side in ('target','baseline'):
        current = rows if side == 'target' else []
        data.update({side+'_frames':current,side+'_jank':current[:1],side+'_events':[],side+'_operations':[],
                     side+'_by_key':{r['trace_path_id']+'::'+r['function_name']:r for r in current},
                     side+'_jank_keys':{r['trace_path_id']+'::'+r['function_name'] for r in current[:1]}})
    return data






