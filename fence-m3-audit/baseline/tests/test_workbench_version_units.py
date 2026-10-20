"""Directory correspondence must not invent causal or temporal equivalence."""
from perfsage.workbench.version_units import plan_execution_units, execution_directory


def group(selection, side, root, paths):
    return dict(selection_id=selection, side=side, items=[dict(
        id=str(i), kind='trace', size=0, file_path=root+'/'+path,
        path_prefix=root) for i,path in enumerate(paths)])


def test_four_groups_share_exact_execution_directory_despite_different_filenames():
    groups=[group('ta','target','target/A',['music_01/device-a/a.sys','music_01/device-b/b.sys']),
            group('tb','target','target/B',['music_01/another/deeper/c.sys']),
            group('ba','baseline','baseline/A',['music_01/other/d.sys']),
            group('bb','baseline','baseline/B',['music_01/e.sys'])]
    plan=plan_execution_units(groups)
    assert len(plan['units'])==1
    unit=plan['units'][0]
    assert plan['schema']=='perfsage-execution-units/2'
    assert unit['execution_directory']=='music_01'
    assert [x['selection_id'] for x in unit['members']]==['ta','ta','tb','ba','bb']
    assert unit['correspondence']=='directory_matched'
    assert unit['evidence_comparability']=='unchecked'
    assert unit['unknown_size_count']==5


def test_same_filename_different_case_or_execution_cannot_match():
    plan=plan_execution_units([group('t','target','t',['music_01/xxx/trace.sys']),
                              group('b','baseline','b',['music_02/xxx/trace.sys','camera_01/xxx/trace.sys'])])
    assert len(plan['units'])==3
    assert all(unit['correspondence']=='unmatched' for unit in plan['units'])


def test_unknown_directory_never_matches_other_unknown_directory():
    groups=[group('t','target','t',['trace.ftrace']),group('b','baseline','b',['trace.ftrace'])]
    groups[1]['items'].append(dict(id='missing',kind='trace',size=10))
    plan=plan_execution_units(groups)
    assert len(plan['units'])==3
    assert all(unit['correspondence']=='unknown' for unit in plan['units'])
    assert all(unit['evidence_comparability']=='unchecked' for unit in plan['units'])
    assert plan['units'][-1]['known_bytes']==10


def test_plain_directory_and_labels_are_not_execution_identity():
    assert execution_directory(dict(file_path='capture/debug/a.sys',path_prefix='capture')) is None
    assert execution_directory(dict(name='trace.sys',labels={'test_case':'music_1'})) is None
    assert execution_directory(dict(file_path='DH_ADB123/a.sys',path_prefix='DH_ADB123')) is None


def test_original_trace_path_and_hitrace_suffix_preserve_exact_identity():
    assert execution_directory(dict(trace_path=r'\\server\share\music_launch_123\hitrace\a.sys'))=='music_launch_123'
    assert execution_directory(dict(file_path='root/music_launch_123/hitrace/a.sys',path_prefix='root/music_launch_123/hitrace'))=='music_launch_123'


def test_root_boundary_case_and_complete_case_id_are_preserved():
    assert execution_directory(dict(file_path='capture2/case/id/a.ftrace',path_prefix='capture')) is None
    assert execution_directory(dict(file_path='capture/Case_with_underscores_01/ID/a.sys',path_prefix='capture/'))=='Case_with_underscores_01'
    plan=plan_execution_units([group('t','target','t',['Case_01/id/a.sys']),
                              group('b','baseline','b',['case_01/id/a.sys'])])
    assert len(plan['units'])==2


def test_large_plan_is_deterministic_and_keeps_baseline_only_members():
    groups=[group('t','target','target',[f'case_{i}/xxx/a.sys' for i in range(2000)]),
            group('b','baseline','baseline',[f'case_{i}/yyy/b.sys' for i in range(1,2001)])]
    first=plan_execution_units(groups)
    assert first==plan_execution_units(groups)
    assert len(first['units'])==2001
    assert sum(len(unit['members']) for unit in first['units'])==4000
    assert sum(unit['correspondence']=='directory_matched' for unit in first['units'])==1999
    assert first['units'][-1]['members'][0]['side']=='baseline'
