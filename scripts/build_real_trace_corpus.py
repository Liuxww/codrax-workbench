"""Build a local, provenance-pinned corpus from verified real text traces.

This script never invents trace rows.  It partitions each source capture into
contiguous, non-overlapping byte ranges and records the source hash and exact
line/time range for every output.  The default output lives under ``tmp`` and
is intentionally ignored by git because the currently available captures are
customer-derived evaluation material and must not be redistributed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


TIMESTAMP_RE = re.compile(rb"\s(\d+\.\d+):\s")


@dataclass(frozen=True)
class Source:
    filename: str
    label: str
    capture_description: str
    segments: int


SOURCES = (
    Source(
        filename="donghu.ftrace",
        label="donghu-aweme-real-capture",
        capture_description=(
            "Real device capture around an Android application main-thread "
            "stretch (.ugc.aweme.lite)."
        ),
        segments=25,
    ),
    Source(
        filename="donghu_tieba_frame.systrace",
        label="donghu-tieba-real-capture",
        capture_description=(
            "Real device capture around an Android application main-thread "
            "frame stall (com.baidu.tieba)."
        ),
        segments=25,
    ),
)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def timestamp_us(line: bytes) -> int | None:
    match = TIMESTAMP_RE.search(line)
    if not match:
        return None
    return round(float(match.group(1)) * 1_000_000)


def event_line_indexes(lines: list[bytes]) -> list[int]:
    return [index for index, line in enumerate(lines) if timestamp_us(line) is not None]


def partition_event_indexes(indexes: list[int], count: int) -> list[tuple[int, int]]:
    if len(indexes) < count:
        raise ValueError(f"source has only {len(indexes)} events; cannot create {count} segments")
    boundaries = [round(i * len(indexes) / count) for i in range(count + 1)]
    result: list[tuple[int, int]] = []
    for number in range(count):
        first_event = boundaries[number]
        after_last_event = boundaries[number + 1]
        if after_last_event <= first_event:
            raise ValueError("empty segment produced")
        first_line = indexes[first_event]
        last_line = indexes[after_last_event - 1]
        result.append((first_line, last_line))
    return result


def build(source_root: Path, output: Path) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    existing = [path for path in output.iterdir() if path.is_file()]
    if existing:
        raise FileExistsError(
            f"output directory is not empty: {output}; choose a new directory to preserve provenance"
        )

    records: list[dict] = []
    source_records: list[dict] = []
    for source in SOURCES:
        source_path = source_root / source.filename
        raw = source_path.read_bytes()
        lines = raw.splitlines(keepends=True)
        indexes = event_line_indexes(lines)
        source_hash = sha256(raw)
        ranges = partition_event_indexes(indexes, source.segments)
        source_records.append(
            {
                "label": source.label,
                "filename": source.filename,
                "sha256": source_hash,
                "bytes": len(raw),
                "line_count": len(lines),
                "parsed_event_line_count": len(indexes),
                "description": source.capture_description,
                "segment_count": source.segments,
            }
        )
        suffix = source_path.suffix
        for ordinal, (first_line, last_line) in enumerate(ranges, start=1):
            segment = b"".join(lines[first_line : last_line + 1])
            filename = f"{source.label}-{ordinal:02d}{suffix}"
            segment_path = output / filename
            segment_path.write_bytes(segment)
            timestamps = [
                value
                for value in (timestamp_us(line) for line in lines[first_line : last_line + 1])
                if value is not None
            ]
            records.append(
                {
                    "filename": filename,
                    "sha256": sha256(segment),
                    "bytes": len(segment),
                    "source_label": source.label,
                    "source_filename": source.filename,
                    "source_sha256": source_hash,
                    "source_line_start_1_based": first_line + 1,
                    "source_line_end_1_based": last_line + 1,
                    "event_line_count": len(timestamps),
                    "start_timestamp_us": min(timestamps),
                    "end_timestamp_us": max(timestamps),
                    "duration_us": max(timestamps) - min(timestamps),
                }
            )

    hashes = {record["sha256"] for record in records}
    if len(records) != 50 or len(hashes) != len(records):
        raise RuntimeError(
            f"expected 50 unique segments, got records={len(records)} unique_hashes={len(hashes)}"
        )
    manifest = {
        "schema_version": 1,
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "corpus_kind": "real_capture_non_overlapping_segments",
        "independent_capture_count": len(SOURCES),
        "trace_segment_count": len(records),
        "synthetic_rows_added": 0,
        "claim": (
            "50 unique, contiguous and non-overlapping text-trace segments derived from "
            "2 independent real device captures; not 50 independent recordings."
        ),
        "redistribution": "local validation only; do not commit or redistribute source-derived segments",
        "sources": source_records,
        "segments": records,
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "README.md").write_text(
        "# PerfSage real text-trace validation corpus\n\n"
        "This local-only corpus contains **50 unique, contiguous, non-overlapping segments** "
        "from **2 independent real device captures**. It does not claim to be 50 independent "
        "recordings. No synthetic trace rows were inserted.\n\n"
        "Use `manifest.json` to audit every segment back to its source SHA-256 and exact "
        "line/time range. The source material is customer-derived evaluation data: do not "
        "commit or redistribute this directory.\n",
        encoding="utf-8",
    )
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-root",
        type=Path,
        default=Path(r"F:\codrax\codrax\eval\fixtures\real_traces"),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("tmp/android-real-text-traces-50"),
    )
    args = parser.parse_args()
    manifest = build(args.source_root.resolve(), args.output.resolve())
    print(
        json.dumps(
            {
                "output": str(args.output.resolve()),
                "segments": manifest["trace_segment_count"],
                "independent_captures": manifest["independent_capture_count"],
                "synthetic_rows_added": manifest["synthetic_rows_added"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
