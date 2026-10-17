import pytest


def frame(name, time, **extras):
    return dict(app_name='app', test_scene_name='case', test_scene_trial_id='trial-1',
        operation_ordinal=1, process_name='app.main', trace_path_id='trace', function_name=name,
        kernel_time=time, function_cost=20, **extras)


def event(time, kind='click', **extras):
    row = dict(app_name='app', test_scene_name='case', test_scene_trial_id='trial-1',
        operation_ordinal=1, thread_name='app.main', timestamp=time, status='input', type=kind)
    row.update(extras)
    return row




















