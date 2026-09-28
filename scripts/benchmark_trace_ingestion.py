"""Cold-process benchmark for PerfSage text Trace ingestion.

Each input is parsed in a fresh child process, so PerfSage session/index caches
cannot affect the result.  The operating-system page cache is deliberately not
claimed to be cold; clearing it is intrusive and requires elevated privileges.
"""
import argparse
import ctypes
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
RESULT_PREFIX = "PERFSAGE_TRACE_BENCH_RESULT="


def peak_rss_bytes():
    if os.name != "nt":
        try:
            import resource
            value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            return int(value * (1 if sys.platform == "darwin" else 1024))
        except (ImportError, OSError):
            return None

    class Counters(ctypes.Structure):
        _fields_ = [
            ("cb", ctypes.c_uint32), ("PageFaultCount", ctypes.c_uint32),
            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
            ("PrivateUsage", ctypes.c_size_t),
        ]

    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_uint32]
    psapi.GetProcessMemoryInfo.restype = ctypes.c_int
    process = kernel32.GetCurrentProcess()
    if not psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb):
        return None
    return int(counters.PeakWorkingSetSize)


def worker(path, backend, chunk_bytes, mode):
    if str(SRC) not in sys.path:
        sys.path.insert(0, str(SRC))
    if chunk_bytes:
        os.environ["PERFSAGE_TRACE_CHUNK_BYTES"] = str(chunk_bytes)
    logging.basicConfig(level=logging.ERROR)
    from perfsage.native_trace import TextTraceSession,build_compact_trace_index
    from perfsage.trace_pipeline_vnext import file_digest,snapshot,compact_snapshot,compact_discovery_snapshot

    path = Path(path).resolve()
    size = path.stat().st_size
    # The budget is a safety rail, not a selector.  Dense ftrace is commonly
    # 80-180 bytes/row; one event per 32 bytes leaves ample headroom without
    # silently admitting an unbounded malformed file.
    max_events = max(1_000_000, size // 32)
    started = perf_counter()
    limits = dict(max_bytes=max(size + 1, int(size * 1.01)), max_events=max_events,
                  lexer_backend=backend)
    if mode in ("compact","compact-snapshot","compact-discovery"):
        with tempfile.TemporaryDirectory(prefix="perfsage-compact-bench-") as directory:
            with build_compact_trace_index(path,Path(directory)/"trace.psidx") as index:
                metadata=index.metadata
                if mode in ("compact-snapshot","compact-discovery"):
                    raw=(compact_snapshot(index) if mode=="compact-snapshot"
                         else compact_discovery_snapshot(index))
                    event_count=raw["event_count"]
                    state_intervals=sum(len(rows) for rows in raw["states"].values())
                    function_spans=sum(len(rows) for rows in raw["functions"].values())
                    quality_issues=raw["quality_issue_count"]
                else:
                    event_count=metadata["parsed_events"]
                    state_intervals=metadata["states"]
                    function_spans=metadata["functions"]
                    quality_issues=metadata["quality_issues"]
                index_size=metadata["index_size"]
        open_markers=0;lexer="cpp_stream";scheduler="cpp_stream";marker="cpp_stream"
    elif mode == "snapshot":
        raw = snapshot(path, file_digest(path), limits)
        event_count = raw["event_count"]
        state_intervals = sum(len(rows) for rows in raw["states"].values())
        function_spans = sum(len(rows) for rows in raw["functions"].values())
        quality_issues = raw["quality_issue_count"]
        open_markers = raw.get("open_markers", 0)
        lexer = raw["extractor_backend"]
        scheduler = raw["scheduler_backend"]
        marker = raw["marker_backend"]
    else:
        session = TextTraceSession(path, **limits)
        event_count = session.event_count
        state_intervals = sum(len(index.rows) for index in session.states.values())
        function_spans = sum(len(rows) for rows in session.spans.values())
        quality_issues = session.quality_issue_count
        open_markers = getattr(session, "open_marker_count", 0)
        lexer = session.lexer_backend
        scheduler = session.scheduler_backend
        marker = session.marker_backend
    elapsed = perf_counter() - started
    result = {
        "path": str(path),
        "size_bytes": size,
        "size_mib": size / 1024.0 / 1024.0,
        "elapsed_seconds": elapsed,
        "throughput_mib_s": (size / 1024.0 / 1024.0) / max(elapsed, 1e-9),
        "peak_rss_bytes": peak_rss_bytes(),
        "mode": mode,
        "events": event_count,
        "state_intervals": state_intervals,
        "function_spans": function_spans,
        "quality_issues": quality_issues,
        "open_markers": open_markers,
        "lexer_backend": lexer,
        "scheduler_backend": scheduler,
        "marker_backend": marker,
        "index_size_bytes": index_size if mode in ("compact","compact-snapshot","compact-discovery") else None,
        "process_cache_state": "fresh_process",
        "os_page_cache_state": "uncontrolled",
    }
    print(RESULT_PREFIX + json.dumps(result, ensure_ascii=False))


def parse_result(output):
    for line in reversed(output.splitlines()):
        if line.startswith(RESULT_PREFIX):
            return json.loads(line[len(RESULT_PREFIX):])
    raise RuntimeError("benchmark worker produced no result\n" + output[-4000:])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="*", type=Path)
    parser.add_argument("--suite-dir", type=Path)
    parser.add_argument("--backend", choices=("auto", "cpp", "python"), default="cpp")
    parser.add_argument("--native-library", type=Path)
    parser.add_argument("--chunk-mib", type=float, default=4.0)
    parser.add_argument("--mode", choices=("session", "snapshot", "compact", "compact-snapshot", "compact-discovery"), default="snapshot",
                        help="snapshot measures the complete first-stage representation used by vNext")
    parser.add_argument("--timeout-seconds", type=float, default=900.0)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        if len(args.inputs) != 1:
            parser.error("worker requires exactly one input")
        worker(args.inputs[0], args.backend, int(args.chunk_mib * 1024 * 1024), args.mode)
        return

    inputs = list(args.inputs)
    if args.suite_dir:
        inputs.extend(sorted(args.suite_dir.glob("trace_*mib.ftrace"), key=lambda p: p.stat().st_size))
    unique = []
    seen = set()
    for path in inputs:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    if not unique:
        parser.error("provide inputs or --suite-dir")
    if args.chunk_mib < 1 or args.chunk_mib > 128:
        parser.error("--chunk-mib must be between 1 and 128")

    env = os.environ.copy()
    env["PYTHONPATH"] = str(SRC) + os.pathsep + env.get("PYTHONPATH", "")
    if args.native_library:
        library = str(args.native_library.resolve())
        env["PERFSAGE_NATIVE_LIBRARY"] = library
        env["PERFSAGE_INTERVAL_LIBRARY"] = library
    results = []
    for path in unique:
        command = [sys.executable, str(Path(__file__).resolve()), str(path), "--worker",
                   "--backend", args.backend, "--chunk-mib", str(args.chunk_mib), "--mode", args.mode]
        completed = subprocess.run(command, env=env, capture_output=True, text=True,
                                   timeout=args.timeout_seconds)
        if completed.returncode:
            results.append({"path": str(path), "status": "failed", "returncode": completed.returncode,
                            "stderr_tail": completed.stderr[-4000:], "stdout_tail": completed.stdout[-4000:]})
            continue
        result = parse_result(completed.stdout)
        result["status"] = "passed"
        results.append(result)
        print("%7.2f MiB  %7.2f s  %6.2f MiB/s  peak=%s MiB" % (
            result["size_mib"], result["elapsed_seconds"], result["throughput_mib_s"],
            ("?" if result["peak_rss_bytes"] is None else "%.1f" % (result["peak_rss_bytes"] / 1024 / 1024))))

    passed = [row for row in results if row.get("status") == "passed"]
    payload = {
        "schema": "perfsage-trace-ingestion-benchmark/1",
        "backend": args.backend,
        "mode": args.mode,
        "chunk_mib": args.chunk_mib,
        "cache_contract": "fresh process; operating-system page cache uncontrolled",
        "results": results,
        "summary": {
            "passed": len(passed),
            "failed": len(results) - len(passed),
            "minimum_throughput_mib_s": min((row["throughput_mib_s"] for row in passed), default=None),
            "maximum_peak_rss_bytes": max((row["peak_rss_bytes"] or 0 for row in passed), default=None),
        },
    }
    if len(passed) >= 2:
        first, last = passed[0], passed[-1]
        size_ratio = last["size_bytes"] / first["size_bytes"]
        time_ratio = last["elapsed_seconds"] / max(first["elapsed_seconds"], 1e-9)
        payload["summary"]["size_ratio"] = size_ratio
        payload["summary"]["time_ratio"] = time_ratio
        payload["summary"]["linear_scaling_ratio"] = time_ratio / size_ratio
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text)
    if len(passed) != len(results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
