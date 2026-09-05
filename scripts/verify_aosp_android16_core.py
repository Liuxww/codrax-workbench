"""Verify the downloaded Android 16 AOSP evidence cache."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from perfsage.aosp_source_map import verify_local_android16_snapshot


if __name__ == "__main__":
    value = verify_local_android16_snapshot()
    print(json.dumps(value, ensure_ascii=False, indent=2))
    raise SystemExit(0 if value["valid"] else 1)
