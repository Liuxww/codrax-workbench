"""Synthetic raw inputs, actual analysis, six-page report at each checkpoint."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT))

from examples.service_generate_e2e_fixture import build_service_generate_inputs
from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from perfsage.active_diagnosis import ActiveDiagnosisOrchestrator
from perfsage.config import Settings
from perfsage.model import MockModelClient
from perfsage.solution_mining import SolutionMiningWorkflow
from perfsage.report_service import FrameReportService
from perfsage.report_recovery import atomic_text, ReportState


def main():
    inputs = build_service_generate_inputs(False)
    context = inputs['operation_context']
    output = ROOT / 'outputs/staged_active_demo.html'
    saved = set()

    def checkpoint(path, progress):
        stage = progress['report_stage']
        print('CHECKPOINT %s completed_frames=%d path=%s' % (stage, progress['completed_frame_count'], path), flush=True)
        if stage not in saved:
            atomic_text(path.with_name('staged_active_demo_' + stage + '.html'), path.read_text(encoding='utf-8'))
            saved.add(stage)

    settings = Settings(enable_model_refinement=False, solution_cache_path='')
    service = FrameReportService(output,
        workflow=SolutionMiningWorkflow(MockModelClient(), settings),
        progressive_analyzer=ActiveDiagnosisOrchestrator(DemoProgressiveTraceProvider(context), max_trace_queries=128),
        on_checkpoint=checkpoint, recovery_batch_size=8)
    # No completed detailed frame analysis required for the first case reports.
    service.generate([], operation_context=context)
    for offset in range(0, len(inputs['frame_df']), 16):
        service.append_frames(inputs['frame_df'][offset:offset + 16])
    views = ReportState(service.recovery_state_path).get('report')['progressive_diagnosis']['scope_views']
    assert all(views.get(scope) for scope in ('application', 'test_case', 'operation'))
    print({scope: len(rows) for scope, rows in views.items()}, flush=True)
    print(output, flush=True)


if __name__ == '__main__':
    main()
