from copy import deepcopy
from test_vnext_single_dataset_report import _result
from perfsage.vnext.legacy_report_adapter import adapt


def test_frame_scheduler_separates_threads_on_both_sides_without_changing_totals():
    data = _result()
    data['groups']=[dict(id='frame',members=['observation-0'])]
    target = data['findings'][0]
    target['result'].update(states_ns={'Running':30_000_000,'Sleep':8_000_000},
        android_frame_scope=dict(main_thread_id=10,render_thread_id=20,thread_states=[
            dict(thread_id=10,states_ns={'Running':6_000_000,'Sleep':3_000_000}),
            dict(thread_id=10,states_ns={'Running':4_000_000,'Sleep':5_000_000}),
            dict(thread_id=20,states_ns={'Running':20_000_000},unknown_ns=2_000_000)]))
    baseline = deepcopy(target)
    baseline.update(observation_id='baseline',side='baseline')
    baseline['result']['android_frame_scope']['thread_states'][2]['states_ns']['Running']=9_000_000
    target['comparison']=dict(baseline_observation_id='baseline',frame_match_status='baseline_jank')
    data['findings'].append(baseline)
    original = deepcopy(data)
    frame = adapt(data)['frame']['items'][0]
    main,render = frame['target']['scheduler_threads']
    assert main['thread_id']==10 and render['thread_id']==20
    assert {row['name']:row['value'] for row in main['metrics']}=={'Running':10,'Sleep':8}
    assert {row['name']:row['value'] for row in render['metrics']}=={'Running':20,'Unknown':2}
    assert frame['baseline']['scheduler_threads'][1]['metrics'][0]['value']==9
    assert frame['target']['metrics'][0]['value']==30
    assert data==original


def test_missing_participant_is_unknown_not_zero_or_combined():
    data = _result()
    data['groups']=[dict(id='frame',members=['observation-0'])]
    data['findings'][0]['result']['android_frame_scope']=dict(main_thread_id=10,render_thread_id=20)
    rows=adapt(data)['frame']['items'][0]['target']['scheduler_threads']
    assert all(not row['available'] and row['metrics']==[] for row in rows)
