from pathlib import Path
import json


def result():
    return dict(scope={'app_name':'App','test_scene_name':'case'},macro_scopes=[dict(
        scope={'test_scene_trial_id':'trial-1','operation_ordinal':0},
        target={'frame_count':4,'jank_count':2,'median_interval_ms':16.123456},
        baseline={'frame_count':4,'jank_count':1})],problems=[dict(title='<script>attack</script>',
        scope={},result_type='phenomenon',impact={'affected_frames':2,'expected_benefit_frames':None},
        action='check "work"',verification={'hit_frame_keys':['a','b'],'negative_frame_keys':['c'],
            'unknown_frame_keys':['d'],'trial_ids':['trial-1']})])














