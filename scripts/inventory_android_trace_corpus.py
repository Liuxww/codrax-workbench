"""Inventory downloaded trace archives without counting fixtures as real traces.

The script asks Perfetto Trace Processor for structural facts and emits a JSON
manifest.  Classification is deliberately conservative: fuzz inputs, synthetic
fixtures, non-Android traces, duplicate compressed copies, and traces without a
meaningful scheduler stream are not accepted as full Android captures.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
from pathlib import Path


QUERY = """
SELECT
  trace_start() AS start_ns,
  trace_dur() AS dur_ns,
  (SELECT count(*) FROM sched) AS sched_rows,
  (SELECT count(*) FROM thread) AS threads,
  (SELECT count(*) FROM process) AS processes,
  (SELECT count(*) FROM slice) AS slices,
  (SELECT count(*) FROM process WHERE lower(coalesce(name, '')) GLOB '*system_server*'
      OR lower(coalesce(name, '')) GLOB '*surfaceflinger*'
      OR lower(coalesce(name, '')) GLOB '*zygote*'
      OR lower(coalesce(name, '')) GLOB '*com.android*') AS android_processes,
  (SELECT count(*) FROM thread WHERE lower(coalesce(name, '')) GLOB '*renderthread*'
      OR lower(coalesce(name, '')) GLOB '*binder:*'
      OR lower(coalesce(name, '')) GLOB '*surfaceflinger*') AS android_threads;
""".strip()


EXCLUDED_NAME_PARTS = (
    "clusterfuzz",
    "synth_",
    "fuchsia",
    "trailing_empty",
    "unsorted_trace",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def query_trace(tool: Path, path: Path, timeout: int) -> tuple[dict[str, int], str]:
    proc = subprocess.run(
        [str(tool), "query", str(path), QUERY],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    output = "\n".join((proc.stdout, proc.stderr))
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    header_index = next(
        (index for index, line in enumerate(lines) if line.startswith('"start_ns","dur_ns"')),
        None,
    )
    if proc.returncode or header_index is None or header_index + 1 >= len(lines):
        return {}, output[-2000:]
    header = next(csv.reader([lines[header_index]]))
    values = next(csv.reader([lines[header_index + 1]]))
    try:
        return {key: int(value) for key, value in zip(header, values)}, ""
    except ValueError:
        return {}, output[-2000:]


def classify(path: Path, facts: dict[str, int], error: str) -> tuple[str, list[str]]:
    name = path.name.lower()
    reasons: list[str] = []
    if error:
        return "unsupported", ["trace_processor could not parse this file"]
    if name.endswith(".gz"):
        return "duplicate_or_compressed_copy", ["compressed copy is not counted independently"]
    if any(part in name for part in EXCLUDED_NAME_PARTS):
        return "synthetic_or_non_android", ["filename identifies a fuzz/synthetic/non-Android fixture"]
    duration_s = facts["dur_ns"] / 1_000_000_000
    if duration_s < 1.0:
        reasons.append("duration below 1 second")
    if facts["sched_rows"] < 1_000:
        reasons.append("fewer than 1,000 scheduler rows")
    android_signal = facts["android_processes"] + facts["android_threads"]
    source_is_aosp = "aosp-perf-traces" in path.as_posix().lower()
    if not source_is_aosp and android_signal == 0 and "android" not in name:
        reasons.append("no Android process/thread marker")
    if reasons:
        return "fixture_or_partial", reasons
    return "real_android_complete_candidate", [
        f"{duration_s:.2f}s duration",
        f"{facts['sched_rows']} scheduler rows",
        f"{android_signal} Android markers",
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--trace-processor", required=True, type=Path)
    parser.add_argument("--root", action="append", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--timeout", type=int, default=90)
    args = parser.parse_args()

    accepted_suffixes = {".pb", ".pftrace", ".html", ".systrace", ".json", ".fxt", ""}
    paths = sorted(
        path
        for root in args.root
        for path in root.rglob("*")
        if path.is_file()
        and (path.suffix.lower() in accepted_suffixes or path.name.lower().endswith(".pb.gz"))
        and path.name.lower() not in {"readme.md", "log.proto", "kallsyms.txt", "ninja_log"}
    )
    records = []
    for index, path in enumerate(paths, 1):
        print(f"[TRACE_INVENTORY] progress={index}/{len(paths)} file={path.name}", flush=True)
        try:
            facts, error = query_trace(args.trace_processor, path, args.timeout)
        except subprocess.TimeoutExpired:
            facts, error = {}, f"timed out after {args.timeout}s"
        status, reasons = classify(path, facts, error)
        records.append(
            {
                "path": str(path.resolve()),
                "size_bytes": path.stat().st_size,
                "sha256": sha256(path),
                "classification": status,
                "reasons": reasons,
                "facts": facts,
                "error": error,
            }
        )

    summary: dict[str, int] = {}
    for record in records:
        summary[record["classification"]] = summary.get(record["classification"], 0) + 1
    payload = {"summary": summary, "records": records}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[TRACE_INVENTORY] summary={json.dumps(summary, ensure_ascii=False)}")
    print(f"[TRACE_INVENTORY] manifest={args.output.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
