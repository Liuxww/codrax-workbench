"""Generate the full six-page report from raw end-to-end fixture data.

This file is intentionally runnable as ``python examples/run_service_generate_e2e_demo.py``.
"""
from pathlib import Path
import json
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
for import_root in (PROJECT_ROOT, PROJECT_ROOT / "src"):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

from examples.demo_frame_report_service import DemoFrameReportService
from examples.service_generate_e2e_fixture import run_generate


if __name__ == "__main__":
    trace_preview = '--trace-evidence-preview' in sys.argv
    output = PROJECT_ROOT / "outputs" / ("frame_trace_evidence_preview.html" if trace_preview else "service_generate_e2e_demo.html")
    # Use --real-model only with an approved configured endpoint. The fixture
    # remains synthetic; this never grants permission to export internal data.
    print(run_generate(DemoFrameReportService(output, use_configured_model="--real-model" in sys.argv,
                                            trace_preview=trace_preview), trace_gallery=trace_preview))
    diagnostics_path = output.with_suffix(".diagnostics.json")
    print(diagnostics_path)
    diagnostics = json.loads(diagnostics_path.read_text(encoding="utf-8"))
    refined = int(diagnostics.get("model_refined_frame_count") or 0)
    failed_batches = int(diagnostics.get("model_failed_batch_count") or 0)
    attempts = int(diagnostics.get("model_attempts") or 0)
    final_validation = (
        "partial_passed" if refined and failed_batches else
        "passed" if refined else
        "failed" if attempts else "not_called"
    )
    print(json.dumps({
        "model_final_status": final_validation,
        "model_attempts": attempts,
        "rejected_attempts": diagnostics.get("validation_rejections", 0),
        "fallback_reason": diagnostics.get("model_fallback_reason"),
        "model_refined_frames": diagnostics.get("model_refined_frame_count", 0),
        "deterministic_frames": diagnostics.get("deterministic_frame_count", 0),
        "model_batch_size": diagnostics.get("model_batch_size"),
        "failed_batches": failed_batches,
    }, ensure_ascii=False))
