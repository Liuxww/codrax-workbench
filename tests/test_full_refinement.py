import json
import pytest
from perfsage.config import Settings
from perfsage.model import MockModelClient
from perfsage.solution_mining import SolutionMiningWorkflow


@pytest.mark.parametrize('limit,expected', [(None, 130), (12, 12)])
def test_all_frames_by_default_explicit_limit_only(monkeypatch, limit, expected):
    monkeypatch.setattr('perfsage.solution_mining._bundled_aosp_source_root', lambda: None)
    rows = [{'trace_path_id': 'trace', 'function_name': str(i), 'app_name': 'app',
             'function_cost': 25, 'codrax_cause_1': 'IO阻塞', 'root_cause_id_1': 'IO',
             'perfsage_category_1': 'io_blocking', 'evidence_1': '读取设置文件',
             'codrax_impact_ms_1': 10, 'cause_source_1': 'rule_confirmed',
             'io_files_json_1': json.dumps([{'path': '/data/user/0/app/shared_prefs/a.xml', 'count': 3}])}
            for i in range(130)]
    workflow = SolutionMiningWorkflow(MockModelClient(), Settings(), max_model_refined_frames=limit)
    result = workflow.run(rows, jank_threshold_ms=16.67)
    assert result['metadata']['model_refined_frame_count'] == expected
    assert result['metadata']['deterministic_frame_count'] == 130 - expected


def test_zero_is_not_a_silent_disable():
    with pytest.raises(ValueError):
        SolutionMiningWorkflow(MockModelClient(), Settings(), max_model_refined_frames=0)
