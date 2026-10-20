"""Mirror a deliberately small, auditable Android 16 AOSP source subset.

Run this only in a network-enabled, approved environment:
    python scripts/sync_aosp_android16_core.py

The script downloads public Apache-2.0 source snapshots; it never uploads local
code or trace data.  It intentionally excludes tests, generated files and the
rest of AOSP.  Review the generated manifest before consuming a snapshot.
"""

from __future__ import annotations

import base64
import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from perfsage.aosp_source_map import (
    all_source_files,
    load_android16_aosp_expansion,
    source_files_for_packs,
)


DESTINATION = ROOT / "resources" / "aosp-android16-core"
BRANCH = "refs/heads/android16-release"


def raw_url(repo: str, path: str) -> str:
    return f"https://android.googlesource.com/{repo}/+/{BRANCH}/{path}?format=TEXT"


def _unique_sources(sources):
    seen = set()
    for source in sources:
        key = (source["repo"], source["path"])
        if key not in seen:
            seen.add(key)
            yield source


def main() -> int:
    parser = argparse.ArgumentParser(description="Mirror auditable Android 16 AOSP mechanism packs")
    parser.add_argument(
        "--pack", action="append", choices=sorted(load_android16_aosp_expansion()),
        help="only mirror this expansion pack; repeatable. Default: core plus every pack.",
    )
    args = parser.parse_args()
    selected = args.pack or sorted(load_android16_aosp_expansion())
    sources = list(all_source_files()) + list(source_files_for_packs(selected))
    manifest_path = DESTINATION / "manifest.json"
    previous = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    entries = {
        (entry["repo"], entry["path"]): entry
        for entry in previous.get("files", [])
        if (DESTINATION / entry.get("local_path", "")).exists()
    }
    errors = []
    for source in _unique_sources(sources):
        repo, path = source["repo"], source["path"]
        relative = Path(repo.replace("platform/", "")) / path
        output = DESTINATION / relative
        output.parent.mkdir(parents=True, exist_ok=True)
        url = raw_url(repo, path)
        try:
            with urlopen(url, timeout=45) as response:
                raw = base64.b64decode(response.read())
            output.write_bytes(raw)
        except (URLError, OSError, ValueError) as error:
            errors.append({"repo": repo, "path": path, "url": url, "error": str(error)})
            print(f"FAILED {repo}/{path}: {error}", file=sys.stderr)
            continue
        entries[(repo, path)] = {
            "repo": repo, "branch": BRANCH, "path": path, "url": url,
            "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw),
            "symbols": source["symbols"], "local_path": str(relative).replace("\\", "/"),
        }
    manifest_path.write_text(json.dumps({
        "schema_version": 1, "platform": "android16", "fetched_at": datetime.now(timezone.utc).isoformat(),
        "license": "Upstream Android Open Source Project files retain their original Apache-2.0 headers.",
        "selected_packs": selected, "files": list(entries.values()), "errors": errors,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Mirrored {len(entries)} Android 16 AOSP files; {len(errors)} failed; output={DESTINATION}")
    return 0 if not errors else 2


if __name__ == "__main__":
    raise SystemExit(main())
