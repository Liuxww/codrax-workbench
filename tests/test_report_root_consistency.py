"""Rollback keeps frame-local conclusions separate from native root categories."""
from copy import deepcopy

from perfsage.vnext.report_conclusions import finalize_conclusions
from perfsage.vnext.root_cause_report import attach_to_report, frame_evidence_summary
from test_root_category_projection import saved


def test_frame_summary_restores_six_cause_sample_limit():
    rows = [dict(root_cause='cause-'+str(index)) for index in range(12)]
    frame = dict(target=dict(analysis_results=rows))
    assert frame_evidence_summary(frame)['target']['analysis_results'] == rows[:6]
    assert len(frame['target']['analysis_results']) == 12


def test_frame_conclusions_restore_five_row_limit_and_omitted_count():
    rows = [dict(root_cause='cause-'+str(index), evidence='saved', status='supported') for index in range(9)]
    result, _, omitted = finalize_conclusions(rows)
    assert len(result) == 5 and omitted == 4


def test_native_categories_do_not_replace_saved_overview_or_frame_roots():
    result, frames = saved()
    overview = dict(version_comparison=dict(target_frame_count=1),
                    core_issues=[dict(root_cause='OriginalFirst', affected_frames=1)],
                    root_cause_distribution=[dict(root_cause='OriginalFirst', affected_frames=1)])
    report = dict(overview=deepcopy(overview))
    before = deepcopy(result)
    attach_to_report(report, result, frame_items=frames)
    assert report['overview'] == overview
    assert 'frame_roots' not in report['root_cause_evidence']
    assert [row['title'] for row in report['root_cause_evidence']['cases']] == ['SavedFunction高负载', 'SavedLock等待']
    assert result == before


def test_category_limit_does_not_change_saved_frame_total():
    result, frames = saved()
    prototype = result['root_cause_categories']['categories'][0]
    result['root_cause_categories']['categories'] = [dict(prototype, id='root-'+str(i)) for i in range(207)]
    report = dict(overview=dict(version_comparison=dict(target_frame_count=1)))
    attach_to_report(report, result, frame_items=frames)
    assert len(report['root_cause_evidence']['cases']) == 200
    assert report['root_cause_evidence']['cases_omitted'] == 7
    assert report['overview']['version_comparison']['target_frame_count'] == 1
