from copy import deepcopy
import pytest

from test_active_diagnosis import context
from test_report_recovery import Workflow, plain
from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from perfsage.active_diagnosis import ActiveDiagnosisOrchestrator
from perfsage.operation_batching import InMemoryOperationProvider
from perfsage.report_service import FrameReportService
from perfsage.report_recovery import ReportState
from perfsage.operation_pattern_mining import OperationContractError


def test_statistics_then_investigation_then_incremental_frames(tmp_path):
    data = context()
    workflow = Workflow()
    stages = []
    path = tmp_path / 'report.html'

    class Provider(InMemoryOperationProvider):
        def load_operation_catalog(self):
            assert path.is_file() and stages == ['base_frames']
            return super().load_operation_catalog()

    class Analyzer(ActiveDiagnosisOrchestrator):
        def analyze(self, source):
            assert stages[-1] == 'case_statistics'
            assert not workflow.calls
            return super().analyze(source)

    service = FrameReportService(path, workflow=workflow,
        progressive_analyzer=Analyzer(DemoProgressiveTraceProvider(data), max_trace_queries=24),
        on_checkpoint=lambda path, status: stages.append(status['report_stage']))
    service.generate([], operation_context_provider=Provider(data))
    assert stages[:3] == ['base_frames', 'case_statistics', 'case_investigation']
    assert not workflow.calls
    state = ReportState(service.recovery_state_path)
    report = state.get('report')
    views = report['progressive_diagnosis']['scope_views']
    assert all(views[level] for level in ('application', 'test_case', 'operation'))
    assert report['processing_status']['known_jank_frame_count'] == len(data['target']['jank_frames'])
    assert report['processing_status']['status'] == 'partial'
    for row in views['operation']:
        for key in row['impact']['affected_frame_keys']:
            source = next(r for r in data['target']['frames']
                if str(r['trace_path_id']) + '::' + str(r['function_name']) == key)
            assert source['operation_ordinal'] == row['scope']['operation_ordinal']
    first = plain('new-a')
    service.append_frames([first])
    assert len(workflow.calls) == 1
    service.append_frames([first])
    assert len(workflow.calls) == 1
    service.append_frames([plain('new-b')])
    assert len(workflow.calls) == 2 and len(workflow.calls[-1]) == 1
    assert state.get('report')['progressive_diagnosis']['scope_views'] == views
    assert len(state.rows()) == 2


def test_operation_failure_leaves_initial_report(tmp_path):
    data = deepcopy(context())
    data['target']['frames'][0]['thread_id'] = 999999
    workflow = Workflow()
    service = FrameReportService(tmp_path / 'report.html', workflow=workflow)
    with pytest.raises(OperationContractError):
        service.generate([plain('a')], operation_context=data)
    assert service.output_path.is_file()
    assert not workflow.calls
    service.resume()
    assert len(workflow.calls) == 1
    assert service.last_processing_status['operation_stage'] == 'pending'


def test_app_scope_does_not_merge_identical_trial_ids_across_cases():
    from perfsage.active_report_scopes import active_scope_views
    data = context()
    result = ActiveDiagnosisOrchestrator(DemoProgressiveTraceProvider(data), max_trace_queries=24).analyze_test_case(data)
    original = next(c for c in result['issue_cases'] if c['impact']['affected_frame_keys'])
    second = deepcopy(original)
    second['scope']['test_scene_name'] = 'other-case'
    second['issue_case_id'] += '-other'
    index = result['frame_scope_index']
    for field in ('affected_frame_keys', 'negative_frame_keys', 'unknown_frame_keys'):
        for key in second['impact'][field]:
            index[key + '-other'] = dict(index[key], test_scene_name='other-case')
        second['impact'][field] = [key + '-other' for key in second['impact'][field]]
    views = active_scope_views(dict(result, issue_cases=[original, second]))
    app = views['application'][0]
    assert len(views['application']) == 1
    assert app['impact']['verified_frame_count'] == original['impact']['verified_frame_count'] * 2
    assert app['impact']['affected_trials'] == len(original['impact']['trial_ids']) * 2
