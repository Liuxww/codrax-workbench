"""Generate partial and repaired reports using the actual deterministic workflow."""
from copy import deepcopy
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from examples.service_generate_e2e_fixture import build_service_generate_inputs
from perfsage.config import Settings
from perfsage.model import MockModelClient
from perfsage.solution_mining import SolutionMiningWorkflow
from perfsage.report_service import FrameReportService
from perfsage.report_recovery import atomic_text


def main():
    rows = deepcopy(build_service_generate_inputs(False)["frame_df"][:4])
    corrected = deepcopy(rows[1])
    del rows[1]["perfsage_context"]["root_causes"][0]["perfsage_category"]
    settings = Settings(enable_model_refinement=False, solution_cache_path="")
    workflow = SolutionMiningWorkflow(MockModelClient(), settings)
    service = FrameReportService(ROOT / "outputs/report_recovery_demo.html", workflow=workflow, recovery_batch_size=2)
    service.generate(rows)
    assert service.last_processing_status["context_invalid_frame_count"] == 1
    partial = ROOT / "outputs/report_recovery_demo_partial.html"
    atomic_text(partial, service.output_path.read_text(encoding="utf-8"))
    service.repair_frames([corrected])
    assert service.last_processing_status["status"] == "complete"
    print("Partial: %s" % partial)
    print("Repaired: %s" % service.output_path)


if __name__ == "__main__":
    main()
