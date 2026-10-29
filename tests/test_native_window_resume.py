"""A bounded SYS unit resumes without acquiring or computing completed frames."""
from contextlib import nullcontext
import pytest

from test_native_window_facts import request
from perfsage import native_unit
from perfsage.vnext import native_execution, completed_frames, frame_card_records


@pytest.mark.parametrize("legacy_lookup", [False, True])
def test_completed_sys_window_unit_skips_sources_and_native_on_resume(tmp_path, monkeypatch, legacy_lookup):
    fixture = request(tmp_path, paired=True)
    manifest = fixture["manifest"]
    config = manifest["config"]
    config["frame_fact_window_ms"] = 500
    value = native_execution._request(manifest, "resume-sys", "resume-fingerprint",
                                     native_unit.implementation_identity(), output_profile="report")
    value.update(final_frame_results=True, frame_cards_only=True)
    jobs = [dict(batch=dict(sources=value["manifest"]["sources"]), request=value)]
    if legacy_lookup:
        # The old orchestration appended the window only after preparation.
        # Write that exact request identity through the real native producer.
        legacy = dict(value, input_assets=fixture["input_assets"], frame_fact_window_ms=500)
        outcome = frame_card_records.prepare(native_unit.execute(legacy), manifest)
        references = [completed_frames.save(tmp_path, legacy, outcome, nullcontext, lambda: False)]
    else:
        references = native_execution._execute_jobs(
            tmp_path, jobs, config, 1, nullcontext, lambda: False,
            resume=False, parallel=False)
    assert len(references) == 1 and references[0]["reusable"]

    def forbidden(*args, **kwargs):
        raise AssertionError("completed SYS window unit acquired sources or ran native again")

    monkeypatch.setattr(native_execution, "prepare_sources", forbidden)
    monkeypatch.setattr(native_unit, "execute", forbidden)
    monkeypatch.setattr(native_unit, "execute_owned", forbidden)
    # A fresh request also has to read checkpoints written before this fix.
    value = native_execution._request(manifest, "resume-sys", "resume-fingerprint",
                                     native_unit.implementation_identity(), output_profile="report")
    value.update(final_frame_results=True, frame_cards_only=True)
    jobs[0]["request"] = value
    replayed = []
    resumed = native_execution._execute_jobs(
        tmp_path, jobs, config, 1, nullcontext, lambda: False,
        resume=True, parallel=False, on_unit=lambda job, outcome: replayed.append(outcome))
    assert len(replayed) == 1
    assert resumed[0]["request_identity"] == references[0]["request_identity"]


def test_fragment_inventory_does_not_receive_analysis_window(tmp_path, monkeypatch):
    manifest = request(tmp_path, paired=True)["manifest"]
    config = manifest["config"]
    config["frame_fact_window_ms"] = 500
    value = native_execution._request(manifest, "inventory", "inventory-fingerprint",
                                     native_unit.implementation_identity(), output_profile="report")
    value["planning_mode"] = "fragment_inventory"
    execute = native_unit.execute
    observed = []

    def inspect(request, *args, **kwargs):
        assert "frame_fact_window_ms" not in request
        observed.append(request["planning_mode"])
        return execute(request, *args, **kwargs)

    monkeypatch.setattr(native_unit, "execute", inspect)
    native_execution._execute_jobs(
        tmp_path, [dict(batch=dict(sources=manifest["sources"]), request=value)],
        config, 1, nullcontext, lambda: False, resume=False, parallel=False)
    assert observed == ["fragment_inventory"]
