from copy import deepcopy
import json
import pytest
from examples.service_generate_e2e_fixture import build_service_generate_inputs
from examples.demo_frame_report_service import _report_data
from perfsage.frame_data import FrameDataAdapter
from perfsage.report_service import build_frame_report_data, build_report_data, attach_scope_handling
from perfsage.report_service import FrameReportService
from perfsage.operation_pattern_mining import OperationContractError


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


def test_overview_groups_every_rank_by_actual_cause_name():
    def row(index, first_cause):
        return {
            'trace_path_id': 'trace', 'function_name': 'frame-%d' % index,
            'app_name': 'app', 'test_scene_name': 'scene',
            'atom_scene_operation': 'operation', 'function_cost': 30,
            'codrax_cause_1': first_cause, 'root_cause_id_1': 'FIRST-%d' % index,
            'perfsage_category_1': 'phase_high_load',
            'evidence_1': 'first evidence', 'codrax_impact_ms_1': 8,
            'cause_source_1': 'codrax_validated',
            'codrax_cause_2': 'A问题', 'root_cause_id_2': 'CAUSE-A',
            'perfsage_category_2': 'sleep_blocking',
            'evidence_2': 'A evidence', 'codrax_impact_ms_2': 5,
            'cause_source_2': 'codrax_validated',
        }

    analysis = FrameDataAdapter().build([row(1, 'B问题'), row(2, 'C问题')])
    overview = build_frame_report_data(analysis)['overview']
    core = {item['root_cause']: item for item in overview['core_issues']}
    distribution = {
        item['root_cause']: item
        for item in overview['root_cause_distribution']
    }

    assert core['A问题']['affected_frames'] == 2
    assert core['A问题']['perfsage_categories'] == ['sleep_blocking']
    assert distribution['A问题']['affected_frames'] == 2
    assert {'A问题', 'B问题', 'C问题'} == set(core)
    assert overview['core_issues'][0]['root_cause'] == 'A问题'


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


def test_generate_rejects_operation_contract_before_workflow(tmp_path):
    class Workflow:
        called = False

        def run(self, frames, **kwargs):
            self.called = True
            return {'solutions': []}

    inputs = build_service_generate_inputs()
    inputs['operation_context']['target']['frames'][0]['thread_id'] = 999999
    workflow = Workflow()
    service = FrameReportService(tmp_path / 'must-not-exist.html', workflow=workflow,
                                 context_validation_mode='strict')

    try:
        service.generate(inputs['frame_df'], operation_context=inputs['operation_context'])
    except OperationContractError as exc:
        assert exc.reason_code == 'MAIN_THREAD_ID_MISMATCH'
    else:
        raise AssertionError('invalid operation_context was accepted')

    assert workflow.called is False
    assert not (tmp_path / 'must-not-exist.html').exists()


def test_from_config_owns_static_runtime_configuration(tmp_path):
    config_path = tmp_path / 'perfsage.local.json'
    output_path = tmp_path / 'configured-report.html'
    config_path.write_text(json.dumps({
        'runtime': {'mode': 'internal'},
        'workflow': {
            'enable_model_refinement': False,
            'code_roots': [],
            'code_index_path': str(tmp_path / 'code-index.sqlite'),
            'solution_cache_path': str(tmp_path / 'solutions.json'),
        },
        'report': {
            'output_path': str(output_path),
            'title': '配置入口报告',
            'jank_threshold_ms': 16.5,
        },
    }), encoding='utf-8')

    service = FrameReportService.from_config(config_path)

    assert service.output_path == output_path
    assert service.code_roots == ()
    assert service.default_jank_threshold_ms == 16.5
    assert service.default_report_title == '配置入口报告'
    with pytest.raises(ValueError, match='does not accept'):
        service.generate([], jank_threshold_ms=18.0)


def test_from_config_does_not_fall_back_to_environment(tmp_path):
    with pytest.raises(ValueError, match='config file not found'):
        FrameReportService.from_config(tmp_path / 'missing-config.json')
