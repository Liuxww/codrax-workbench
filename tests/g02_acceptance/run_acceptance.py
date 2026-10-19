"""A16/G02 frozen engineering instances. Never updates expectations or baselines."""
import argparse
from collections import Counter
from contextlib import nullcontext
import hashlib
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EXPECTED_FREEZE_SHA256 = "3ae8f05118cb612476e7c63c71bd9f7d9257ea4ffb97caaa173a5d127395d112"
sys.path.insert(0, str(ROOT / "src"))


class FreezeViolation(RuntimeError):
    pass


class WaitingForDelivery(RuntimeError):
    pass


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def relative_file(root, name):
    path = (root / name).resolve()
    if root.resolve() not in path.parents:
        raise FreezeViolation("input path escapes frozen corpus")
    return path


def verify_freeze(root=HERE, repository=ROOT):
    if root.resolve() == HERE.resolve() and digest(root / "freeze.json") != EXPECTED_FREEZE_SHA256:
        raise FreezeViolation("acceptance freeze authority changed; no regenerate/update supported")
    freeze = json.loads((root / "freeze.json").read_text(encoding="utf-8"))
    if freeze.get("schema") != "g02-independent-freeze/1":
        raise FreezeViolation("unsupported acceptance freeze")
    for name, expected in freeze["files"].items():
        path = relative_file(root, name)
        if not path.is_file() or digest(path) != expected:
            raise FreezeViolation("frozen input/expectation changed: " + name)
    for name, expected in freeze["existing_baselines"].items():
        path = relative_file(repository, name)
        if not path.is_file() or digest(path) != expected:
            raise FreezeViolation("existing frozen baseline changed: " + name)
    return freeze


def check_suite(suite):
    assert suite["schema"] == "g02-independent-suite/1"
    ids = [case["id"] for case in suite["cases"]]
    assert len(ids) == len(set(ids))
    assert set(case["track"] for case in suite["cases"]) == {1, 2, 3, 4, 5}
    assert {"frame_jank", "startup_delay", "interaction_latency"} == set(suite["objectives"])
    for case in suite["cases"]:
        assert case["input"] and case["expected"] and case["product_path"]
        assert case["provenance"] == "A16 independent synthetic; not production data"
        assert case["development_fixture_reuse"] is False
        assert case["objectives"] and set(case["objectives"]) <= set(suite["objectives"])
        assert case["expected_basis"] and case["negative_control"]
        assert case["adapter"] in ("python_boundary", "native_trace", "pending_contract")
        if case["adapter"] == "pending_contract":
            assert case["wait_for"] and case["acceptance_assertions"]
    assert suite["thresholds"]["correctness"]["false_promotion_allowed"] == 0
    assert suite["thresholds"]["real_business_gain"]["synthetic_can_prove_gain"] is False


def check_expected(actual, expected):
    if "equals" in expected:
        assert actual == expected["equals"], (actual, expected)
    for key, value in expected.get("subset", {}).items():
        assert actual[key] == value, (key, actual.get(key), value)
    for key in expected.get("absent", []):
        assert key not in actual, key


def python_boundary(case, directory):
    value = case["input"]
    name = value["operation"]
    if name == "validate_plan":
        from perfsage.workbench.assistant import validate_plan
        return validate_plan(value["value"], value["message"], value.get("context", {}))
    if name == "resolve_job":
        from perfsage.workbench.assistant_actions import resolve_job
        return resolve_job(value.get("job_id", ""), value["message"], value.get("context", {}))
    if name == "validate_parameters":
        from perfsage.workbench.assistant_actions import validate_parameters
        return validate_parameters(value["action"], value["value"], value["message"], value.get("context", {}))
    if name == "assistant_plan":
        from perfsage.workbench.assistant import plan
        def forbidden_model(*args, **kwargs):
            raise AssertionError("unexpected model call from deterministic test")
        result = plan({"llm": {"enabled": False}}, value["message"],
                      call=forbidden_model, context=value.get("context", {}))
        return {"action": result["plan"]["action"], "source": result["source"],
                "execution": result.get("execution"), "parameters": result["plan"].get("parameters", {})}
    if name == "public_job":
        from perfsage.workbench.contracts import public_job
        return public_job(value["row"], value.get("allowed_actions", []))
    if name in ("history_reuse", "history_tamper", "history_missing"):
        from perfsage.vnext.history_snapshots import freeze_history
        selected = value["selected_runs"]
        revisions = value["revisions"]
        calls = []
        def reader(ids):
            calls.append(list(ids))
            return revisions
        if name == "history_missing":
            return freeze_history(directory, "g02-fingerprint", selected, reader, nullcontext,
                                  require_existing=True)
        first = freeze_history(directory, "g02-fingerprint", selected, reader, nullcontext)
        path = directory / "native-history-input.json"
        before = digest(path)
        if name == "history_tamper":
            saved = json.loads(path.read_text(encoding="utf-8"))
            saved["revisions"][0]["revision"] = 99
            path.write_text(json.dumps(saved), encoding="utf-8")
        def forbidden_reader(ids):
            raise AssertionError("resume reselected current history")
        second = freeze_history(directory, "g02-fingerprint", selected, forbidden_reader, nullcontext)
        return {"same_revisions": first == second == revisions, "reader_calls": len(calls),
                "unchanged_snapshot": before == digest(path)}
    raise FreezeViolation("unknown test adapter: " + name)


def verify_candidate(library, metadata=None):
    if library is None:
        raise WaitingForDelivery("G01 bound candidate not supplied; default DLL and Python fallback forbidden")
    library = Path(library).resolve()
    default = ROOT / "build" / ("perfsage_vnext.dll" if sys.platform == "win32" else "libperfsage_vnext.so")
    if library == default.resolve():
        raise FreezeViolation("default library is not an independent G01 candidate")
    metadata = Path(metadata) if metadata else library.with_suffix(library.suffix + ".build.json")
    if not library.is_file() or not metadata.is_file():
        raise WaitingForDelivery("candidate or existing native build sidecar missing")
    build = json.loads(metadata.read_text(encoding="utf-8"))
    if build.get("artifact_sha256") != digest(library):
        raise FreezeViolation("candidate bytes differ from actual build receipt")
    sources = build.get("sources")
    required = {"analysis_unit.cpp", "unit_sources.cpp", "unit_investigation.cpp", "unit_comparison.cpp", "unit_population.cpp"}
    if not isinstance(sources, dict) or not required <= {Path(p).name for p in sources}:
        raise FreezeViolation("candidate does not bind complete production units")
    for name, expected in sources.items():
        path = Path(name).resolve()
        if (ROOT / "native").resolve() not in path.parents or not path.is_file() or digest(path) != expected:
            raise FreezeViolation("candidate source snapshot is stale: " + str(path))
    return {"path": str(library), "metadata_path": str(metadata.resolve()),
            "artifact_sha256": build["artifact_sha256"], "metadata_sha256": digest(metadata),
            "source_count": len(sources), "compiler": build.get("compiler")}


def native_trace(case, directory, candidate):
    if candidate is None:
        raise WaitingForDelivery("G01 candidate is not bound")
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    # Only use the installed, checked-in module defaults, never private user configuration.
    configuration = json.loads((HERE / "inputs/native-config.json").read_text(encoding="utf-8"))
    configuration["jank_detection"]["mode"] = "frame_duration"
    configuration["thresholds"]["frame_duration_ms"] = 20
    configuration["frame_platform"] = "aosp"
    for name in ("llm", "codrax", "trace_streamer", "trace_conversion", "io_conversion"):
        configuration[name] = {"enabled": False}
    source_path = directory / "independent.ftrace"
    source_path.write_bytes(relative_file(HERE, case["input"]["file"]).read_bytes())
    source = dict(source_id="g02-source-" + case["id"], path=str(source_path),
                  format="text_ftrace", sha256=digest(source_path), side="target", status="observed")
    identity = native_unit.implementation_identity()
    if identity["artifact_sha256"] != candidate["artifact_sha256"]:
        raise FreezeViolation("native binding loaded a different DLL")
    manifest = dict(run_id=case["id"], config=configuration, sources=[source], metrics=[], local_scopes=[])
    request = _request(manifest, case["id"], "g02-independent-fingerprint", identity)
    request["input_assets"] = [dict(source, cache_directory=str(directory / "facts"))]
    outcome = native_unit.execute(request)
    analysis = outcome["analysis"]
    result = {"status": analysis["status"], "finding_count": len(analysis.get("findings", [])),
              "native_artifact_sha256": identity["artifact_sha256"]}
    if case["expected"].get("states_ns") is not None:
        assert len(analysis["findings"]) == 1
        finding = analysis["findings"][0]
        for state, ns in case["expected"]["states_ns"].items():
            assert finding["states_ns"][state] == ns, (state, finding["states_ns"], ns)
        assert finding["result"]["primary_conclusion"] == finding["primary_conclusion"]
        assert finding["hypotheses"][0] == finding["primary_conclusion"]
        for forbidden in case["expected"].get("forbidden_primary", []):
            assert finding["primary_conclusion"]["mechanism"] != forbidden
    return result


def invoke_case(case, directory, candidate=None):
    if case["adapter"] == "pending_contract":
        raise WaitingForDelivery(" / ".join(case["wait_for"]))
    function = python_boundary if case["adapter"] == "python_boundary" else native_trace
    expected_error = case["expected"].get("raises")
    try:
        result = function(case, directory) if function is python_boundary else function(case, directory, candidate)
    except (FreezeViolation, WaitingForDelivery, AssertionError):
        raise
    except Exception as exc:
        if expected_error and (type(exc).__name__ == expected_error):
            return {"expected_exception": type(exc).__name__, "code": getattr(exc, "code", None)}
        raise
    if expected_error:
        raise AssertionError("product accepted input expected to raise " + expected_error)
    check_expected(result, case["expected"])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--native-library", type=Path)
    parser.add_argument("--build-receipt", type=Path)
    args = parser.parse_args(argv)
    output = args.output.resolve()
    if (ROOT / "outputs/sprint-20261018-a16-g02").resolve() not in output.parents:
        parser.error("output must be a fresh child of outputs/sprint-20261018-a16-g02")
    if output.exists():
        parser.error("immutable run output already exists; choose a new child, never overwrite")
    freeze = verify_freeze()
    suite = json.loads((HERE / "suite.json").read_text(encoding="utf-8"))
    check_suite(suite)
    output.mkdir(parents=True)
    started = time.perf_counter()
    candidate = None
    if args.native_library:
        candidate = verify_candidate(args.native_library, args.build_receipt)
        os.environ["PERFSAGE_NATIVE_LIBRARY"] = candidate["path"]
        os.environ.pop("PERFSAGE_DISABLE_NATIVE", None)
    else:
        # No product native call is attempted without a source-bound explicit candidate.
        os.environ["PERFSAGE_DISABLE_NATIVE"] = "1"
    before = {}
    for path in sorted((ROOT / "src/perfsage").rglob("*.py")):
        before[str(path.relative_to(ROOT)).replace("\\", "/")] = digest(path)
    receipts = []
    for case in suite["cases"]:
        row = {"id": case["id"], "track": case["track"], "adapter": case["adapter"],
               "input_and_expectation_frozen": True, "product_path": case["product_path"]}
        tick = time.perf_counter()
        directory = output / "work" / case["id"]
        directory.mkdir(parents=True)
        try:
            row["actual"] = invoke_case(case, directory, candidate)
            row["status"] = "passed"
        except WaitingForDelivery as exc:
            row.update(status="not_run", reason=str(exc))
        except Exception as exc:
            row.update(status="failed", exception=type(exc).__name__, reason=str(exc))
        row["seconds"] = time.perf_counter() - tick
        receipts.append(row)
    verify_freeze()
    changed = [name for name, old in before.items() if not (ROOT / name).is_file() or digest(ROOT / name) != old]
    for row in receipts:
        if changed and row["status"] == "passed":
            row.update(status="invalidated_source_changed", changed_sources=changed)
    counts = dict(Counter(row["status"] for row in receipts))
    receipt = dict(schema="g02-engineering-receipt/1", task="G02", freeze_sha256=digest(HERE / "freeze.json"),
                   suite_identity=freeze["suite_identity"], candidate=candidate, source_before=before,
                   changed_sources=changed, results=receipts, counts=counts,
                   seconds=time.perf_counter()-started,
                   correctness="partial_existing_boundaries_only" if not candidate else "per_case_results",
                   performance="not_measured", source_verification="not_a_source_research_review",
                   real_business_gain="not_evaluated", production_approval="not_requested",
                   native_called=bool(candidate and any(r["status"] == "passed" and r["adapter"] == "native_trace" for r in receipts)),
                   product_end_to_end="not_claimed", baseline_regenerated=False)
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({"task": "G02", "counts": counts, "native_called": receipt["native_called"],
                      "receipt": str(output / "receipt.json")}, ensure_ascii=False))
    return int(bool(counts.get("failed") or changed))


if __name__ == "__main__":
    raise SystemExit(main())
