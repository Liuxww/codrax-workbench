"""RS2-4 actual native cold parse and independent-process fact recovery.

Only synthetic external file identities are used. No final analysis is supplied
by this test, and recovery runs with raw source absent and no checkpoint/session.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from time import perf_counter

import pytest

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "outputs/sprint-20261018-rs2-4/recovery-identity"
BOUNDARIES = [0, (1 << 63) - 1, (1 << 63) + 17, (1 << 64) - 1]


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def candidate():
    selected = os.environ.get("PERFSAGE_NATIVE_LIBRARY")
    if not selected:
        pytest.skip("Explicit freshly built recovery-fix candidate required")
    library = Path(selected).resolve()
    metadata = json.loads(library.with_suffix(library.suffix + ".build.json").read_text(encoding="utf-8"))
    assert digest(library) == metadata["artifact_sha256"]
    assert library != (ROOT / "build/perfsage_vnext.dll").resolve()
    assert all(digest(path) == sha for path, sha in metadata["sources"].items())
    expected = json.loads((OUTPUT / "design-receipt.json").read_text())
    assert digest(ROOT / "native/unit_sources.cpp") == expected["applied_source_sha256"]
    yield library
    assert digest(library) == metadata["artifact_sha256"]
    assert all(digest(path) == sha for path, sha in metadata["sources"].items())


def raw_trace(unknown=False):
    rows = [
        "com.synthetic.app-100 (100) [000] .... 1.000000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.synthetic.app next_pid=100 next_prio=120",
        "com.synthetic.app-100 (100) [000] .... 1.001000000: print: B|100|Choreographer#doFrame 42",
        "com.synthetic.app-100 (100) [000] .... 1.002000000: print: B|100|ShaderCompile",
        "com.synthetic.app-100 (100) [000] .... 1.101000000: print: E",
        "com.synthetic.app-100 (100) [000] .... 1.121000000: print: E",
        "com.synthetic.app-100 (100) [000] .... 1.122000000: sched_switch: prev_comm=com.synthetic.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120",
        "idle-0 (0) [000] .... 1.200000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=idle next_pid=0 next_prio=120",
    ]
    text = "\n".join(rows) + "\n"
    return text.replace("sched_switch:", "unrecognized_event:") if unknown else text


def request(directory, key, number, unknown=False):
    from perfsage import native_unit
    from perfsage.vnext.configuration import load_configuration
    from perfsage.vnext.native_execution import _request
    path = directory / "synthetic.ftrace"
    path.write_text(raw_trace(unknown), encoding="utf-8")
    config = load_configuration()
    config["jank_detection"]["mode"] = "frame_duration"
    config["frame_platform"] = "aosp"
    for name in ("llm", "codrax", "trace_streamer", "trace_conversion", "io_conversion"):
        config[name] = {"enabled": False}
    identity = {"schema": "synthetic-external-file-identity/1", "fingerprint": [number, 7, 800, 1000]}
    source = dict(source_id="recovery-source", path=str(path), sha256=digest(path),
                  format="text_ftrace", side="target", status="observed", platform="aosp")
    # Source and prepared-input identities are separately tested. The entire
    # opaque value remains unchanged across cold execution and recovery.
    source[key] = copy.deepcopy(identity)
    manifest = dict(run_id="rs2-recovery", config=config, sources=[source], metrics=[], local_scopes=[])
    value = _request(manifest, "rs2-recovery-unit", "rs2-recovery-fingerprint", native_unit.implementation_identity())
    value["input_assets"] = [dict(source, cache_directory=str(directory / "facts"))]
    return value


def run_worker(directory, value, *, cancel=False, native_cancel=False, old_reader=None):
    name = "call-" + str(len(list(directory.glob("call-*.request.json"))))
    input_path = directory / (name + ".request.json")
    output_path = directory / (name + ".result.json")
    write_json(input_path, value)
    environment = dict(os.environ)
    environment["PYTHONPATH"] = str(ROOT / "src")
    if old_reader is not None:
        environment["PERFSAGE_NATIVE_LIBRARY"] = str(old_reader)
    completed = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--native-worker",
                               str(input_path), str(output_path), "native-cancel" if native_cancel else "cancel" if cancel else "execute"],
                              cwd=ROOT, env=environment, capture_output=True, text=True, timeout=180)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return json.loads(output_path.read_text(encoding="utf-8"))


def recovery_diagnostics(result):
    return result["outcome"]["diagnostics"]["source_diagnostics"][0]["diagnostics"]


def comparable_analysis(value):
    """Normalize only the separately asserted saved/reused operational state."""
    result = copy.deepcopy(value)
    targets = []
    for row in result.get("fragment_inventory", {}).get("sources", []):
        targets.append(row.get("source_diagnostics", {}))
    for row in result.get("frame_inventory", {}).get("source_fact_inventory", []):
        targets.append(row.get("source_diagnostics", {}))
    for row in result.get("findings", []):
        targets.append(row.get("source_status", {}).get("diagnostics", {}))
        targets.append(row.get("result", {}).get("source_status", {}).get("diagnostics", {}))
    for target in targets:
        if "recovery_status" in target:
            assert target["recovery_status"] in ("saved", "reused")
            del target["recovery_status"]
    return result


@pytest.mark.parametrize("key", ["file_identity", "local_copy_identity"])
@pytest.mark.parametrize("number", BOUNDARIES)
def test_lossless_identity_recovers_from_disk_in_new_process(candidate, tmp_path, key, number):
    value = request(tmp_path, key, number)
    cold = run_worker(tmp_path, value)
    assert cold["library_sha256"] == digest(candidate)
    assert recovery_diagnostics(cold)["recovery_status"] == "saved"
    asset = cold["outcome"]["continuation"]["assets"][0]
    assert asset["identity"]["input"][key]["fingerprint"][0] == number
    assert asset["identity"]["source"][key]["fingerprint"][0] == number
    assert Path(asset["path"]).is_file()
    metadata = cold["facts"]["native_recovery_identity"]
    assert set(metadata) == {"schema", "canonical_json"}
    assert metadata["schema"] == "native-recovery-identity-envelope/1"
    assert json.loads(metadata["canonical_json"]) == asset["identity"]
    # Remove raw input before creating a different OS process. No continuation
    # checkpoint, in-process source/session or original Trace can satisfy this.
    Path(value["manifest"]["sources"][0]["path"]).unlink()
    resumed_request = copy.deepcopy(value)
    resumed_request["input_assets"] = [asset]
    restored = run_worker(tmp_path, resumed_request)
    assert restored["pid"] != cold["pid"]
    assert restored["library_sha256"] == cold["library_sha256"]
    assert recovery_diagnostics(restored)["recovery_status"] == "reused"
    assert restored["facts"] == cold["facts"]
    a, b = [comparable_analysis(row["outcome"]["analysis"]) for row in (cold, restored)]
    assert a == b, "Only saved/reused diagnostics may differ; all business output remains exact"
    assert a["findings"] and a["findings"] == b["findings"]
    for field in ("metrics", "groups", "coverage", "operation_frame_observations", "operation_frame_inventory"):
        assert a.get(field) == b.get(field), field
    assert a["status"] == b["status"] == "succeeded"
    assert a["findings"][0]["primary_conclusion"] == a["findings"][0]["hypotheses"][0]
    write_json(OUTPUT / "cases" / (key + "-" + str(number) + ".json"),
               dict(cold_pid=cold["pid"], restored_pid=restored["pid"], identity=number,
                    cold_seconds=cold["native_seconds"], restore_seconds=restored["native_seconds"],
                    fact_bytes=Path(asset["path"]).stat().st_size,
                    identity_bytes=len(metadata["canonical_json"].encode()),
                    library_sha256=cold["library_sha256"], raw_absent=True))


def test_unknown_and_precancel_do_not_become_success(candidate, tmp_path):
    value = request(tmp_path, "local_copy_identity", (1 << 63) + 17, unknown=True)
    cancelled = run_worker(tmp_path, value, cancel=True)
    assert cancelled["exception"] == "NativeUnitCancelled"
    assert not (tmp_path / "facts/facts.psfacts").exists()
    native_cancelled = run_worker(tmp_path, value, native_cancel=True)
    assert native_cancelled["native_code"] == 5
    assert not (tmp_path / "facts/facts.psfacts").exists()
    cold = run_worker(tmp_path, value)
    assert recovery_diagnostics(cold)["recovery_status"] == "saved"
    asset = cold["outcome"]["continuation"]["assets"][0]
    Path(value["manifest"]["sources"][0]["path"]).unlink()
    value["input_assets"] = [asset]
    restored = run_worker(tmp_path, value)
    for result in (cold, restored):
        analysis = result["outcome"]["analysis"]
        assert analysis["findings"][0]["primary_conclusion"]["status"] in ("unknown", "insufficient")
        assert analysis["coverage"]["unexplained_target_frames"] >= 1
    assert comparable_analysis(cold["outcome"]["analysis"]) == comparable_analysis(restored["outcome"]["analysis"])


def test_changed_identity_is_rejected_without_reparse(candidate, tmp_path):
    value = request(tmp_path, "local_copy_identity", (1 << 63) + 17)
    cold = run_worker(tmp_path, value)
    asset = cold["outcome"]["continuation"]["assets"][0]
    Path(value["manifest"]["sources"][0]["path"]).unlink()
    value["input_assets"] = [asset]
    changed = copy.deepcopy(value)
    changed["input_assets"][0]["identity"]["input"]["local_copy_identity"]["fingerprint"][0] += 1
    rejected = run_worker(tmp_path, changed)["outcome"]["analysis"]
    assert rejected["status"] == "failed"
    assert rejected["sources"][0]["status"] == "failed"
    assert "identity does not match" in rejected["sources"][0]["error"]
    assert not rejected["findings"]


@pytest.fixture(scope="module")
def fact_editor(candidate):
    """Test-only Store API editor linked to verified current production objects."""
    from perfsage.vnext.build_native import _windows_build_environment
    build = json.loads(candidate.with_suffix(candidate.suffix + ".build.json").read_text())
    cache = Path(os.environ.get("RS2_RECOVERY_OBJECT_CACHE", str(ROOT / "outputs/sprint-20261018-a01/g01/native-cache")))
    sources = {name: sha for name, sha in build["sources"].items() if name.endswith(".cpp")}
    flags = [part for part in build["flags"] if part != "-shared"]
    compiler = build["compiler"]
    compiler_sha = digest(compiler)
    assert "clang" in Path(compiler).name.lower(), "Test helper currently validated for clang production candidate"
    matched, checked = {}, {}
    def verified_digest(name):
        if name not in checked:
            checked[name] = digest(name)
        return checked[name]
    for manifest in cache.glob("*.json"):
        meta = json.loads(manifest.read_text())
        signature = meta.get("signature", {})
        if signature.get("flags") != flags or signature.get("tool", {}).get("sha256") != compiler_sha:
            continue
        deps = signature.get("dependencies", {})
        target = next((name for name in sources if name in deps), None)
        if target is None or deps[target] != sources[target]:
            continue
        if any(verified_digest(name) != sha for name, sha in deps.items()):
            continue
        obj = manifest.with_suffix(".obj" if os.name == "nt" else ".o")
        if not obj.is_file() or digest(obj) != meta["object_sha256"]:
            continue
        matched[target] = obj
    assert set(matched) == set(sources), "Missing current verified production objects"
    directory = OUTPUT / "fact-editor"
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / "fact_editor.cpp"
    code = r'''#include "FACT_STORE_HEADER"
#include "UNIT_JSON_HEADER"
#include <iostream>
#include <stdexcept>
#include <string>
using namespace perfsage::facts;
int main(int argc,char** argv) {
    if(argc!=4)return 2;
    const std::string mode=argv[1];
    try {
        if(mode=="generic") {
            Store empty;empty.metadata["illegal"]=IdentityInteger{"9223372036854775825"};
            empty.save(argv[3]);return 3;
        }
        auto store=Store::load(argv[2]);
        auto& identity=store.metadata["native_recovery_identity"];
        if(mode=="legacy")identity=perfsage::unit::parse_json(identity.at("canonical_json").text());
        else if(mode=="schema")identity["schema"]="native-recovery-identity-envelope/99";
        else if(mode=="type")identity["canonical_json"]=17;
        else if(mode=="missing")std::get<Object>(identity.data).erase("canonical_json");
        else if(mode=="extra")identity["extra"]=true;
        else if(mode=="payload")identity["canonical_json"]="{}";
        else return 4;
        store.save(argv[3]);std::cout<<"saved";return 0;
    } catch(const std::exception& error) {
        if(mode=="generic"&&std::string(error.what())=="boundary identity integer is not a durable fact scalar") {
            std::cout<<error.what();return 0;
        }
        std::cerr<<error.what();return 5;
    }
}
'''
    code = code.replace("FACT_STORE_HEADER", (ROOT / "native/fact_store.h").as_posix())
    code = code.replace("UNIT_JSON_HEADER", (ROOT / "native/unit_json.h").as_posix())
    source.write_text(code, encoding="utf-8")
    exe = directory / ("fact_editor.exe" if os.name == "nt" else "fact_editor")
    env = _windows_build_environment(dict(os.environ))
    command = flags + [str(source)] + [str(matched[name]) for name in sorted(matched)] + ["-o", str(exe)]
    result = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, timeout=300)
    write_json(directory / "build.json", dict(command=command, returncode=result.returncode,
               stdout=result.stdout, stderr=result.stderr, source_sha256=digest(source),
               production_sources=sources, production_objects={str(obj):digest(obj) for obj in matched.values()}))
    assert result.returncode == 0, result.stdout + result.stderr
    return exe


@pytest.mark.parametrize("mode", ["legacy", "schema", "type", "missing", "extra", "payload"])
def test_legacy_or_invalid_metadata_envelope(candidate, fact_editor, tmp_path, mode):
    value = request(tmp_path, "local_copy_identity", 7)
    cold = run_worker(tmp_path, value)
    asset = cold["outcome"]["continuation"]["assets"][0]
    altered = tmp_path / (mode + ".psfacts")
    edited = subprocess.run([str(fact_editor), mode, asset["path"], str(altered)],
                            text=True, capture_output=True, timeout=30)
    assert edited.returncode == 0, edited.stdout + edited.stderr
    asset["path"] = str(altered)
    value["input_assets"] = [asset]
    Path(value["manifest"]["sources"][0]["path"]).unlink()
    recovered = run_worker(tmp_path, value)
    if mode == "legacy":
        assert recovery_diagnostics(recovered)["recovery_status"] == "reused"
        assert comparable_analysis(cold["outcome"]["analysis"]) == comparable_analysis(recovered["outcome"]["analysis"])
        original_path = tmp_path / "facts/facts.psfacts"
        write_json(OUTPUT / "metadata-cost.json", dict(schema="rs2-recovery-metadata-cost/1",
                   fixture="synthetic_small_identity", envelope_store_bytes=original_path.stat().st_size,
                   legacy_store_bytes=altered.stat().st_size,
                   delta_bytes=original_path.stat().st_size-altered.stat().st_size,
                   note="Same native facts, only runtime identity metadata differs"))
    else:
        analysis = recovered["outcome"]["analysis"]
        assert analysis["status"] == "failed"
        assert analysis["sources"][0]["status"] == "failed"
        assert "identity does not match" in analysis["sources"][0]["error"]
        assert not analysis["findings"]


def test_generic_fact_scalar_keeps_rejecting_external_integer(candidate, fact_editor, tmp_path):
    destination = tmp_path / "invalid.psfacts"
    result = subprocess.run([str(fact_editor), "generic", "unused", str(destination)],
                            text=True, capture_output=True, timeout=30)
    assert result.returncode == 0
    assert result.stdout == "boundary identity integer is not a durable fact scalar"
    assert not destination.exists()


def test_old_reader_safely_rejects_new_runtime_metadata(candidate, tmp_path):
    selected = os.environ.get("RS2_RECOVERY_OLD_LIBRARY")
    if not selected:
        pytest.skip("Optional explicitly bound pre-fix reader compatibility check")
    old = Path(selected).resolve()
    expected = "f05c4a629b8904e7f38f73cc09bf19d5e3d436a52111da0953d598404ad83f22"
    sidecar = json.loads(old.with_suffix(old.suffix + ".build.json").read_text())
    assert digest(old) == sidecar["artifact_sha256"] == expected
    assert sidecar["sources"][str(ROOT / "native/unit_sources.cpp")] == "9e10a50942ddd289eb11b84932dcf7a64f18c7579c072a0ff286a165f7cd3a26"
    assert old != candidate
    value = request(tmp_path, "local_copy_identity", 7)
    cold = run_worker(tmp_path, value)
    assert cold["library_sha256"] == digest(candidate)
    asset = cold["outcome"]["continuation"]["assets"][0]
    Path(value["manifest"]["sources"][0]["path"]).unlink()
    value["input_assets"] = [asset]
    rejected = run_worker(tmp_path, value, old_reader=old)
    assert rejected["library_sha256"] == expected
    assert rejected["outcome"]["analysis"]["status"] == "failed"
    assert "identity does not match" in rejected["outcome"]["analysis"]["sources"][0]["error"]
    write_json(OUTPUT / "old-reader-negative.json", dict(old_sha256=expected,
               candidate_sha256=digest(candidate), purpose="old_reader_safety_only",
               result="identity_mismatch_rejected", native_seconds=rejected["native_seconds"]))


def _worker(input_path, output_path, operation):
    from perfsage import native_unit
    from perfsage.interval_ops import native_library
    import ctypes
    value = json.loads(Path(input_path).read_text(encoding="utf-8"))
    before = perf_counter()
    if operation == "native-cancel":
        library = native_unit.available_library()
        call = library.perfsage_execute_analysis_unit
        call.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(native_unit._Result)]
        call.restype = ctypes.c_int
        release = library.perfsage_analysis_unit_result_free
        release.argtypes = [ctypes.c_void_p]
        raw = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
        flag, result = ctypes.c_uint32(1), native_unit._Result()
        try:
            code = call(raw, len(raw), ctypes.byref(flag), ctypes.byref(result))
            write_json(Path(output_path), dict(pid=os.getpid(), native_code=code))
        finally:
            if result.owner:
                release(result.owner)
        return
    try:
        outcome = native_unit.execute(value, cancelled=lambda: operation == "cancel")
    except native_unit.NativeUnitCancelled as error:
        write_json(Path(output_path), dict(pid=os.getpid(), exception=type(error).__name__))
        return
    elapsed = perf_counter() - before
    facts = None
    assets = outcome.get("continuation", {}).get("assets", [])
    if assets:
        library = native_library()
        open_facts = library.perfsage_facts_open
        open_facts.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
        open_facts.restype = ctypes.c_int
        project = library.perfsage_facts_project
        project.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                            ctypes.POINTER(ctypes.c_char_p), ctypes.POINTER(ctypes.c_size_t)]
        project.restype = ctypes.c_int
        free = library.perfsage_facts_free
        free.argtypes = [ctypes.c_void_p]
        handle = ctypes.c_void_p()
        assert open_facts(assets[0]["path"].encode(), ctypes.byref(handle)) == 0
        try:
            data, size = ctypes.c_char_p(), ctypes.c_size_t()
            assert project(handle, None, 0, ctypes.byref(data), ctypes.byref(size)) == 0
            facts = json.loads(ctypes.string_at(data, size.value).decode())
        finally:
            free(handle)
    write_json(Path(output_path), dict(pid=os.getpid(), native_seconds=elapsed, outcome=outcome, facts=facts,
               library_sha256=native_unit.implementation_identity()["artifact_sha256"]))


if __name__ == "__main__" and len(sys.argv) == 5 and sys.argv[1] == "--native-worker":
    _worker(*sys.argv[2:])
