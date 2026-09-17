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


def test_supply_is_mean_not_sum_and_no_invented_tree_route():
    rows = scan_directions(data({'mean_supply':0.5,'running_time':5},
                               {'mean_supply':0.9,'running_time':5}), 'difference')
    supply = active(rows)['mean_supply']
    assert supply['target_mean'] == 0.5 and supply['unit']=='ratio'
    assert evidence_routes(rows,['t']) == {}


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
