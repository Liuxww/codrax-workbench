from perfsage.analysis_directions import scan_directions, evidence_routes


def data(target, baseline):
    return dict(target_by_key={'t':target},baseline_by_key={'b':baseline},
                target_jank=[],baseline_jank=[],matches={'t':{'baseline_frame_key':'b'}})


def active(rows):
    return {r['metric']:r for r in rows if r['measurements']}


def test_multiple_directions_not_top_one():
    rows = scan_directions(data({'running_time':12,'sleep_time':8,'io_cost':4},
                               {'running_time':4,'sleep_time':1,'io_cost':0}), 'difference')
    assert set(active(rows)) == {'running_time','sleep_time','io_cost'}
    assert evidence_routes(rows,['t']) == {'frame_call_tree':['t'],'frame_wakeup_tree':['t']}
    assert all(not r['causal_claim'] for r in rows)


def test_runnable_does_not_use_supply():
    rows = scan_directions(data({'runnable_time':9,'mean_supply':0.1},
                               {'runnable_time':1,'mean_supply':0.9}), 'difference')
    assert set(active(rows)) == {'runnable_time'}


def test_supply_is_mean_and_checks_workload_without_claiming_cause():
    rows = scan_directions(data({'mean_supply':0.5,'running_time':10},
                               {'mean_supply':0.9,'running_time':5}), 'difference')
    supply = active(rows)['mean_supply']
    assert supply['target_mean'] == 0.5 and supply['unit']=='ratio'
    assert evidence_routes(rows,['t']) == {'frame_call_tree':['t']}
    assert not supply['causal_claim']


def test_missing_and_no_match_not_zero_baseline():
    d=data({'running_time':20},{})
    rows=scan_directions(d,'difference')
    assert not active(rows)
    assert rows[0]['unknown_frame_keys']==['t']
    d['matches']={}
    assert not active(scan_directions(d,'difference'))


def test_one_dataset_and_thread_separation():
    rows=scan_directions(data({'running_time':3,'rt_running_time':8,'mean_supply':0.1},{}),'optimization')
    assert set(active(rows)) == {'running_time','rt_running_time'}


def test_invalid_metrics_not_evidence():
    rows=scan_directions(data({'running_time':True,'io_cost':float('nan'),'sleep_time':-5},{}),'optimization')
    assert not active(rows)


def population_data(deltas, jank=()):
    target = {}
    baseline = {}
    matches = {}
    for index, delta in enumerate(deltas):
        target_key, baseline_key = 't%d' % index, 'b%d' % index
        baseline[baseline_key] = {'running_time': 10.0}
        target[target_key] = {'running_time': 10.0 + delta}
        matches[target_key] = {'baseline_frame_key': baseline_key}
    return dict(target_by_key=target, baseline_by_key=baseline,
        target_jank=[], baseline_jank=[], matches=matches,
        target_jank_keys=set(jank))


def test_stable_population_pairing_noise_is_not_reported_as_regression():
    rows = scan_directions(population_data([3,-3,4,-4,2,-2,5,-5,3,-3]), 'difference')
    assert 'running_time' not in active(rows)
    check = next(row for row in rows if row['metric'] == 'running_time')['population_check']
    assert check['positive_material_frames'] == check['negative_material_frames']
    assert check['systematic_shift'] is False


def test_local_jank_regression_survives_population_noise_gate():
    rows = scan_directions(population_data([3,-3,4,-4,2,-2,5,-5,3,-3], {'t0'}), 'difference')
    assert [item['frame_key'] for item in active(rows)['running_time']['measurements']] == ['t0']


def test_consistent_population_shift_is_retained():
    rows = scan_directions(population_data([3,4,2,5,3,4,2,3,5,4]), 'difference')
    running = active(rows)['running_time']
    assert len(running['measurements']) == 10
    assert running['population_check']['systematic_shift'] is True
