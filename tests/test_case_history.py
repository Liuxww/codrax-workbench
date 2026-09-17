from copy import deepcopy
from perfsage.history_store import HistoryStore
from perfsage.case_history import CaseHistoryReference


def snapshot(cost=10, trial='t1'):
    rows=[dict(app_name='app',test_scene_name='case',test_scene_trial_id=trial,
          operation_ordinal=1,atom_scene_operation='tap',operation_type='click',
          function_cost=cost,trace_path_id='trace',function_name=str(i),is_display=True) for i in range(3)]
    return dict(frames=rows,jank_frames=rows[:1],operations=[{k:rows[0][k] for k in (
        'app_name','test_scene_name','test_scene_trial_id','operation_ordinal','atom_scene_operation','operation_type')}])


def test_history_explicit_order_and_scope(tmp_path):
    store=HistoryStore(tmp_path/'h.db')
    ids=[store.import_snapshot(snapshot(cost),label=str(cost)) for cost in (10,10.1,10.2)]
    reference=CaseHistoryReference(store,ids[::-1])
    result=reference.analyze({'target':snapshot(20)})
    assert result['selected_dataset_ids']==ids[::-1]
    assert len(result['problems'])==1
    assert result['problems'][0]['impact']['affected_frames']==1
    assert result['problems'][0]['impact']['expected_benefit_frames'] is None


def test_missing_trials_never_become_zero_baseline(tmp_path):
    store=HistoryStore(tmp_path/'h.db')
    ids=[store.import_snapshot(snapshot(cost)) for cost in (10,10.1,10.2)]
    result=CaseHistoryReference(store,ids).analyze({'target':snapshot(20,trial='new-trial')})
    assert not result['problems']
    assert all(c['reference_count']==0 for c in result['comparisons'])


def test_more_executions_does_not_create_jank_count_increase(tmp_path):
    store=HistoryStore(tmp_path/'h.db')
    ids=[store.import_snapshot(snapshot(cost)) for cost in (10,10.1,10.2)]
    current=snapshot(10)
    additional=snapshot(10,'t2')
    for key in current:
        current[key]+=additional[key]
    result=CaseHistoryReference(store,ids).analyze({'target':current})
    assert not result['problems']


def test_unstable_history_is_not_claimed_stable(tmp_path):
    store=HistoryStore(tmp_path/'h.db')
    ids=[store.import_snapshot(snapshot(cost)) for cost in (10,100,10.1)]
    result=CaseHistoryReference(store,ids).analyze({'target':snapshot(200)})
    assert not result['problems']
    assert any(c['status']=='variable_history' for c in result['comparisons'])


def test_store_reads_only_requested_case(tmp_path):
    store=HistoryStore(tmp_path/'h.db')
    data=snapshot()
    other=deepcopy(data['frames'][0]); other['app_name']='other'
    data['frames'].append(other)
    key=store.import_snapshot(data)
    assert len(store.load_snapshot(key,app_name='app',test_scene_name='case')['frames'])==3
