"""Actual native assembly binds an observed wait to its saved original call."""
import hashlib
import json
from pathlib import Path

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source

FIXTURES = Path(__file__).parent / "fixtures" / "donghu_root_cause_branches"


def _run(tmp_path, *, calls=True, source_id="subject-source"):
    manifest = json.loads((FIXTURES / "manifest.json").read_text(encoding="utf-8"))
    row = next(row for row in manifest["records"] if row["name"] == "sleep_direct_high_load")
    text = (FIXTURES / row["path"]).read_text(encoding="utf-8")
    text = text.replace("waitForData", "H:ExecuteJS")
    if not calls:
        text = "\n".join(line for line in text.splitlines() if "print:" not in line) + "\n"
    path = tmp_path / "blocked-subject.ftrace"
    path.write_text(text, encoding="utf-8")
    source = _source(source_id, path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config()
    config["analysis_policy"].update(manifest["analysis_policy"])
    scope = dict(source_id=source_id, kind="startup", thread_id=row["thread_id"],
                 start_ns=row["start_time_us"]*1000, end_ns=row["end_time_us"]*1000,
                 first_frame_us=row["end_time_us"], application_name="app-main")
    request = _request(dict(run_id="subject-test", config=config, sources=[source], metrics=[],
                            local_scopes=[], comparison_context={}),
                       "subject-test", "subject-test", native_unit.implementation_identity(),
                       kind="startup", rows=[scope])
    request["input_assets"] = [dict(source, cache_directory=str(tmp_path / "facts"))]
    return native_unit.execute(request)["analysis"]["startup_calculations"]["findings"][0]


def test_actual_native_wait_subject_is_original_deepest_call(tmp_path):
    finding = _run(tmp_path)
    primary = finding["primary_conclusion"]
    assert primary["mechanism"] == "sleep_dependency"
    subject = primary["sleep_detail"]["blocked_subject"]
    assert subject["kind"] == "function"
    assert subject["name"] == "H:ExecuteJS"
    assert subject["binding_status"] == "observed_unique"
    ref = subject["call_ref"]
    assert ref["source_id"] == finding["source_id"]
    assert ref["thread_id"] == finding["thread_id"]
    assert ref["field"] == "native_frame_work_facts.functions"
    original = next(row for row in finding["native_frame_work_facts"]["functions"] if row["id"] == ref["id"])
    assert original["name"] == "H:ExecuteJS"
    assert original["source_lines"] == ref["source_lines"]
    assert primary["root_cause_display"]["title"].startswith("H:ExecuteJS被")
    assert primary["sleep_detail"]["blocked_function"] == "H:ExecuteJS"


def test_missing_calls_preserve_actual_thread_subject_without_function(tmp_path):
    finding = _run(tmp_path, calls=False)
    waits = [row for row in finding["hypotheses"] if row["mechanism"] in ("sleep_dependency", "synchronous_wait")]
    assert waits
    for cause in waits:
        subject = cause["sleep_detail"]["blocked_subject"]
        assert subject["kind"] == "thread"
        assert subject["call_ref"] is None
        assert subject["binding_status"] != "observed_unique"
        assert "H:ExecuteJS" not in cause.get("root_cause_display", {}).get("title", "")


def test_subject_source_is_current_source_not_prior_cache(tmp_path):
    finding = _run(tmp_path, source_id="other-source")
    subject = finding["primary_conclusion"]["sleep_detail"]["blocked_subject"]
    assert subject["source_id"] == "other-source"
    assert subject["call_ref"]["source_id"] == "other-source"


def test_unconfirmed_sleep_only_displays_observed_blocking_relation(tmp_path):
    from perfsage.analysis.results import _hypothesis_title, wait_evidence_text
    finding = _run(tmp_path, calls=False)
    cause = next(row for row in finding["hypotheses"] if row["mechanism"] == "synchronous_wait")
    assert cause["status"] == "insufficient"
    detail = cause["sleep_detail"]
    assert detail["blocker_state_observation"]["summary"] == "CPU执行"
    assert cause["root_cause_display"]["title"] == "app-main被MapDataWorker阻塞"
    assert _hypothesis_title(cause) == "app-main被MapDataWorker阻塞"
    assert "CPU执行" in wait_evidence_text(cause)
    assert detail["contribution_ns"] > 0


def test_actual_native_execute_receipt_reduce_preserves_cross_app_causes(tmp_path):
    from contextlib import nullcontext
    from perfsage.vnext.native_checkpoints import _save_outcome
    from test_native_unit_sources_production import TRACE
    config = _config()
    config["frame_platform"] = "aosp"
    identity = native_unit.implementation_identity()
    sources, references, original_causes = [], [], {}
    for number, app in enumerate(("com.demo.one", "com.demo.two")):
        path = tmp_path / ("app-%d.ftrace" % number)
        predecessor=(f'{app}-10 (10) [000] .... 0.998000000: print: B|10|Choreographer#doFrame 41\n'
                     f'{app}-10 (10) [000] .... 0.999999999: print: E\n')
        text = predecessor + TRACE.replace("com.demo.app", app).replace("ShaderCompile", "H:aboutToAppear")
        path.write_text(text, encoding="utf-8")
        source = _source("app-%d" % number, path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        sources.append(source)
        manifest = dict(run_id="category-abi", config=config, sources=[source], metrics=[], local_scopes=[])
        request = _request(manifest, "category-unit-%d" % number, "category-fp", identity)
        request["input_assets"] = [dict(source, cache_directory=str(tmp_path / ("facts-%d" % number)))]
        outcome = native_unit.execute(request)
        finding, = [row for row in outcome['analysis']['findings'] if row.get('metric_kind')=='jank']
        original_causes[source['source_id']]=finding['primary_conclusion']
        references.append(_save_outcome(tmp_path / "receipts", request, outcome, nullcontext, lambda: False))
    manifest = dict(run_id="category-abi", config=config, sources=sources, metrics=[], local_scopes=[])
    result = native_unit.reduce(dict(schema="native-analysis-unit-reduce/1", receipts=references,
                                    frozen_input=dict(manifest=manifest, analysis_fingerprint="category-fp",
                                                      implementation=identity, kind="trace")))
    assert 'root_cause_categories' not in result
    findings = [row for row in result['findings'] if row.get('metric_kind')=='jank']
    assert len(findings)==2
    assert {row['source_id'] for row in findings}==set(original_causes)
    assert {row['scope']['application'] for row in findings}=={'com.demo.one','com.demo.two'}
    for finding in findings:
        cause=finding['primary_conclusion']
        assert cause==original_causes[finding['source_id']]
        assert cause['mechanism']=='function_load'
        assert cause['function']=='H:aboutToAppear'
