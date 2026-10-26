"""Every root view references the same saved native categories and counts."""
from copy import deepcopy

from perfsage.vnext.root_category_projection import project_categories, attach_overview_roots
from perfsage.vnext.root_cause_report import frame_evidence_summary, project_root_cause_evidence
from test_root_category_projection import saved
from test_window_root_categories import packet


def test_more_than_two_hundred_roots_are_not_lost_between_pages():
    result, frames = saved()
    finding = result['findings'][0]
    prototype = result['root_cause_categories']['categories'][0]
    cause = finding['hypotheses'][0]
    finding['hypotheses'] = []
    categories = []
    for position in range(207):
        current = deepcopy(cause)
        current.update(id='cause-'+str(position), signature_key=['function_load', str(position)])
        finding['hypotheses'].append(current)
        category = deepcopy(prototype)
        # Equal titles must not collapse distinct native identities.
        category.update(id='root-'+str(position), title='Same visible title')
        category['members'][0]['cause_ref'].update(index=position, id=current['id'],
            signature_key=current['signature_key'])
        categories.append(category)
    result['root_cause_categories']['categories'] = categories
    before = deepcopy(result)
    view = project_root_cause_evidence(result, {}, frame_items=frames)
    assert len(view['cases']) == 207 and view['cases_omitted'] == 0
    assert view['frame_roots']['obs'] == [case['id'] for case in view['cases']]
    report = dict(root_cause_evidence=view, overview=dict(version_comparison=dict(target_frame_count=1)))
    attach_overview_roots(report)
    assert len(report['overview']['core_issues']) == 207
    assert [(issue['root_category_id'], issue['affected_frames']) for issue in report['overview']['core_issues']] == [
        (case['id'], case['member_count']) for case in view['cases']]
    assert all(view['samples'][case['sample_ids'][0]]['causes'][0]['title'] == cause['cause'] for case in view['cases'])
    assert result == before


def test_window_card_uses_native_window_membership_not_detail_observation_id():
    result, frames = packet()
    view = project_categories(result, {}, window_frames=frames)
    assert view['frame_roots'] == {'window-2': ['native-load', 'native-lock']}
    result['root_cause_categories']['categories'][0]['members'][0]['cause_ref']['id'] = 'stale'
    partial = project_categories(result, {}, window_frames=frames)
    assert partial['frame_roots'] == {'window-2': ['native-lock']}
    assert partial['cases'][0]['binding_incomplete']


def test_frame_summary_keeps_every_saved_conclusion():
    rows = [dict(root_cause='cause-'+str(index)) for index in range(12)]
    frame = dict(target=dict(analysis_results=rows))
    assert frame_evidence_summary(frame)['target']['analysis_results'] == rows


def test_overview_locations_keep_named_operations_without_inventing_an_ordinal():
    result, frames = saved()
    result['findings'][0]['scope'].update(test_scene_name='case-A', atom_scene_operation='scroll')
    category = result['root_cause_categories']['categories'][0]
    category['members'].append(deepcopy(category['members'][0]))
    before = deepcopy(result)
    view = project_root_cause_evidence(result, {}, frame_items=frames)
    report = dict(root_cause_evidence=view, overview=dict(version_comparison=dict(target_frame_count=1)))
    attach_overview_roots(report)
    issue = report['overview']['core_issues'][0]
    assert issue['main_atom_operations'] == [dict(app_name='app-A', test_scene_name='case-A',
        atom_scene_operation='scroll', affected_frames=1)]
    assert view['cases'][0]['operation_distribution'] == []
    assert view['cases'][0]['overview_locations'][0]['operation_index'] is None
    assert result == before


def test_overview_locations_preserve_application_when_case_and_operation_are_missing():
    result, frames = saved()
    view = project_root_cause_evidence(result, {}, frame_items=frames)
    report = dict(root_cause_evidence=view, overview=dict(version_comparison=dict(target_frame_count=1)))
    attach_overview_roots(report)
    assert report['overview']['core_issues'][0]['main_atom_operations'] == [dict(
        app_name='app-A', test_scene_name='未提供用例', atom_scene_operation='未提供操作', affected_frames=1)]
