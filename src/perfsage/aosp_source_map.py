"""Auditable Android 16 upstream-source evidence for deterministic playbooks."""

from __future__ import annotations

import json
import hashlib
import re
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Sequence


_CATEGORY_MECHANISMS = {
    "phase_high_load": ("ui_frame_traversal", "hwui_render_submission", "bufferqueue_and_fence"),
    "gpu_long_task": ("hwui_render_submission", "bufferqueue_and_fence"),
    "shader_compilation": ("hwui_render_submission",),
    "compute_supply_shortage": ("performance_hint_and_task_profile",),
    "cpu_scheduling_delay": ("performance_hint_and_task_profile",),
    "priority_inversion": ("performance_hint_and_task_profile",),
    "sleep_blocking": ("performance_hint_and_task_profile",),
    "lock_contention": ("performance_hint_and_task_profile",),
    "gc_long_pause": ("art_gc_and_jit",),
    "jit_compilation": ("art_gc_and_jit",),
}

_CATEGORY_SOURCE_PACKS = {
    "synchronous_binder": ("binder_message_loop", "synchronization"),
    "sleep_blocking": ("binder_message_loop", "synchronization"),
    "lock_contention": ("synchronization",),
    "priority_inversion": ("binder_message_loop", "synchronization", "scheduler_control"),
    "cpu_scheduling_delay": ("scheduler_control",),
    "compute_supply_shortage": ("scheduler_control",),
    "io_blocking": ("storage_assets",),
    "phase_high_load": ("input_window_surface", "activity_lifecycle"),
    "gpu_long_task": ("input_window_surface",),
    "gc_long_pause": ("art_memory_detail",),
    "jit_compilation": ("activity_lifecycle",),
}


@lru_cache(maxsize=1)
def load_android16_aosp_mechanisms() -> Dict[str, Dict[str, Any]]:
    with resources.open_text(
        "perfsage.knowledge", "android16_aosp_mechanisms.json", encoding="utf-8"
    ) as handle:
        payload = json.load(handle)
    if payload.get("schema_version") != 1 or payload.get("platform") != "android16":
        raise ValueError("unsupported Android 16 AOSP mechanism map")
    return {item["id"]: item for item in payload["mechanisms"]}


def source_evidence_for_category(category: str) -> List[Dict[str, Any]]:
    mechanisms = load_android16_aosp_mechanisms()
    result = []
    for mechanism_id in _CATEGORY_MECHANISMS.get(category, ()):
        mechanism = mechanisms.get(mechanism_id)
        if not mechanism:
            continue
        item = dict(mechanism)
        item["source_files"] = [_enrich_source_file(source) for source in mechanism["source_files"]]
        result.append(item)
    packs = load_android16_aosp_expansion()
    for pack_id in _CATEGORY_SOURCE_PACKS.get(category, ()):
        pack = packs.get(pack_id)
        if not pack:
            continue
        result.append({
            "id": pack_id,
            "purpose": pack["purpose"],
            "source_files": [_enrich_source_file(source) for source in pack["files"]],
            "call_edges": [],
            "control_points": [],
            "evidence_boundary": "该包提供 AOSP 默认机制证据；未出现对应 Trace/源码锚点时不得把它当作本帧事实。",
        })
    return result


def aosp_evidence_for_branch(references: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Resolve a branch's explicit ``aosp_source`` references to single files.

    Each reference points at one source file inside a mechanism or a pack.
    Missing or renamed entries are skipped so a stale selector degrades to an
    empty evidence list instead of crashing report generation.
    """
    mechanisms = load_android16_aosp_mechanisms()
    packs = load_android16_aosp_expansion()
    result = []
    for ref in references:
        if not isinstance(ref, Mapping) or ref.get("kind") != "aosp_source":
            continue
        source_kind = ref.get("source")
        item_id = str(ref.get("id") or "")
        path = str(ref.get("path") or "")
        if source_kind == "mechanism":
            mechanism = mechanisms.get(item_id)
            if not mechanism:
                continue
            source_file = _find_source_file(mechanism.get("source_files") or [], path)
            if not source_file:
                continue
            item = dict(mechanism)
            item["source_files"] = [_enrich_source_file(source_file)]
            result.append(item)
        elif source_kind == "pack":
            pack = packs.get(item_id)
            if not pack:
                continue
            source_file = _find_source_file(pack.get("files") or [], path)
            if not source_file:
                continue
            result.append({
                "id": item_id,
                "purpose": pack.get("purpose", ""),
                "source_files": [_enrich_source_file(source_file)],
                "call_edges": [],
                "control_points": [],
                "evidence_boundary": "该包提供 AOSP 默认机制证据；未出现对应 Trace/源码锚点时不得把它当作本帧事实。",
            })
    return result


def _find_source_file(files: Sequence[Mapping[str, Any]], path: str) -> Mapping[str, Any]:
    for source in files:
        if str(source.get("path") or "") == path:
            return source
    return {}


def all_source_files() -> Iterable[Dict[str, Any]]:
    for mechanism in load_android16_aosp_mechanisms().values():
        yield from mechanism["source_files"]


@lru_cache(maxsize=1)
def load_android16_aosp_expansion() -> Dict[str, Dict[str, Any]]:
    with resources.open_text(
        "perfsage.knowledge", "android16_aosp_expansion.json", encoding="utf-8"
    ) as handle:
        payload = json.load(handle)
    if payload.get("schema_version") != 1 or payload.get("platform") != "android16":
        raise ValueError("unsupported Android 16 AOSP expansion map")
    return {item["id"]: item for item in payload["source_packs"]}


def source_files_for_packs(pack_ids: Iterable[str]) -> Iterable[Dict[str, Any]]:
    packs = load_android16_aosp_expansion()
    for pack_id in pack_ids:
        pack = packs.get(pack_id)
        if not pack:
            raise ValueError("unknown Android 16 AOSP source pack: %s" % pack_id)
        yield from pack["files"]


def verify_local_android16_snapshot() -> Dict[str, Any]:
    """Verify an optional public AOSP cache without reading any internal source."""
    root = Path(__file__).resolve().parents[2] / "resources" / "aosp-android16-core"
    manifest_path = root / "manifest.json"
    if not manifest_path.exists():
        return {"available": False, "valid": False, "files": []}
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    files = []
    for entry in manifest.get("files", []):
        path = root / entry["local_path"]
        digest = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        files.append({"local_path": entry["local_path"], "exists": path.exists(), "sha256_matches": digest == entry.get("sha256")})
    return {
        "available": True,
        "valid": (
            manifest.get("platform") == "android16"
            and not manifest.get("errors")
            and all(item["sha256_matches"] for item in files)
        ),
        "branch": "android16-release",
        "files": files,
    }


def _enrich_source_file(source: Dict[str, Any]) -> Dict[str, Any]:
    item = {
        **source,
        "branch": "android16-release",
        "url": "https://android.googlesource.com/%s/+/refs/heads/android16-release/%s"
        % (source["repo"], source["path"]),
    }
    relative = Path(source["repo"].replace("platform/", "")) / source["path"]
    snapshot = Path(__file__).resolve().parents[2] / "resources" / "aosp-android16-core" / relative
    if snapshot.exists():
        lines = snapshot.read_text(encoding="utf-8", errors="replace").splitlines()
        anchors = []
        for symbol in source["symbols"]:
            token = symbol.rsplit(".", 1)[-1]
            line = next((index + 1 for index, value in enumerate(lines) if re.search(r"\b%s\b" % re.escape(token), value)), None)
            if line:
                anchors.append({"symbol": symbol, "line": line})
        item["local_path"] = str(relative).replace("\\", "/")
        item["local_anchors"] = anchors
    return item
