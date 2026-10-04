from perfsage.startup_result import compact_startup_result, feature_path_keys
from perfsage.startup_report import representative


def test_compact_preserves_evidence_without_mutating_analysis():
    row=dict(features=[dict(path=['root','leaf'],duration_ms=4)],
             slices=[dict(name='leaf')],execution_tracks=[dict(segments=[])],
             time_budget=[dict(duration_ms=4)],trace_view=dict(tracks=[dict(events=[])]),
             flow_analysis=dict(stages=[]),presentation_links=dict(application=dict(fence_serial='12')))
    result=dict(startups=[row],findings=[dict(name='leaf')])
    saved=compact_startup_result(result)
    small=saved['startups'][0]
    assert not {'features','slices','time_budget','execution_tracks'} & small.keys()
    assert feature_path_keys(row)==feature_path_keys(small)
    assert small['trace_view']==row['trace_view']
    assert small['presentation_links']==row['presentation_links']
    assert saved['findings']==result['findings']
    assert 'slices' in row and 'features' in row
    assert compact_startup_result(saved)==saved


def test_legacy_svg_fallback_and_baseline_selection_preserved():
    def row(path,kind='cold'):
        return dict(application_name='app',startup_type=kind,features=[dict(path=path)],
                    slices=[],execution_tracks=[dict(segments=[])],time_budget=[])
    target=row(['root','leaf']);bases=[row(['other']),row(['root','leaf'])]
    compact=compact_startup_result(dict(startups=[target,*bases]))['startups']
    assert 'execution_tracks' in compact[0] and 'slices' in compact[0]
    assert representative(target,bases)==bases[1]
    assert representative(compact[0],compact[1:])==compact[2]
