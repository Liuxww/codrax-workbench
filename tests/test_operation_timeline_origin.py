from perfsage.operation_pattern_mining import OperationPatternMiner


def test_timeline_keeps_pre_first_frame_wait_and_exact_frame_identity():
    rows = [{"trace_path_id": "trace", "function_name": "frame", "kernel_time": 6000,
             "function_cost": 20, "is_display": False}]
    timeline = OperationPatternMiner._timeline(rows, {("trace", "frame")}, 1000)
    point = timeline["points"][0]
    assert point["t_ms"] == 5
    assert point["frame_key"] == "trace::frame"
    assert point["is_jank"] is True
    assert point["is_display"] is False


def test_absent_display_fact_is_not_assumed_to_be_displayed():
    rows = [{"trace_path_id": "trace", "function_name": "frame", "kernel_time": 1000,
             "function_cost": 10}]
    assert OperationPatternMiner._timeline(rows, set(), 0)["points"][0]["is_display"] is None


def test_operation_summary_retains_real_start_for_case_evidence():
    from examples.service_generate_e2e_fixture import build_service_generate_inputs
    context=build_service_generate_inputs()['operation_context']
    result=OperationPatternMiner().analyze(context)
    for pair in result['operation_pair_summaries']:
        for side in ('target','baseline'):
            summary=pair[side]
            raw=next(op for op in context[side]['operations'] if op['test_scene_trial_id']==summary['trial_id']
                     and op['app_name']==summary['app_name'] and op['test_scene_name']==summary['test_scene_name']
                     and op['operation_ordinal']==summary['operation_ordinal'])
            assert summary['operation_start_us']==raw['atom_scene_operate_begin_time']
            assert summary['operation_duration_ms']==raw['atom_scene_duration']*1000
