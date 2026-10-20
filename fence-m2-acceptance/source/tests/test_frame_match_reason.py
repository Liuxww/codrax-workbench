from copy import deepcopy
from perfsage.frame_match_reason import match_reason


def test_first_frame_reason_uses_confirmed_event_without_scores():
    match = dict(position_evidence=dict(basis='first_main_frame'), event_anchor=dict(
        semantic_confirmed=True, event_identity=['resume', 1], semantic_identity='MusicActivity'),
        reasons=['行为身份 0.712；时间及事件链融合 0.712（非准确率）'])
    before = deepcopy(match)
    assert match_reason(match) == '相同resume（MusicActivity）后的首帧'
    assert match == before


def test_shared_marker_reason_keeps_only_direct_basis():
    assert match_reason(dict(reasons=['行为身份 0.712',
        '双侧局部共有点位：serviceCreate: CreateServiceData、measure、layout',
        '时间参照 markFrameSchedEnd：衰减置信度 0.000'])) == '基于共同serviceCreate: CreateServiceData、measure点位'


def test_conflicting_position_is_not_described_as_first_frame():
    match = dict(position_evidence=dict(basis='first_main_frame', event='resume'),
                 position_conflict_baseline_frame_key='another', reasons=['双侧局部共有点位：layout'])
    assert match_reason(match) == '基于共同layout点位（存在近似候选）'


def test_summary_is_used_without_changing_detailed_reasons():
    assert match_reason(dict(reason_summary='相同点击后的首帧', reasons=['详细诊断'])) == '相同点击后的首帧'
