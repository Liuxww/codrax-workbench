from copy import deepcopy
from perfsage.history_store import HistoryStore


def snapshot(cost=10, trial='t1'):
    rows=[dict(app_name='app',test_scene_name='case',test_scene_trial_id=trial,
          operation_ordinal=1,atom_scene_operation='tap',operation_type='click',
          function_cost=cost,trace_path_id='trace',function_name=str(i),is_display=True) for i in range(3)]
    return dict(frames=rows,jank_frames=rows[:1],operations=[{k:rows[0][k] for k in (
        'app_name','test_scene_name','test_scene_trial_id','operation_ordinal','atom_scene_operation','operation_type')}])


def test_store_reads_only_requested_case(tmp_path):
    store=HistoryStore(tmp_path/'h.db')
    data=snapshot()
    other=deepcopy(data['frames'][0]); other['app_name']='other'
    data['frames'].append(other)
    key=store.import_snapshot(data)
    assert len(store.load_snapshot(key,app_name='app',test_scene_name='case')['frames'])==3
