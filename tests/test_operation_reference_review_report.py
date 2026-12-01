from perfsage.vnext.operation_ledger import render_sections


def test_reference_review_survives_missing_stage_windows_and_preserves_evidence_scope():
    rows = [
        dict(side='target', observation_id='target-1', execution_id='run', decision='retain',
             admitted=[dict(source_id='base',frame_id=101)]),
        dict(side='target', observation_id='target-2', execution_id='run', decision='unreviewed'),
        dict(side='target', observation_id='target-2', execution_id='run', decision='comparable_group',
             matching_scope='same_operation_stage', admitted=[dict(source_id='base',frame_id=102),
                                                           dict(source_id='base',frame_id=103)]),
        dict(side='target', observation_id='target-3', execution_id='run', decision='unreviewed',
             saved_operation_references=[dict(source_id='other',frame_id=104)]),
        dict(side='target', observation_id='target-4', execution_id='run', decision='unreviewed',
             operation_reference_windows={'base':(100,200),'target':(200,300)}),
        dict(side='target', observation_id='target-5', execution_id='run', decision='unreviewed'),
        dict(side='baseline', observation_id='baseline-1', execution_id='run', decision='unreviewed'),
    ]
    summary, details = render_sections(operation=dict(target_count=5, baseline_count=1,
        count_comparison_available=True), execution_flow=dict(windows={},executions=[]), reference_review=rows)
    assert '已复核 5 个目标帧' in summary
    for label in ('已核实唯一对应', '有帧或点位参照', '仅有共同阶段或操作区间', '仅有待核验候选', '缺少可用参照'):
        assert label + ' 1 帧' in summary
    assert '当前没有可比区间' not in summary
    assert '<!-- fact:operation-coverage:' in summary
    assert details.count('目标观测 target-2') == 1
    assert 'base / 帧 102' in details and 'base / 帧 103' in details
    assert '候选 other / 帧 104' in details and 'base [100, 200) ns' in details
    assert 'baseline-1' not in details
