from perfsage.vnext.operation_mechanism_summary import operation_mechanism_groups
from perfsage.vnext.version_summary import _frame


def saved_cause(**fields):
    return dict(dict(root_cause_id='function_load', root_cause='绘制负载', function='draw', rank=1,
                     root_cause_scope='frame_thread', status='supported', impact_kind='measured',
                     impact_duration_ns=1_000_000, impact_caliber='exclusive_running'), **fields)


def saved_frame(identity, *causes, **fields):
    return dict(dict(observation_id=identity, application='app', source_id='trace-1', side='target',
                     thread_id=1, start_ns=10, end_ns=20_000_010, metric_kind='jank', count=1,
                     scope={'application_environment': 'guest'}, conclusions=list(causes)), **fields)


def test_operation_groups_same_mechanism_across_threads_and_retains_overlaps():
    first = saved_cause(thread_name='main', thread_id=1, root_cause_ref='main-draw')
    second = saved_cause(thread_name='RenderThread', thread_id=7, root_cause_ref='render-draw', rank=2)
    layout = saved_cause(root_cause='布局负载', function='layout', rank=3, impact_kind='estimated')
    rows = [saved_frame('first', first, second, layout),
            saved_frame('alias', first),
            saved_frame('second', second, source_id='trace-2', thread_id=8)]
    original = list(rows[0]['conclusions'])

    result = operation_mechanism_groups(rows, ())

    draw, layout = result['groups']
    assert (draw['target_frames'], layout['target_frames']) == (2, 1)
    one, _ = draw['frame_members']
    assert [e['root_cause_ref'] for e in one['evidence']] == ['main-draw', 'render-draw', 'main-draw']
    assert [e['thread_name'] for e in one['evidence']] == ['main', 'RenderThread', 'main']
    assert [e['rank'] for e in one['evidence']] == [1, 2, 1]
    assert all(e['impact_ns'] == 1_000_000 for e in one['evidence'])
    assert layout['frame_members'][0]['evidence'][0]['impact_ns'] is None
    assert result['overlapping_frames'] == [dict(frame_ref=one['frame_ref'], group_refs=[draw['ref'], layout['ref']])]
    assert rows[0]['conclusions'] == original


def test_operation_groups_separate_mechanism_owner_scope_direction_and_confirmation():
    draw = saved_cause()
    dependency = saved_cause(root_cause_scope='blocking_dependency', application='compositor',
                             application_environment='host')
    change = saved_cause(causal_claim=True, impact_admission='admitted',
                         baseline_observation_id='base', contribution_delta_ns=100)
    rows = [
        saved_frame('guest', draw, dependency, saved_cause(causal_claim=False), paired_causes=[change]),
        saved_frame('host', draw, scope={'application_environment': 'host'}, source_id='host-trace'),
        saved_frame('harmony', draw, scope={'platform': 'openharmony'}, source_id='harmony-trace'),
        saved_frame('native-android', draw, scope={'application_environment': 'aosp'}, source_id='aosp-trace'),
        saved_frame('other-app', draw, application='other-app', thread_id=17),
        saved_frame('base', draw, side='baseline', source_id='baseline-trace'),
    ]
    groups = operation_mechanism_groups(rows, ())['groups']

    assert len(groups) == 9
    assert {g['environment'] for g in groups} == {'guest', 'host', 'harmony', 'aosp'}
    assert {g['application'] for g in groups} == {'app', 'other-app'}
    owner = next(g for g in groups if g['attribution_scope'] == 'blocking_dependency')
    assert (owner['owner_application'], owner['owner_environment']) == ('compositor', 'host')
    assert any(g['evidence_level'] == 'observation' for g in groups)
    assert next(g for g in groups if g['direction'] == 'baseline')['baseline_frames'] == 1
    paired = next(g for g in groups if g['direction'] == 'target_increase')['frame_members'][0]['evidence'][0]
    assert (paired['baseline_observation_id'], paired['contribution_delta_ns']) == ('base', 100)


def test_operation_groups_keep_generic_mechanisms_and_aggregate_counts_unresolved():
    generic = saved_cause(root_cause_id='lock_contention', root_cause='锁等待', function=None)
    class_linker = saved_cause(root_cause_id='art_runtime_lock', lock_group=['art_runtime_lock', 'ClassLinker'])
    intern = saved_cause(root_cause_id='art_runtime_lock', lock_group=['art_runtime_lock', 'InternTable'])
    aggregate = [dict(root_group_ref='preanalysis', statistics={'target_frames': 7})]
    rows = [saved_frame('first', generic, class_linker, intern),
            saved_frame('second', generic, start_ns=100_000_000, end_ns=120_000_000),
            saved_frame('rollup', class_linker, count=3)]

    result = operation_mechanism_groups(rows, aggregate)

    assert len(result['groups']) == 4
    counts = [g['target_frames'] for g in result['groups']]
    assert counts == [1, 1, 1, 1]
    assert len(result['groups'][1]['unlocated_evidence']) == 1
    assert result['groups'][1]['unlocated_evidence'][0]['impact_ns'] is None
    assert result['preanalysis_statistics'] == aggregate
    assert len(result['overlapping_frames']) == 1


def test_saved_frame_projection_keeps_environment_and_native_lock_subject():
    cause = saved_cause(root_cause_id='art_runtime_lock', lock_group=['art_runtime_lock', 'ClassLinker'])
    row = _frame(dict(scope={'application': 'app', 'application_environment': 'guest'},
                      frame_card={'target': {'analysis_results': [cause]}}))

    assert row['scope']['application_environment'] == 'guest'
    assert row['conclusions'][0]['lock_group'] == ['art_runtime_lock', 'ClassLinker']
