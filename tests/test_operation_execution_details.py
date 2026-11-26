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

    assert '从操作开始（操作列表边界）到回到前台（0.00 ms / 0.00 ms，边界重合）' == labels[0]
    assert f'<code>{focus}</code>' in labels[1]
    assert '到操作结束（操作列表边界）（10.00 ms / 10.00 ms，仅对照起止时长）' in labels[2]

    end = {side: dict(kind='operation_end') for side in sources}
    labels = execution_stage_labels(execution, [dict(start=start, end=end)])
    assert labels.count('到操作结束') == 1
