"""Build monotonic text-ftrace fixtures for repeatable performance tests.

The generated files are throughput fixtures, not semantic ground truth.  Each
copy receives a timestamp offset, but causal state is not allowed to flow
across copy boundaries.  The emitted manifest makes that limitation explicit
and records marker imbalance in the source so performance results cannot be
mistaken for correctness validation.
"""
import argparse
import json
import math
import re
from pathlib import Path


EVENT_TIME = re.compile(r"(?P<prefix>\s)(?P<time>\d+\.\d+)(?P<suffix>:\s)")


MARKER = re.compile(r":\s+(?:print|tracing_mark_write|trace_marker):\s*([BESF])(?:\||$)")


def source_inventory(lines):
    counts = {key: 0 for key in "BESF"}
    timestamped = 0
    first = None
    last = None
    for line in lines:
        event = EVENT_TIME.search(line)
        if event:
            timestamped += 1
            stamp = float(event.group("time"))
            first = stamp if first is None else min(first, stamp)
            last = stamp if last is None else max(last, stamp)
        marker = MARKER.search(line)
        if marker:
            counts[marker.group(1)] += 1
    return {
        "timestamped_lines": timestamped,
        "first_timestamp": first,
        "last_timestamp": last,
        "duration_seconds": (last - first) if first is not None else 0,
        "marker_actions": counts,
        "sync_marker_balance": counts["B"] - counts["E"],
        "async_marker_balance": counts["S"] - counts["F"],
    }


def write_fixture(source, output, size_mb, stride_gap_seconds=1.0):
    lines = source.read_text(encoding="utf-8", errors="replace").splitlines(True)
    inventory = source_inventory(lines)
    header = []
    events = []
    event_times = []
    for line in lines:
        match = EVENT_TIME.search(line)
        if match:
            events.append((line, match, float(match.group("time"))))
            event_times.append(float(match.group("time")))
        else:
            header.append(line)
    if not events:
        raise SystemExit("source contains no ftrace event timestamps")

    target_bytes = int(size_mb * 1024 * 1024)
    span = max(event_times) - min(event_times)
    stride = max(span + stride_gap_seconds, stride_gap_seconds)
    estimated_body = sum(len(line.encode("utf-8")) for line, _, _ in events)
    repeats = max(1, int(math.ceil((target_bytes - sum(len(x.encode("utf-8")) for x in header)) /
                                   float(max(1, estimated_body)))))
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8", newline="") as stream:
        stream.writelines(header)
        for repeat in range(repeats):
            offset = repeat * stride
            for line, match, timestamp in events:
                shifted = "%.6f" % (timestamp + offset)
                stream.write(line[:match.start("time")] + shifted + line[match.end("time"):])

    size = output.stat().st_size
    result = {
        "path": str(output.resolve()),
        "requested_mib": size_mb,
        "size_bytes": size,
        "size_mib": size / 1024.0 / 1024.0,
        "events_per_copy": len(events),
        "repeats": repeats,
        "stride_seconds": stride,
        "source_inventory": inventory,
        "expected_timestamp_regressions": 0,
        "semantic_ground_truth": False,
        "purpose": "parser_throughput_and_memory_pressure_only",
    }
    print("source=%s" % source.resolve())
    print("output=%s" % output.resolve())
    print("events_per_copy=%d repeats=%d span_seconds=%.6f" % (len(events), repeats, span))
    print("size_bytes=%d size_mib=%.2f" % (size, size / 1024.0 / 1024.0))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path, nargs="?",
                        help="output file for --size-mb, or output directory for --sizes-mb")
    parser.add_argument("--size-mb", type=float, default=None)
    parser.add_argument("--sizes-mb", default=None,
                        help="comma-separated benchmark suite, for example 50,200,400")
    parser.add_argument("--stride-gap-seconds", type=float, default=1.0)
    args = parser.parse_args()
    if args.output is None:
        parser.error("output is required")
    if args.stride_gap_seconds <= 0:
        parser.error("--stride-gap-seconds must be positive")
    if args.sizes_mb:
        try:
            sizes = [float(value.strip()) for value in args.sizes_mb.split(",") if value.strip()]
        except ValueError:
            parser.error("--sizes-mb must contain numbers")
        if not sizes or any(value <= 0 for value in sizes):
            parser.error("--sizes-mb values must be positive")
        args.output.mkdir(parents=True, exist_ok=True)
        fixtures = []
        for size in sizes:
            label = ("%g" % size).replace(".", "p")
            fixtures.append(write_fixture(args.source, args.output / ("trace_%smib.ftrace" % label),
                                           size, args.stride_gap_seconds))
        manifest = {
            "schema": "perfsage-trace-throughput-suite/1",
            "source": str(args.source.resolve()),
            "fixtures": fixtures,
            "warning": "timestamp-shifted repetition is not causal or root-cause ground truth",
        }
        manifest_path = args.output / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        print("manifest=%s" % manifest_path.resolve())
        return
    size = 400.0 if args.size_mb is None else args.size_mb
    if size <= 0:
        parser.error("--size-mb must be positive")
    write_fixture(args.source, args.output, size, args.stride_gap_seconds)


if __name__ == "__main__":
    main()
