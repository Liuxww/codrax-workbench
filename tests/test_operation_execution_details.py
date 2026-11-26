import re

import pytest

from perfsage.vnext.operation_behavior_report import execution_stage_labels


@pytest.mark.parametrize('layer,focus', [
    ('android', 'MSG_WINDOW_FOCUS_CHANGED'),
    ('guest', 'MSG_WINDOW_FOCUS_CHANGED'),
    ('harmony', 'H:onWindowFocusChanged'),
])
def test_execution_details_show_operation_edges_without_counting_them_as_stages(layer, focus):
    sources = {'target': 't', 'baseline': 'b'}
    boundaries = {
        sid: dict(status='verified', basis='operation_list', start_ns=origin, end_ns=origin+50_000_000)
        for sid, origin in (('t', 0), ('b', 100_000_000))
    }
    execution = dict(paired_sources=sources, operation_boundaries=boundaries)
    start = {side: dict(kind='resume', timestamp_ns=boundaries[sid]['start_ns'], layer=layer)
             for side, sid in sources.items()}
    end = {side: dict(kind='focus_change', trace_point=focus, layer=layer,
                      timestamp_ns=boundaries[sid]['end_ns']-10_000_000)
           for side, sid in sources.items()}
    labels = execution_stage_labels(execution, [dict(start=start, end=end)]).split('<br>')

    assert '操作列表边界' in labels[0] and focus in labels[1]
    assert [re.sub(r'<[^>]+>', '', label) for label in labels] == [
        '操作开始 → 回到前台（起点重合）',
        '回到前台 → 窗口焦点变化',
        '窗口焦点变化 → 操作结束（仅起止时长 10.00 ms / 10.00 ms）',
    ]

    end = {side: dict(kind='operation_end') for side in sources}
    labels = execution_stage_labels(execution, [dict(start=start, end=end)])
    assert labels.count('→ 操作结束') == 1
