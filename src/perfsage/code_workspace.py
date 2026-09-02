from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence

from .frame_data import CauseAggregate


class CodeWorkspaceError(ValueError):
    pass


_PATH_ANCHOR = re.compile(
    r"(?:[A-Za-z]:[\\/])?[A-Za-z0-9_.+@-]+(?:[\\/][A-Za-z0-9_.+@-]+)+\.(?:java|kt|cpp|cc|c|h|hpp|aidl|rs)"
)
_SYMBOL_ANCHOR = re.compile(
    r"(?<![A-Za-z0-9_$])(?:[A-Za-z_][A-Za-z0-9_$]*::[A-Za-z_~][A-Za-z0-9_$]*|(?:[A-Za-z_][A-Za-z0-9_$]*\.){1,6}[A-Za-z_][A-Za-z0-9_$]*)(?![A-Za-z0-9_$])"
)
_IGNORED_SYMBOLS = {
    "android.os",
    "java.lang",
    "impact.ms",
}


@dataclass(frozen=True)
class SourceHit:
    source_id: str
    root_id: str
    relative_path: str
    line: int
    anchor: str
    content: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class LocalCodeWorkspace:
    """Bounded, on-demand source retrieval for very large local repositories."""

    def __init__(
        self,
        roots: Sequence[Path],
        *,
        max_anchors_per_cause: int = 6,
        max_hits_per_cause: int = 4,
        snippet_context_lines: int = 12,
        search_timeout_seconds: int = 12,
    ):
        if not roots:
            raise CodeWorkspaceError("at least one code root is required")
        self.roots = [Path(root).resolve() for root in roots]
        for root in self.roots:
            if not root.is_dir():
                raise CodeWorkspaceError("code root is not a directory: %s" % root)
        if shutil.which("rg") is None:
            raise CodeWorkspaceError("ripgrep (rg) is required for local code retrieval")
        self.max_anchors_per_cause = max_anchors_per_cause
        self.max_hits_per_cause = max_hits_per_cause
        self.snippet_context_lines = snippet_context_lines
        self.search_timeout_seconds = search_timeout_seconds

    def build_context(
        self, candidates: Sequence[CauseAggregate], *, max_candidates: int = 6
    ) -> Dict[str, Any]:
        contexts: Dict[str, Any] = {}
        total_hits = 0
        for candidate in candidates[:max_candidates]:
            anchors = extract_code_anchors(
                [candidate.cause_name] + list(candidate.sample_evidence)
            )
            for anchor in _context_anchors(candidate.context_summary):
                _append_unique(anchors, anchor)
            anchors = anchors[: self.max_anchors_per_cause]
            hits = self.search(anchors)
            total_hits += len(hits)
            contexts[candidate.aggregate_id] = {
                "anchors": anchors,
                "sources": [hit.to_dict() for hit in hits],
                "status": "found" if hits else "anchor_or_source_not_found",
            }
        return {
            "roots": ["code-root-%d" % (index + 1) for index in range(len(self.roots))],
            "by_aggregate_id": contexts,
            "limits": {
                "candidate_count": min(len(candidates), max_candidates),
                "source_hit_count": total_hits,
                "max_hits_per_cause": self.max_hits_per_cause,
                "snippet_context_lines": self.snippet_context_lines,
            },
        }

    def search(self, anchors: Sequence[str]) -> List[SourceHit]:
        hits: List[SourceHit] = []
        seen = set()
        for anchor in anchors:
            for root_index, root in enumerate(self.roots, start=1):
                for path, line, _ in self._rg(root, anchor):
                    key = (path, line)
                    if key in seen:
                        continue
                    seen.add(key)
                    hit = self._source_hit(root, root_index, path, line, anchor)
                    if hit:
                        hits.append(hit)
                    if len(hits) >= self.max_hits_per_cause:
                        return hits
        return hits

    def _rg(self, root: Path, anchor: str):
        query = _search_token(anchor)
        if not query:
            return []
        command = [
            "rg",
            "-n",
            "--no-heading",
            "--color",
            "never",
            "--fixed-strings",
            "--glob",
            "*.{java,kt,cpp,cc,c,h,hpp,aidl,rs}",
            "--glob",
            "!out/**",
            "--glob",
            "!.git/**",
            "--glob",
            "!prebuilts/**",
            query,
            str(root),
        ]
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.search_timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return []
        if completed.returncode not in (0, 1):
            return []
        parsed = []
        for raw_line in completed.stdout.splitlines()[: self.max_hits_per_cause * 4]:
            match = re.match(r"^(.*?):(\d+):(.*)$", raw_line)
            if match:
                parsed.append((Path(match.group(1)), int(match.group(2)), match.group(3)))
        return parsed

    def _source_hit(
        self,
        root: Path,
        root_index: int,
        path: Path,
        line: int,
        anchor: str,
    ) -> SourceHit:
        try:
            resolved = path.resolve()
            relative = resolved.relative_to(root)
            lines = resolved.read_text(encoding="utf-8", errors="replace").splitlines()
        except (OSError, ValueError):
            return None
        start = max(0, line - 1 - self.snippet_context_lines)
        end = min(len(lines), line + self.snippet_context_lines)
        numbered = ["%d: %s" % (index + 1, lines[index]) for index in range(start, end)]
        identity = "%s:%d" % (relative.as_posix(), line)
        source_id = "source-" + hashlib.sha1(identity.encode("utf-8")).hexdigest()[:12]
        return SourceHit(
            source_id=source_id,
            root_id="code-root-%d" % root_index,
            relative_path=relative.as_posix(),
            line=line,
            anchor=anchor,
            content="\n".join(numbered),
        )


def extract_code_anchors(texts: Iterable[str]) -> List[str]:
    anchors: List[str] = []
    for text in texts:
        value = str(text or "")
        for match in _PATH_ANCHOR.findall(value):
            _append_unique(anchors, match)
        for match in _SYMBOL_ANCHOR.findall(value):
            if match.lower() not in _IGNORED_SYMBOLS:
                _append_unique(anchors, match)
    return anchors


def _search_token(anchor: str) -> str:
    normalized = anchor.replace("\\", "/")
    if "/" in normalized and "." in normalized.rsplit("/", 1)[-1]:
        return normalized.rsplit("/", 1)[-1]
    if re.search(r"\.(?:xml|json|db|sqlite|log|dat|bin|pb|prop|conf|cfg|txt)$", normalized, re.I):
        return normalized
    if "::" in normalized:
        return normalized.rsplit("::", 1)[-1]
    if "." in normalized:
        return normalized.rsplit(".", 1)[-1]
    return normalized if len(normalized) >= 4 else ""


def _append_unique(values: List[str], value: str) -> None:
    value = value.strip()
    if value and value not in values:
        values.append(value)


def _context_anchors(context: Dict[str, Any]) -> List[str]:
    values: List[str] = []
    for field in ("main_blocked_functions", "thread_names", "resource_names"):
        for item in context.get(field, []) or []:
            _append_unique(values, str(item))
    io_top = context.get("io_top_file") or {}
    if isinstance(io_top, dict) and io_top.get("path"):
        _append_unique(values, str(io_top["path"]).replace("\\", "/").rsplit("/", 1)[-1])
    blocker = context.get("top_blocking_thread") or {}
    if isinstance(blocker, dict):
        for field in (
            "waiting_function",
            "owner_function",
            "function_name",
            "executing_function",
            "lock_name",
        ):
            if blocker.get(field):
                _append_unique(values, str(blocker[field]))
    for item in context.get("top_cpu_competitors", []) or []:
        if not isinstance(item, dict):
            continue
        for field in ("function_name", "executing_function"):
            if item.get(field):
                _append_unique(values, str(item[field]))
    return values
