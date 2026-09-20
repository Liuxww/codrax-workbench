"""Demo data is synthetic; acceptance here is not real-device certification."""
import pytest
from examples.full_analysis_provider import FullAnalysisProvider
from perfsage.provider_v2 import ProviderSession, validate_tree


def test_public_tables_and_all_raw_trees_validate():
    p=FullAnalysisProvider(); session=ProviderSession(p)
    for _,case,_ in p.scenarios:
        data=session.load_case(case,mode='difference')
        for side,tables in data.items():
            for row in tables['frames']:
                facts=session.extract_frame(side=side,trace_id=row['trace_id'],frame_id=row['frame_id'])
                validate_tree(facts['wakeup_trees'],'wakeup_trees',wakeup=True)
                assert 'problems' not in facts and 'recommendations' not in facts
                for role in ('main_thread','render_thread'):
                    validate_tree(facts[role]['function_trees'],role)
    assert len(p.tables['target']['frames'])>256
    counts=p.tables['target']['jank'].groupby('application_name').size()
    assert len(set(counts))==3
    for _,group in p.tables['target']['jank'].groupby('application_name'):
        assert group.groupby('operation_id').size().nunique()>1
    assert all(count==1 for count in p.trace_opens.values())


def test_raw_data_reproducibility_and_control():
    a,b=FullAnalysisProvider(),FullAnalysisProvider()
    assert a.tables['target']['frames'].equals(b.tables['target']['frames'])
    control=a.tables['target']['jank'].query('application_name == "商城"')
    assert control.empty
    assert not a.tables['baseline']['jank'].empty
    assert set(FullAnalysisProvider(baseline=False).list_operations())=={'target'}
    for side in ('target','baseline'):
        tables=a.tables[side]
        assert len(tables['jank'])==sum(tables['frames'].frame_duration_ms>100)
        for op in tables['operations'].to_dict('records'):
            frames=tables['frames'][tables['frames'].operation_id==op['operation_id']]
            assert (frames.frame_start_time_us+frames.frame_duration_ms*1000 <= op['operation_start_time_us']+op['operation_duration_s']*1e6).all()


def test_event_and_frame_timing_varies_coherently_between_versions():
    p=FullAnalysisProvider()
    timelines={}
    for side in ('target','baseline'):
        timelines[side]=[]
        tables=p.tables[side]
        for op in tables['operations'].to_dict('records'):
            events=tables['events'][tables['events'].operation_id==op['operation_id']]
            frames=tables['frames'][tables['frames'].operation_id==op['operation_id']]
            event_times=dict(zip(events.event_type,events.event_start_time_us))
            assert event_times['resume'] < frames.frame_start_time_us.min()
            assert event_times['pause'] > frames.frame_start_time_us.max()
            timelines[side].append((op['operation_duration_s'],
                tuple(events.event_start_time_us-op['operation_start_time_us']),
                tuple(frames.frame_start_time_us-op['operation_start_time_us'])))
    for target,baseline in zip(timelines['target'],timelines['baseline']):
        assert all(t!=b for t,b in zip(target,baseline))


def test_repetition_regression_varies_and_has_slow_negative_controls():
    p=FullAnalysisProvider()
    differences=[]
    for row in p.tables['target']['jank'].query('application_name == "阅读器"').itertuples():
        target=p._facts('target',row.trace_id,row.frame_id)
        baseline=p._facts('baseline',row.trace_id.replace('target-','baseline-'),row.frame_id)
        def calls(facts):
            return len(facts['main_thread']['function_trees'][0]['children'][0]['children'])
        differences.append(calls(target)-calls(baseline))
        root=target['main_thread']['function_trees'][0]
        assert all(c['start_time_us']+c['duration_us']<=root['start_time_us']+root['duration_us'] for c in root['children'])
        if differences[-1]==0:
            assert any(c['function_name']=='bindContent' for c in root['children'])
    assert 0 in differences
    assert len(set(differences))>=5
    assert max(differences)>=7


def test_realistic_profile_has_one_batch_total_and_a_long_tail():
    provider=FullAnalysisProvider(profile='realistic')
    target=provider.tables['target']['jank'].groupby('application_name').size().sort_values(ascending=False)
    baseline=provider.tables['baseline']['jank'].groupby('application_name').size().sort_values(ascending=False)
    assert int(target.sum())==200
    assert int(baseline.sum())==90
    assert target.iloc[0]>=40
    assert target.iloc[0]>=target.iloc[4]*2
    assert target.iloc[-1]<=3
    assert target.is_monotonic_decreasing


def test_missing_trace_is_error_not_empty_tree():
    p=FullAnalysisProvider(missing_trace=True)
    row=p.tables['target']['jank'].query('application_name == "地图"').iloc[0]
    with pytest.raises(OSError):
        p.extract_frame_facts(side='target',trace_id=row.trace_id,frame_id=row.frame_id)


def test_operations_have_different_raw_mechanism_costs():
    p=FullAnalysisProvider()
    for case,kind in ((0,'repeated'),(1,'expensive'),(2,'blocking')):
        facts=[p._facts('target',f'target-trace-{case}-0',f'{step}-4') for step in (0,1)]
        if kind=='blocking':
            values=[f['wakeup_trees'][0]['children'][0]['blocked_duration_us'] for f in facts]
        else:
            phases=[f['main_thread']['function_trees'][0]['children'][0] for f in facts]
            values=[len(n['children']) if kind=='repeated' else n['duration_us'] for n in phases]
        assert values[0]!=values[1]
