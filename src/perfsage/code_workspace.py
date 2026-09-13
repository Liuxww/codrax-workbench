from __future__ import annotations

import hashlib
import os
import re
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .code_index import CodeIndex, source_exclude_globs, usable_ripgrep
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
_SOURCE_SUFFIXES = {".java", ".kt", ".cpp", ".cc", ".c", ".h", ".hpp", ".aidl", ".rs"}
# This is deliberately a bounded emergency path.  Production repository-scale
# retrieval and index building should use ripgrep; however a missing executable
# must not make report generation fail before the model can run.
_FALLBACK_EXCLUDED_DIRS = {
    "out", ".git", ".repo", "prebuilts", ".gradle", ".idea", "node_modules",
    "test", "tests", "testcases", "androidtest", "unittest", "unit_tests",
    "unittests", "benchmark", "benchmarks", "fuzz", "fuzzer", "fuzzers",
    "sample", "samples", "demo", "demos", "mock", "mocks",
}


@dataclass(frozen=True)
class SourceHit:
    source_id: str
    root_id: str
    relative_path: str
    line: int
    anchor: str
    content: str
    retrieval_reason: str
    parent_source_id: str
    performance_signals: List[Dict[str, str]]
    retrieval_confidence: str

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
        max_related_hits_per_cause: int = 4,
        snippet_context_lines: int = 12,
        search_timeout_seconds: int = 12,
        index_path: Optional[Path] = None,
        max_context_chars: int = 30000,
    ):
        if not roots:
            raise CodeWorkspaceError("at least one code root is required")
        self.roots = [Path(root).resolve() for root in roots]
        for root in self.roots:
            if not root.is_dir():
                raise CodeWorkspaceError("code root is not a directory: %s" % root)
        self._rg_executable, self._rg_status = usable_ripgrep()
        self.max_anchors_per_cause = max_anchors_per_cause
        self.max_hits_per_cause = max_hits_per_cause
        self.max_related_hits_per_cause = max_related_hits_per_cause
        self.snippet_context_lines = snippet_context_lines
        self.search_timeout_seconds = search_timeout_seconds
        self.index = CodeIndex(index_path) if index_path else None
        self.max_context_chars = max_context_chars
        self._last_index_hit_count = 0
        self._search_cache: Dict[Tuple[str, ...], Tuple[List[SourceHit], int]] = {}
        self._index_search_cache: Dict[Tuple[Tuple[str, ...], int, str], List[Any]] = {}
        self._related_cache: Dict[Tuple[str, ...], List[SourceHit]] = {}
        self._index_query_count = 0
        self._search_cache_hit_count = 0
        self._related_cache_hit_count = 0
        self._full_repository_rg_count = 0

    def build_context(
        self,
        candidates: Sequence[CauseAggregate],
        *,
        max_candidates: int = 6,
        seed_locations_by_ref: Optional[
            Mapping[Tuple[str, str], Sequence[Mapping[str, Any]]]
        ] = None,
        progress: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> Dict[str, Any]:
        started = time.monotonic()
        last_progress = started
        contexts: List[Dict[str, Any]] = []
        total_hits = 0
        total_index_hits = 0
        total_source_chars = 0
        counted_source_locations = set()
        selected_candidates = candidates[:max_candidates]
        for candidate_number, candidate in enumerate(selected_candidates, 1):
            seeded_hits: List[SourceHit] = []
            for seed in (seed_locations_by_ref or {}).get(
                (candidate.frame_key, candidate.root_cause_id), ()
            ):
                hit = self.source_hit_for_location(
                    str(seed.get("relative_path") or ""),
                    str(seed.get("anchor") or ""),
                    line=seed.get("line"),
                    retrieval_reason="aosp_mechanism_anchor",
                )
                if hit:
                    seeded_hits.append(hit)
            anchors = extract_code_anchors(
                [candidate.cause_name] + list(candidate.sample_evidence)
            )
            for anchor in _context_anchors(candidate.context_summary):
                _append_unique(anchors, anchor)
            anchors = anchors[: self.max_anchors_per_cause]
            # Curated AOSP locations are already branch-specific and trusted;
            # broad symbol search would add unrelated framework hits (and turn
            # a small built-in snapshot into a slow repository scan).
            hits = seeded_hits if seeded_hits else self.search(anchors)
            deduplicated: List[SourceHit] = []
            seen_locations = set()
            for hit in hits:
                marker = (hit.root_id, hit.relative_path, hit.line)
                if marker not in seen_locations:
                    seen_locations.add(marker)
                    deduplicated.append(hit)
            hits = deduplicated
            direct_index_hits = 0 if seeded_hits else self._last_index_hit_count
            if not seeded_hits:
                hits.extend(self._expand_related_sources(hits))
            bounded_hits = []
            for hit in hits:
                location = (hit.root_id, hit.relative_path, hit.line)
                added_chars = 0 if location in counted_source_locations else len(hit.content)
                if total_source_chars + added_chars > self.max_context_chars:
                    break
                bounded_hits.append(hit)
                total_source_chars += added_chars
                counted_source_locations.add(location)
            hits = bounded_hits
            total_hits += len(hits)
            total_index_hits += direct_index_hits
            contexts.append({
                "frame_key": candidate.frame_key,
                "root_cause_id": candidate.root_cause_id,
                "anchors": anchors,
                "sources": [hit.to_dict() for hit in hits],
                "status": "found" if hits else "anchor_or_source_not_found",
            })
            now = time.monotonic()
            if progress and (
                candidate_number == len(selected_candidates)
                or candidate_number % 10 == 0
                or now - last_progress >= 5.0
            ):
                progress({
                    "candidate_count": len(selected_candidates),
                    "completed_candidate_count": candidate_number,
                    "unique_anchor_group_count": len(self._search_cache),
                    "index_query_count": self._index_query_count,
                    "index_hit_count": total_index_hits,
                    "search_cache_hit_count": self._search_cache_hit_count,
                    "related_cache_hit_count": self._related_cache_hit_count,
                    "full_repository_rg_count": self._full_repository_rg_count,
                    "elapsed_ms": round((now - started) * 1000, 1),
                })
                last_progress = now
        return {
            "roots": ["code-root-%d" % (index + 1) for index in range(len(self.roots))],
            "by_cause_ref": contexts,
            "limits": {
                "candidate_count": min(len(candidates), max_candidates),
                "source_hit_count": total_hits,
                "max_hits_per_cause": self.max_hits_per_cause,
                "max_related_hits_per_cause": self.max_related_hits_per_cause,
                "snippet_context_lines": self.snippet_context_lines,
                "source_char_count": total_source_chars,
                "max_context_chars": self.max_context_chars,
                "retrieval_mode": (
                    "symbol_index_only"
                    if self.index and self.index.exists
                    else "rg_only"
                    if self._rg_executable
                    else "bounded_python_fallback"
                ),
                "ripgrep_available": bool(self._rg_executable),
                "index_configured": self.index is not None,
                "index_available": bool(self.index and self.index.exists),
                "index_hit_count": total_index_hits,
                "index_query_count": self._index_query_count,
                "search_cache_hit_count": self._search_cache_hit_count,
                "related_cache_hit_count": self._related_cache_hit_count,
                "unique_anchor_group_count": len(self._search_cache),
                "full_repository_rg_count": self._full_repository_rg_count,
            },
        }

    def source_hit_for_location(
        self,
        relative_path: str,
        anchor: str,
        *,
        line: Optional[Any] = None,
        retrieval_reason: str = "trace_anchor",
    ) -> Optional[SourceHit]:
        """Create a bounded, trusted hit for a curated local source location."""
        if not relative_path or not anchor:
            return None
        for root_index, root in enumerate(self.roots, start=1):
            path = (root / relative_path).resolve()
            try:
                path.relative_to(root)
            except ValueError:
                continue
            if not path.is_file():
                continue
            resolved_line: Optional[int]
            try:
                resolved_line = int(line) if line is not None else None
            except (TypeError, ValueError):
                resolved_line = None
            if not resolved_line or resolved_line < 1:
                token = anchor.rsplit(".", 1)[-1].rsplit("::", 1)[-1]
                lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
                resolved_line = next(
                    (
                        index
                        for index, value in enumerate(lines, start=1)
                        if re.search(r"\b%s\b" % re.escape(token), value)
                    ),
                    None,
                )
            if resolved_line:
                return self._source_hit(
                    root,
                    root_index,
                    path,
                    resolved_line,
                    anchor,
                    retrieval_reason=retrieval_reason,
                )
        return None

    def search(self, anchors: Sequence[str]) -> List[SourceHit]:
        cache_key = tuple(str(anchor) for anchor in anchors if str(anchor).strip())
        cached = self._search_cache.get(cache_key)
        if cached is not None:
            self._search_cache_hit_count += 1
            hits, index_hit_count = cached
            self._last_index_hit_count = index_hit_count
            return list(hits)
        hits: List[SourceHit] = []
        seen = set()
        self._last_index_hit_count = 0
        if self.index and self.index.exists:
            allowed_roots = {root.resolve() for root in self.roots}
            indexed = self._indexed_search(anchors, limit=self.max_hits_per_cause * 3)
            for location in indexed:
                root = location.root.resolve()
                if root not in allowed_roots:
                    continue
                source_path = root / location.relative_path
                resolved_line = location.line
                requested_token = _search_token(location.anchor)
                if (
                    requested_token
                    and location.symbol
                    and requested_token.casefold() != str(location.symbol).casefold()
                ):
                    resolved_line = _find_token_line(source_path, requested_token) or resolved_line
                key = (source_path, resolved_line)
                if key in seen:
                    continue
                seen.add(key)
                root_index = self.roots.index(root) + 1
                hit = self._source_hit(
                    root,
                    root_index,
                    source_path,
                    resolved_line,
                    location.anchor,
                )
                if hit:
                    hits.append(hit)
                    self._last_index_hit_count += 1
                if len(hits) >= self.max_hits_per_cause:
                    self._search_cache[cache_key] = (list(hits), self._last_index_hit_count)
                    return hits
            # A valid persistent index is the repository-scale retrieval
            # boundary.  Never fall through to an all-root grep: one miss over
            # a million files can cost more than all indexed lookups combined.
            self._search_cache[cache_key] = (list(hits), self._last_index_hit_count)
            return hits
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
                        self._search_cache[cache_key] = (list(hits), 0)
                        return hits
        self._search_cache[cache_key] = (list(hits), 0)
        return hits

    def _rg(self, root: Path, anchor: str):
        self._full_repository_rg_count += 1
        query = _search_token(anchor)
        if not query:
            return []
        if not self._rg_executable:
            return self._bounded_python_search(root, query)
        command = [
            self._rg_executable,
            "-n",
            "--no-heading",
            "--color",
            "never",
            "--fixed-strings",
            "--glob",
            "*.{java,kt,cpp,cc,c,h,hpp,aidl,rs}",
        ]
        for pattern in source_exclude_globs():
            command.extend(["--glob", pattern])
        command.extend([query, str(root)])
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
        except (OSError, subprocess.TimeoutExpired):
            return []
        if completed.returncode not in (0, 1):
            return []
        parsed = []
        for raw_line in completed.stdout.splitlines()[: self.max_hits_per_cause * 4]:
            match = re.match(r"^(.*?):(\d+):(.*)$", raw_line)
            if match:
                parsed.append((Path(match.group(1)), int(match.group(2)), match.group(3)))
        return parsed

    def _bounded_python_search(self, root: Path, query: str):
        """Last-resort scanner for small demos or restricted Python PATHs.

        It deliberately examines only a bounded number of production source
        files and time.  It is not a substitute for ripgrep on AOSP-scale
        repositories, where the result is safely "not found" rather than an
        unbounded scan.
        """
        deadline = time.monotonic() + min(float(self.search_timeout_seconds), 3.0)
        scanned = 0
        matches = []
        needle = query.lower()
        for directory, names, files in os.walk(root):
            names[:] = [
                name for name in names
                if name.lower() not in _FALLBACK_EXCLUDED_DIRS
            ]
            for filename in files:
                if scanned >= 2500 or time.monotonic() >= deadline:
                    return matches
                path = Path(directory) / filename
                if path.suffix.lower() not in _SOURCE_SUFFIXES:
                    continue
                scanned += 1
                try:
                    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
                except OSError:
                    continue
                for line_number, content in enumerate(lines, start=1):
                    if needle in content.lower():
                        matches.append((path, line_number, content))
                        if len(matches) >= self.max_hits_per_cause * 4:
                            return matches
        return matches

    def _source_hit(
        self,
        root: Path,
        root_index: int,
        path: Path,
        line: int,
        anchor: str,
        *,
        retrieval_reason: str = "trace_anchor",
        parent_source_id: str = "",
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
        identity = "code-root-%d:%s:%d" % (root_index, relative.as_posix(), line)
        source_id = "source-" + hashlib.sha1(identity.encode("utf-8")).hexdigest()[:12]
        return SourceHit(
            source_id=source_id,
            root_id="code-root-%d" % root_index,
            relative_path=relative.as_posix(),
            line=line,
            anchor=anchor,
            content="\n".join(numbered),
            retrieval_reason=retrieval_reason,
            parent_source_id=parent_source_id,
            performance_signals=_detect_performance_signals("\n".join(numbered)),
            retrieval_confidence=("high" if retrieval_reason == "trace_anchor" else "medium"),
        )

    def _expand_related_sources(self, direct_hits: Sequence[SourceHit]) -> List[SourceHit]:
        cache_key = tuple(hit.source_id for hit in direct_hits)
        cached = self._related_cache.get(cache_key)
        if cached is not None:
            self._related_cache_hit_count += 1
            return list(cached)
        related: List[SourceHit] = []
        seen_locations = {(hit.root_id, hit.relative_path, hit.line) for hit in direct_hits}
        for parent in direct_hits:
            symbols = _invoked_symbols(parent.content)
            for symbol in _interop_symbols(parent.content):
                _append_unique(symbols, symbol)
            for symbol in symbols:
                indexed = (
                    self._indexed_search(
                        [symbol],
                        limit=3,
                        preferred_path=Path(parent.relative_path).parent.as_posix(),
                    )
                    if self.index and self.index.exists
                    else []
                )
                locations = [
                    (location.root, location.relative_path, location.line, location.anchor)
                    for location in indexed
                ]
                if not locations and not (self.index and self.index.exists):
                    locations = []
                    for root in self.roots:
                        for path, line, _ in self._rg(root, symbol)[:3]:
                            try:
                                relative = path.resolve().relative_to(root)
                            except ValueError:
                                continue
                            locations.append((root, relative.as_posix(), line, symbol))
                for root, relative, line, anchor in locations:
                    resolved_root = Path(root).resolve()
                    if resolved_root not in self.roots:
                        continue
                    root_index = self.roots.index(resolved_root) + 1
                    marker = ("code-root-%d" % root_index, str(relative), int(line))
                    if marker in seen_locations:
                        continue
                    hit = self._source_hit(
                        resolved_root,
                        root_index,
                        resolved_root / relative,
                        int(line),
                        anchor,
                        retrieval_reason="one_hop_callee",
                        parent_source_id=parent.source_id,
                    )
                    if hit:
                        seen_locations.add(marker)
                        related.append(hit)
                    if len(related) >= self.max_related_hits_per_cause:
                        self._related_cache[cache_key] = list(related)
                        return related
        self._related_cache[cache_key] = list(related)
        return related

    def _indexed_search(
        self, anchors: Sequence[str], *, limit: int, preferred_path: str = ""
    ) -> List[Any]:
        if not (self.index and self.index.exists):
            return []
        key = (tuple(str(anchor) for anchor in anchors), int(limit), str(preferred_path))
        if key not in self._index_search_cache:
            self._index_query_count += 1
            self._index_search_cache[key] = list(self.index.search(
                anchors, limit=limit, preferred_path=preferred_path
            ))
        return list(self._index_search_cache[key])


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


def _find_token_line(path: Path, token: str) -> Optional[int]:
    """Resolve a method inside one class file returned by the symbol index."""
    try:
        pattern = re.compile(r"\b%s\b" % re.escape(token))
        with path.open("r", encoding="utf-8", errors="replace") as stream:
            for line_number, content in enumerate(stream, 1):
                if pattern.search(content):
                    return line_number
    except OSError:
        return None
    return None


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
            "caller",
        ):
            if blocker.get(field):
                _append_unique(values, str(blocker[field]))
    for item in context.get("top_cpu_competitors", []) or []:
        if not isinstance(item, dict):
            continue
        # high_load_threads currently guarantees a thread name but not an
        # executing function. Thread names are still useful source anchors for
        # Thread/Executor creation sites; bounded search keeps generic names
        # from flooding the model context.
        for field in ("thread_name", "function_name", "executing_function"):
            if item.get(field):
                _append_unique(values, str(item[field]))
    for item in context.get("call_stack_functions", []) or []:
        _append_unique(values, str(item))
    for item in context.get("frame_function_names", []) or []:
        _append_unique(values, str(item))
    return values


_CALL_RE = re.compile(r"(?<![A-Za-z0-9_$])([A-Za-z_][A-Za-z0-9_$]{3,})\s*\(")
_JNI_METHOD_RE = re.compile(r"\bnative\s+[A-Za-z0-9_$<>\[\].]+\s+([A-Za-z_][A-Za-z0-9_$]*)\s*\(")
_AIDL_INTERFACE_RE = re.compile(r"\b(I[A-Z][A-Za-z0-9_$]{2,})\b")
_IGNORED_CALLS = {
    "if", "for", "while", "switch", "catch", "return", "super", "this",
    "equals", "hashCode", "toString", "size", "get", "set", "add", "remove",
}


def _invoked_symbols(content: str) -> List[str]:
    values = []
    for symbol in _CALL_RE.findall(content or ""):
        if symbol not in _IGNORED_CALLS:
            _append_unique(values, symbol)
    return values[:8]


def _interop_symbols(content: str) -> List[str]:
    """Bounded hints for Java/Kotlin↔JNI and Binder/AIDL navigation.

    These are retrieval hints only; a hit never proves the runtime side or
    transaction implementation, so code advice remains source-backed.
    """
    values: List[str] = []
    for symbol in _JNI_METHOD_RE.findall(content or ""):
        _append_unique(values, symbol)
    for interface in _AIDL_INTERFACE_RE.findall(content or "")[:4]:
        _append_unique(values, interface)
    if "onTransact" in (content or ""):
        _append_unique(values, "onTransact")
    return values[:6]


_PERFORMANCE_APIS = (
    ("blocking_io", re.compile(r"\b(?:FileInputStream|FileOutputStream|RandomAccessFile|open|read|write|fsync|fdatasync)\b")),
    ("blocking_wait", re.compile(r"\b(?:wait|sleep|join|await|park)\s*\(")),
    ("lock_scope", re.compile(r"\b(?:synchronized|lock|tryLock)\b")),
    ("binder_sync", re.compile(r"\b(?:transact|call)\s*\(")),
    ("sync_persistence", re.compile(r"\b(?:commit|flush)\s*\(")),
    ("explicit_gc", re.compile(r"\b(?:System\s*\.\s*gc|Runtime\s*\.\s*getRuntime\s*\(\s*\)\s*\.\s*gc|requestConcurrentGC)\s*\(")),
    ("large_buffer_allocation", re.compile(r"\b(?:Bitmap\s*\.\s*createBitmap|ByteBuffer\s*\.\s*allocate(?:Direct)?|Array\s*\.\s*newInstance)\s*\(")),
    # Keep allocation detection conservative: a generic C++ `new` or every
    # constructor call would swamp framework searches with false positives.
    ("managed_allocation", re.compile(r"\bnew\s+(?:[A-Z][A-Za-z0-9_$]*|(?:byte|char|short|int|long|float|double|boolean))\s*(?:\[|\()")),
    ("baseline_profile", re.compile(r"\b(?:BaselineProfileRule|ProfileInstaller|baseline-prof\.txt|baseline\.prof)\b")),
    ("startup_profile", re.compile(r"\b(?:includeInStartupProfile|startup-prof\.txt|dexLayoutOptimization)\b")),
    ("dexpreopt_config", re.compile(r"\b(?:dex_preopt|PRODUCT_DEXPREOPT_SPEED_APPS|PRODUCT_SYSTEM_SERVER_COMPILER_FILTER|speed-profile)\b")),
    ("performance_hint_session", re.compile(r"\b(?:PerformanceHintManager|createHintSession|reportActualWorkDuration|updateTargetWorkDuration)\b")),
    ("view_measure_layout", re.compile(r"\b(?:onMeasure|onLayout|requestLayout|measureWithLargestChild)\b")),
    ("view_draw_record", re.compile(r"\b(?:onDraw|dispatchDraw|invalidate|saveLayer|drawBitmap)\b")),
    ("bufferqueue_boundary", re.compile(r"\b(?:dequeueBuffer|queueBuffer|eglSwapBuffers|ANativeWindow_dequeueBuffer|ANativeWindow_queueBuffer)\b")),
    ("gpu_resource_upload", re.compile(r"\b(?:glTexImage\w*|glBufferData|vkCmdCopyBuffer|vkCmdCopyBufferToImage|AHardwareBuffer_allocate)\b")),
    ("shader_compile", re.compile(r"\b(?:glCompileShader|vkCreateShaderModule|shaderc_compile_into_spv|SkRuntimeEffect)\b")),
    ("pipeline_create", re.compile(r"\b(?:vkCreateGraphicsPipelines|vkCreateComputePipelines|glLinkProgram)\b")),
    ("gpu_composition", re.compile(r"\b(?:HWC2_COMPOSITION_CLIENT|requiresClientComposition|clientComposition|ClientComposition)\b")),
    ("shader_execution", re.compile(r"\b(?:fragmentShader|vertexShader|RuntimeShader|SkRuntimeShaderBuilder)\b")),
    ("scheduler_control", re.compile(r"\b(?:setpriority|sched_setscheduler|pthread_setschedparam|uclamp|task_profile|SetTaskProfiles)\b")),
)


def _detect_performance_signals(content: str) -> List[Dict[str, str]]:
    signals = []
    for signal_type, pattern in _PERFORMANCE_APIS:
        match = pattern.search(content or "")
        if match:
            signals.append({"type": signal_type, "matched_token": match.group(0)})
    return signals
