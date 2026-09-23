from copy import deepcopy

import pytest

from perfsage.frame_behavior import drawing_behavior_findings
from perfsage.analysis_state import AnalysisState
from perfsage.unified_case_analysis import UnifiedCaseAnalyzer
from perfsage.scoped_preview import problem_focus, evidence_tables
from test_operation_first import dataset, prepared, Recording


def context():
    data = dataset(count=3, janks=2)
    for side, origin, offsets in [('target', 100000, [100, 300, 800]),
                                  ('baseline', 9000000, [0, 700, 800])]:
        rows = data[side]['frames']
        for row, offset in zip(rows, offsets):
            row['kernel_time'] = origin+offset*1000
        data[side]['jank_frames'] = deepcopy(rows[:2]) if side=='target' else []
        data[side]['events'] = []
        data[side]['operations'] = [dict(rows[0], atom_scene_operate_begin_time=origin, atom_scene_duration=1)]
    return data


def test_interval_behavior_explains_increment_without_claiming_slow_frame_cause():
    item = drawing_behavior_findings(prepared(context()))[0]
    info = item['drawing_behavior_evidence']
    assert info['operation_net_delta'] == info['interval_jank_delta'] == 2
    assert info['remaining_net_delta'] == 0
    assert item['impact']['affected_frames'] == 2
    assert item['impact']['expected_benefit_frames'] is None and not item['root_causes']
    assert info['intervals'][0]['baseline_start_ms'] == 100
    assert '应用绘制行为差异' in problem_focus([item])
    assert '目标丢帧 2 次，基线 0 次，净增 2 次' in evidence_tables(item, 'difference')


@pytest.mark.parametrize('case', ['overlap', 'coverage', 'fragment_gap', 'unmatched_events', 'missing_catalog', 'missing_baseline', 'wrong_trial', 'jank_only'])
def test_absence_is_not_inferred_from_incomplete_or_noncorresponding_data(case):
    data = context()
    if case=='overlap':
        # Frame starts before both target frames, but overlaps their full range.
        data['baseline']['frames'][0]['function_cost'] = 600
    elif case=='coverage':
        data['baseline']['operations'][0]['atom_scene_duration'] = .05
    elif case=='fragment_gap':
        data['baseline']['operations'][0]['operation_segments_us'] = [[9000000, 9050000], [9700000, 10000000]]
    elif case=='unmatched_events':
        data['target']['events'] = [dict(data['target']['frames'][0], timestamp=100000, status='input', type='click', thread_name='reader')]
    elif case=='missing_catalog':
        data['baseline']['operations'] = []
    elif case=='missing_baseline':
        data['baseline']['frames'] = []
    elif case=='wrong_trial':
        for table in ('frames', 'operations'):
            for row in data['baseline'][table]: row['test_scene_trial_id'] = 2
    elif case=='jank_only':
        data['baseline']['frames'][0]['frame_source'] = 'jank_only'
    assert not drawing_behavior_findings(prepared(data))


def test_baseline_janks_elsewhere_offset_interval_increase():
    data = context()
    data['baseline']['jank_frames'] = deepcopy(data['baseline']['frames'][1:2])
    item = drawing_behavior_findings(prepared(data))[0]
    info = item['drawing_behavior_evidence']
    assert info['interval_jank_delta'] == 2 and info['operation_net_delta'] == 1
    assert info['remaining_net_delta'] == -1
    assert '其余区间净差值为 -1 次' in evidence_tables(item, 'difference')


def test_event_alignment_uses_each_trace_clock_and_filters_overlapping_normal_frame():
    data = context()
    for side, stamp in [('target', 100000), ('baseline', 9300000)]:
        data[side]['events'] = [dict(data[side]['frames'][0], timestamp=stamp,
            status='input', type='click', thread_name='reader')]
    item = drawing_behavior_findings(prepared(data))[0]
    info = item['drawing_behavior_evidence']
    # The target's 300 ms frame maps to 600 ms and overlaps the normal baseline
    # frame at 700 ms. Only the target's first jank has no baseline drawing.
    assert info['interval_jank_delta'] == 1
    assert info['intervals'][0]['target_start_ms'] == 100
    assert info['intervals'][0]['baseline_start_ms'] == 400
    assert info['intervals'][0]['anchor'] == '第1次点击'


def test_different_trial_behavior_evidence_is_not_merged_by_same_title():
    from perfsage.scoped_preview import _focus_problems
    first = drawing_behavior_findings(prepared(context()))[0]
    second = deepcopy(first)
    second['scope']['test_scene_trial_id'] = '2'
    second['problem_id'] = 'second'
    second['impact']['affected_frame_keys'] = ['second-frame']
    assert len(_focus_problems([first, second])) == 2


def test_official_analyzer_includes_behavior_finding_and_prioritizes_focus(tmp_path):
    data = context()
    result = UnifiedCaseAnalyzer(AnalysisState(tmp_path/'behavior.db', 'test'), Recording(data)).run(data)
    item = next(p for p in result['problems'] if p.get('drawing_behavior_evidence'))
    assert item['drawing_behavior_evidence']['interval_jank_delta'] == 2
    assert result['problems'][0]['problem_id'] == item['problem_id']
    assert '应用绘制行为差异' in problem_focus(result['problems'])
