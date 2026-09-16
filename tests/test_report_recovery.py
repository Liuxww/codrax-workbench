from copy import deepcopy
import json
import logging
from pathlib import Path
import pytest

from perfsage.frame_data import FrameDataError
from perfsage.report_service import FrameReportService
from perfsage.report_recovery import ReportState, atomic_text


def plain(name):
    return {"trace_path_id": "trace", "function_name": name, "function_cost": 30,
            "app_name": "app", "test_scene_name": "case", "atom_scene_operation": "step"}


def structured():
    return {"perfsage_context": json.loads((Path(__file__).parents[1] /
        "examples/perfsage_context_internal.json").read_text(encoding="utf-8"))}


class Workflow:
    def __init__(self):
        self.calls = []
        self.fail = False

    def run(self, rows, **kwargs):
        self.calls.append(deepcopy(rows))
        if self.fail:
            raise RuntimeError("intentional test failure")
        return {"solutions": []}


def test_invalid_frame_preserves_report_and_repair_only_calls_failed_frame(tmp_path, caplog, request):
    logger = logging.getLogger("perfsage.pipeline")
    logger.addHandler(caplog.handler)
    request.addfinalizer(lambda: logger.removeHandler(caplog.handler))
    corrected = structured()
    invalid = deepcopy(corrected)
    del invalid["perfsage_context"]["root_causes"][0]["perfsage_category"]
    workflow = Workflow()
    service = FrameReportService(tmp_path / "report.html", workflow=workflow)
    result = service.generate([plain("valid"), invalid])
    assert result.is_file()
    assert len(workflow.calls) == 1 and len(workflow.calls[0]) == 1
    report = ReportState(service.recovery_state_path).get("report")
    assert report["overview"]["version_comparison"]["target_frame_count"] == 2
    assert len(report["frame"]["items"]) == 2
    assert report["processing_status"]["context_invalid_frame_count"] == 1
    assert "perfsage_category" in caplog.text and "report_frame_validation" in caplog.text
    assert "target-frame-12345" in caplog.text
    html = result.read_text(encoding="utf-8")
    assert "部分建议尚未完成" not in html
    assert "建议暂未生成：" not in html
    # New service instance stands in for a restarted process. No upstream reload.
    restarted = FrameReportService(result, workflow=workflow)
    restarted.repair_frames([corrected])
    assert len(workflow.calls) == 2 and workflow.calls[-1] == [corrected]
    assert restarted.last_processing_status["completed_frame_count"] == 2
    assert restarted.last_processing_status["status"] == "complete"
    restarted.resume()
    restarted.render_saved_report()
    assert len(workflow.calls) == 2


def test_bad_json_and_identity_do_not_abort_other_rows(tmp_path):
    service = FrameReportService(tmp_path / "report.html", workflow=Workflow())
    malformed = dict(plain("bad-json"), perfsage_context="<not json>")
    service.generate([plain("valid"), malformed, {"function_cost": 20}])
    status = service.last_processing_status
    assert status["input_frame_count"] == 3
    assert status["completed_frame_count"] == 1
    assert status["context_invalid_frame_count"] == 2
    assert status["displayed_frame_count"] == 2
    service.repair_frames(replacements={"unidentified:2": plain("repaired")})
    assert service.last_processing_status["completed_frame_count"] == 2
    assert service.last_processing_status["context_invalid_frame_count"] == 1


def test_duplicates_are_quarantined_not_silently_overwritten(tmp_path):
    service = FrameReportService(tmp_path / "report.html", workflow=Workflow())
    service.generate([plain("same"), plain("same"), plain("valid")])
    assert service.last_processing_status["context_invalid_frame_count"] == 2
    assert service.last_processing_status["completed_frame_count"] == 1
    assert service.last_processing_status["input_frame_count"] == 3


def test_successful_batch_survives_interrupt_and_resumes_remaining(tmp_path):
    class Interrupted(Workflow):
        def run(self, rows, **kwargs):
            if len(self.calls) == 1:
                raise KeyboardInterrupt()
            return super().run(rows, **kwargs)
    workflow = Interrupted()
    service = FrameReportService(tmp_path / "report.html", workflow=workflow, recovery_batch_size=1)
    with pytest.raises(KeyboardInterrupt):
        service.generate([plain("a"), plain("b")])
    assert service.output_path.is_file()
    saved = ReportState(service.recovery_state_path).get("report")
    assert saved["processing_status"]["completed_frame_count"] == 1
    # Keep the same implementation identity, allow its next call to complete.
    workflow.calls = []
    service.resume()
    assert workflow.calls == [[plain("b")]]


def test_analysis_failure_is_visible_and_retryable(tmp_path):
    workflow = Workflow()
    workflow.fail = True
    service = FrameReportService(tmp_path / "report.html", workflow=workflow)
    service.generate([plain("a")])
    assert service.last_processing_status["analysis_failed_frame_count"] == 1
    assert service.output_path.is_file()
    workflow.fail = False
    service.resume()
    assert service.last_processing_status["status"] == "complete"


def test_strict_mode_remains_available_and_does_not_sanitize_input(tmp_path):
    from perfsage.frame_data import FrameDataAdapter
    class StrictWorkflow(Workflow):
        def run(self, rows, **kwargs):
            FrameDataAdapter().build(rows)
            return super().run(rows, **kwargs)
    service = FrameReportService(tmp_path / "strict.html", workflow=StrictWorkflow(), context_validation_mode="strict")
    with pytest.raises(FrameDataError):
        service.generate([dict(plain("a"), perfsage_context="broken")])
    assert not service.output_path.exists()


def test_replace_dataset_does_not_leak_old_cached_frames(tmp_path):
    workflow = Workflow()
    service = FrameReportService(tmp_path / "report.html", workflow=workflow)
    service.generate([plain("old")])
    service.generate([plain("new")])
    state = ReportState(service.recovery_state_path)
    assert [e["row"]["function_name"] for e in state.rows()] == ["new"]
    assert state.get("report")["processing_status"]["input_frame_count"] == 1
    with pytest.raises(FrameDataError):
        service.repair_frames([plain("new")])


def test_atomic_write_failure_keeps_last_readable_report(tmp_path, monkeypatch):
    path = tmp_path / "report.html"
    atomic_text(path, "old report")
    def fail(*args):
        raise OSError("simulated replace failure")
    monkeypatch.setattr("perfsage.report_recovery.os.replace", fail)
    with pytest.raises(OSError):
        atomic_text(path, "new report")
    assert path.read_text(encoding="utf-8") == "old report"
    assert not list(tmp_path.glob("*.tmp"))


def test_recovery_keeps_precomputed_operation_artifacts(tmp_path):
    workflow = Workflow()
    service = FrameReportService(tmp_path / "report.html", workflow=workflow)
    service.generate([plain("a")])
    state = ReportState(service.recovery_state_path)
    # Snapshot of real integration artifacts is tested by service tests; here
    # assert recovery never calls any upstream provider or discards stored data.
    state.put("extras", {"progressive_result": {"schema_version": "active_diagnosis_batch/0.1",
        "summary": {"target_frame_count": 1}, "issue_cases": [], "diagnostics": {"retained": True}}})
    service.resume()
    assert len(workflow.calls) == 1
    assert state.get("report")["progressive_diagnosis"]["diagnostics"]["retained"] is True


def test_missing_duration_keeps_input_count_without_fabricating_duration(tmp_path):
    row = plain("bad")
    del row["function_cost"]
    service = FrameReportService(tmp_path / "report.html", workflow=Workflow())
    service.generate([row])
    report = ReportState(service.recovery_state_path).get("report")
    assert report["overview"]["version_comparison"]["target_frame_count"] == 1
    assert report["frame"]["items"] == []
    assert report["processing_status"]["context_invalid_frame_count"] == 1
