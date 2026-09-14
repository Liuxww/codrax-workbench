"""Run only the progressive cross-frame diagnosis on synthetic raw inputs.

This entry point deliberately skips solution mining, model calls and HTML
rendering.  It is intended for quickly inspecting alignment, cross-frame
patterns, selective Trace queries and (optionally) historical comparison.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
for import_root in (PROJECT_ROOT, PROJECT_ROOT / "src"):
    if str(import_root) not in sys.path:
        sys.path.insert(0, str(import_root))

from examples.progressive_trace_provider import DemoProgressiveTraceProvider  # noqa: E402
from examples.service_generate_e2e_fixture import build_service_generate_inputs  # noqa: E402
from perfsage.cross_frame_diagnosis import ProgressiveCrossFrameAnalyzer  # noqa: E402
from perfsage.diagnostics import configure_debug_logging  # noqa: E402
from perfsage.history_comparison import HistoricalComparisonAnalyzer  # noqa: E402
from perfsage.history_store import HISTORY_TABLES, HistoryStore  # noqa: E402


def _records(value):
    if hasattr(value, "to_dict"):
        value = value.to_dict("records")
    return [dict(row) for row in (value or [])]


def _history_analyzer(operation_context, database_path: Path):
    """Create three deterministic historical snapshots for the public demo."""
    store = HistoryStore(database_path)
    baseline = operation_context["baseline"]
    source = {table: _records(baseline.get(table, [])) for table in HISTORY_TABLES}
    dataset_ids = []
    for index, adjustment_ms in enumerate((-0.2, 0.0, 0.2), 1):
        snapshot = deepcopy(source)
        version = "demo-history-%d" % index
        for rows in snapshot.values():
            for row in rows:
                if "test_version" in row:
                    row["test_version"] = version
        for row in snapshot["frames"]:
            row["function_cost"] = max(
                0.1, float(row.get("function_cost") or 0.0) + adjustment_ms
            )
        dataset_ids.append(store.import_snapshot(snapshot, label=version))
    return HistoricalComparisonAnalyzer(store, dataset_ids)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=PROJECT_ROOT / "outputs" / "progressive_cross_frame_demo.json",
        help="Result JSON path.",
    )
    parser.add_argument(
        "--with-history",
        action="store_true",
        help="Also compare against three local demo history snapshots.",
    )
    parser.add_argument(
        "--history-db",
        type=Path,
        default=PROJECT_ROOT / "outputs" / "progressive_cross_frame_demo.sqlite3",
        help="SQLite path used only when --with-history is enabled.",
    )
    args = parser.parse_args()

    configure_debug_logging()
    inputs = build_service_generate_inputs(as_dataframes=False)
    operation_context = inputs["operation_context"]
    history = (
        _history_analyzer(operation_context, args.history_db)
        if args.with_history else None
    )
    analyzer = ProgressiveCrossFrameAnalyzer(
        DemoProgressiveTraceProvider(operation_context),
        history_analyzer=history,
    )
    result = analyzer.analyze(operation_context)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )
    print(json.dumps({
        "output": str(args.output.resolve()),
        "history_enabled": args.with_history,
        **result["summary"],
    }, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
