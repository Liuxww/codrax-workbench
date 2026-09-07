from copy import deepcopy
from examples.service_generate_e2e_fixture import build_service_generate_inputs
from examples.demo_frame_report_service import _report_data
from perfsage.frame_data import FrameDataAdapter
from perfsage.report_service import build_frame_report_data, build_report_data, attach_scope_handling
from perfsage.report_service import FrameReportService


def test_demo_uses_production_mapper():
    assert _report_data is build_frame_report_data
    rows = build_service_generate_inputs()['frame_df']
    report = build_report_data(rows, portfolio={'solutions': []})
    assert len(report['frame']['items']) == len(rows)
    assert report['frame']['items'][0]['baseline_match']['score'] is None
    assert 'external_validation' not in report


def test_scope_actions_follow_actual_frame_evidence_not_category():
    a = {'title': '文件重复读取', 'root_causes': ['IO'], 'actions': [{'change': '缓存设置文件并在写入时失效'}]}
    b = {'title': '资源文件读取', 'root_causes': ['IO'], 'actions': [{'change': '将资源文件读取移出首帧'}]}
    def pair(keys):
        return {'target': {'timeline': {'points': [{'frame_key': k} for k in keys]}}}
    report = {'solutions': {'frame': {'a': [a], 'b': [b], 'c': [a]}},
              'operation_mining': {'operation_pair_summaries': [pair(['a','c']), pair(['b']), pair(['missing'])]}}
    original = deepcopy(report['solutions'])
    attach_scope_handling(report)
    pairs = report['operation_mining']['operation_pair_summaries']
    assert len(pairs[0]['handling_advice']) == 1
    assert pairs[0]['handling_advice'][0]['frame_keys'] == ['a','c']
    assert pairs[0]['handling_advice'][0]['actions'] != pairs[1]['handling_advice'][0]['actions']
    assert pairs[2]['handling_advice'] == []
    assert report['solutions'] == original


def test_production_generate_renders_without_external_flags(tmp_path):
    class Workflow:
        def run(self, frames, **kwargs):
            assert kwargs['report_context'] == {}
            assert kwargs['code_roots'] is None
            return {'solutions': []}
    rows = build_service_generate_inputs()['frame_df']
    service = FrameReportService(tmp_path / 'report.html', workflow=Workflow())
    path = service.generate(rows)
    html = path.read_text(encoding='utf-8')
    assert 'REPORT_DATA' in html
    assert 'operation_evidence' in html or 'PerfSageOperationEvidence' in html
    assert service.last_portfolio == {'solutions': []}
