"""Explicitly import, inspect and select local PerfSage history snapshots."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC = PROJECT_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from perfsage.history_store import HistoryStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default=str(PROJECT_ROOT / "data" / "history" / "perfsage-history.sqlite3"))
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    inspect = commands.add_parser("inspect")
    inspect.add_argument("dataset_id")
    import_json = commands.add_parser("import-json")
    import_json.add_argument("path")
    import_json.add_argument("--label", default="")
    select = commands.add_parser("select")
    select.add_argument("dataset_ids", nargs="+")
    commands.add_parser("clear-selection")
    args = parser.parse_args()
    store = HistoryStore(args.database)
    if args.command == "list":
        result = store.list_datasets()
    elif args.command == "inspect":
        result = store.inspect_dataset(args.dataset_id)
    elif args.command == "import-json":
        payload = json.loads(Path(args.path).read_text(encoding="utf-8"))
        result = {"dataset_id": store.import_snapshot(payload, label=args.label)}
    elif args.command == "select":
        store.select_datasets(args.dataset_ids)
        result = {"selected_dataset_ids": store.selected_dataset_ids()}
    else:
        store.select_datasets([])
        result = {"selected_dataset_ids": []}
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
