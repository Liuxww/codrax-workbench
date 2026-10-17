"""Replay saved bounded frame facts through production C++ (never parse Trace).

Links the smoke driver with the exact verified production object generation.
The saved analysis is read only; this tool does not publish or override causes.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess

from perfsage.vnext.build_native import _windows_build_environment
from perfsage.vnext.native_build_cache import NativeBuild, digest
from perfsage.vnext.result_store import ResultReader


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--analysis", type=Path, required=True)
    args = parser.parse_args()
    manifest = json.loads(args.library.with_suffix(args.library.suffix + ".build.json").read_text(encoding="utf-8"))
    assert digest(args.library) == manifest["artifact_sha256"]
    for path, expected in manifest["sources"].items():
        assert digest(path) == expected, "production source generation changed: " + path
    compiler = Path(manifest["compiler"]).resolve()
    env = _windows_build_environment(dict(os.environ))
    env["PATH"] = str(compiler.parent) + os.pathsep + env.get("PATH", "")
    builder = NativeBuild(args.cache_dir, compiler, env, jobs=4, reuse=True, is_msvc=False)
    try:
        sources = [Path(path) for path in manifest["sources"] if path.endswith(".cpp")]
        flags = [part for part in manifest["flags"] if part != "-shared"]
        objects = builder.objects(sources, flags)
        root = Path(__file__).resolve().parents[1]
        test_flags = [str(compiler), "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror", "-UNDEBUG", "-I" + str(root / "native")]
        objects += builder.objects([root / "tests/native_dirty_layout_running.cpp"], test_flags)
        executable = builder.work / "dirty-layout-replay.exe"
        builder.run([str(compiler)] + list(map(str, objects)) + ["-o", str(executable)])
        builder.run([str(executable)])
        reader = ResultReader(args.analysis)
        all_findings = list(reader.iter_findings())
        findings = [row for row in all_findings
                    if row.get("metric_kind") == "jank" and row.get("side") == "target"]
        request = json.dumps(dict(findings=findings, policy={}), ensure_ascii=False)
        result = subprocess.run([str(executable), "--stdin"], input=request,
                                text=True, encoding="utf-8", capture_output=True, check=True, env=env)
        causes = json.loads(result.stdout)
        for row in findings:
            dirty = [cause for cause in causes[row["observation_id"]]
                     if cause.get("root_cause_id") == "harmony_dirty_layout"]
            print(json.dumps(dict(observation_id=row["observation_id"], scope=row.get("scope"),
                                  dirty_layout=bool(dirty), impacts_ms=[c["impact_duration_ms"] for c in dirty]),
                             ensure_ascii=False))
        print(result.stderr.strip())
        # Diagnostic projection only: new native rows, unchanged first causes.
        from perfsage.vnext.legacy_report_adapter import adapt
        document = reader.read_metadata()
        document["findings"] = [dict(row, native_frame_explanations=causes[row["observation_id"]])
                                if row["observation_id"] in causes else row
                                for row in all_findings]
        report = adapt(document)
        print(json.dumps(dict(core_issues=report.get("overview", {}).get("core_issues")), ensure_ascii=False))
        builder.validate()
    finally:
        builder.close()


if __name__ == "__main__":
    main()
