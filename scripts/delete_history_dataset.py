"""Preview or safely delete one exact PerfSage history dataset."""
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
    parser.add_argument("--dataset-id", required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-dataset-id", default="")
    parser.add_argument("--vacuum", action="store_true")
    args = parser.parse_args()
    store = HistoryStore(args.database)
    preview = store.preview_delete_dataset(args.dataset_id)
    print(json.dumps({"action": "preview_delete", **preview}, ensure_ascii=False, sort_keys=True))
    if not args.execute:
        return 0
    if args.confirm_dataset_id != args.dataset_id:
        parser.error("--confirm-dataset-id must exactly match --dataset-id")
    result = store.delete_dataset(args.dataset_id)
    if args.vacuum:
        store.vacuum()
        result["vacuum"] = "completed"
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
