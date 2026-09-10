from __future__ import annotations

import re
import shutil
import sqlite3
import subprocess
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple


INDEX_SCHEMA_VERSION = 1
SOURCE_GLOBS = (
    "*.java",
    "*.kt",
    "*.cpp",
    "*.cc",
    "*.c",
    "*.h",
    "*.hpp",
    "*.aidl",
    "*.rs",
)
BASE_EXCLUDE_GLOBS = (
    "!**/out/**",
    "!**/.git/**",
    "!**/.repo/**",
    "!**/prebuilts/**",
    "!**/.gradle/**",
    "!**/.idea/**",
    "!**/node_modules/**",
)
NON_PRODUCTION_EXCLUDE_GLOBS = (
    "!**/test/**",
    "!**/tests/**",
    "!**/testcases/**",
    "!**/androidTest/**",
    "!**/unitTest/**",
    "!**/unit_tests/**",
    "!**/unittest/**",
    "!**/unittests/**",
    "!**/benchmark/**",
    "!**/benchmarks/**",
    "!**/fuzz/**",
    "!**/fuzzer/**",
    "!**/fuzzers/**",
    "!**/sample/**",
    "!**/samples/**",
    "!**/demo/**",
    "!**/demos/**",
    "!**/mock/**",
    "!**/mocks/**",
)


@lru_cache(maxsize=1)
def usable_ripgrep() -> Tuple[Optional[str], str]:
    """Return an executable rg path only after a real process probe succeeds."""
    executable = shutil.which("rg")
    if not executable:
        return None, "ripgrep (rg) was not found on PATH"
    try:
        completed = subprocess.run(
            [executable, "--version"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", check=False, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, "ripgrep (rg) was found but could not be executed: %s" % type(exc).__name__
    if completed.returncode != 0:
        return None, "ripgrep (rg) --version failed with exit code %d" % completed.returncode
    version = (completed.stdout.splitlines() or ["ripgrep"])[0].strip()
    return executable, version


def source_exclude_globs(*, include_non_production: bool = False) -> Tuple[str, ...]:
    return BASE_EXCLUDE_GLOBS + (() if include_non_production else NON_PRODUCTION_EXCLUDE_GLOBS)

_TYPE_RE = re.compile(
    r"\b(class|interface|enum|object|struct|union)\s+([A-Za-z_][A-Za-z0-9_$]*)"
)
_JAVA_METHOD_RE = re.compile(
    r"^(?:\s*(?:public|protected|private|internal|static|final|open|abstract|native|synchronized|override|inline|suspend|operator)\s+)*"
    r"(?:[A-Za-z_][A-Za-z0-9_$<>,.?\[\] :]*\s+)?([A-Za-z_][A-Za-z0-9_$]*)\s*\([^;{}]*\)\s*(?:throws\s+[^{}]+)?[={]"
)
_JAVA_METHOD_ANY_RE = re.compile(
    r"(?:\b(?:public|protected|private|internal|static|final|open|abstract|native|synchronized|override|inline|suspend|operator)\s+)*"
    r"(?:[A-Za-z_][A-Za-z0-9_$<>,.?\[\] :]*\s+)?([A-Za-z_][A-Za-z0-9_$]*)\s*\([^;{}]*\)\s*(?:throws\s+[^{}]+)?[={]"
)
_CPP_FUNCTION_RE = re.compile(
    r"^(?:\s*(?:static|inline|virtual|constexpr|const|extern)\s+)*"
    r"[A-Za-z_~][A-Za-z0-9_:<>,*&\s]*\s+([A-Za-z_~][A-Za-z0-9_:~]*)\s*\([^;{}]*\)\s*(?:const\s*)?[{]"
)
_CONTROL_NAMES = {"if", "for", "while", "switch", "catch", "when"}


@dataclass(frozen=True)
class IndexedLocation:
    root: Path
    relative_path: str
    line: int
    anchor: str
    symbol: str
    kind: str


@dataclass(frozen=True)
class IndexBuildStats:
    roots: int
    discovered_files: int
    indexed_files: int
    unchanged_files: int
    removed_files: int
    symbol_count: int
    elapsed_seconds: float

    def to_dict(self):
        return {
            "roots": self.roots,
            "discovered_files": self.discovered_files,
            "indexed_files": self.indexed_files,
            "unchanged_files": self.unchanged_files,
            "removed_files": self.removed_files,
            "symbol_count": self.symbol_count,
            "elapsed_seconds": self.elapsed_seconds,
        }


class CodeIndex:
    """Persistent metadata/symbol index. Source text stays in the original repository."""

    def __init__(self, path: Path):
        self.path = Path(path).resolve()

    @property
    def exists(self) -> bool:
        return self.path.is_file()

    def build(
        self,
        roots: Sequence[Path],
        *,
        progress: Optional[Callable[[str], None]] = None,
        include_non_production: bool = False,
        max_workers: int = 8,
    ) -> IndexBuildStats:
        rg_executable, rg_status = usable_ripgrep()
        if rg_executable is None:
            raise ValueError(
                "ripgrep (rg) is required to build the code index; %s" % rg_status
            )
        if progress:
            progress("rg check passed: %s" % rg_status)
        resolved_roots = [Path(root).resolve() for root in roots]
        max_workers = max(1, int(max_workers))
        for root in resolved_roots:
            if not root.is_dir():
                raise ValueError("code root is not a directory: %s" % root)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        started = time.perf_counter()
        with self._connect() as connection:
            self._create_schema(connection)
            discovered = indexed = unchanged = removed = symbols = 0
            for root_number, root in enumerate(resolved_roots, start=1):
                root_id = self._upsert_root(connection, root)
                if progress:
                    progress("scanning source file list for root %d/%d" % (
                        root_number, len(resolved_roots)
                    ))
                paths = self._list_files(
                    root, rg_executable=rg_executable,
                    include_non_production=include_non_production,
                )
                if progress:
                    progress("discovered %d source files for root %d/%d" % (
                        len(paths), root_number, len(resolved_roots)
                    ))
                discovered += len(paths)
                existing = {
                    row[1]: (row[0], row[2], row[3])
                    for row in connection.execute(
                        "SELECT id, relative_path, size, mtime_ns FROM files WHERE root_id=?",
                        (root_id,),
                    )
                }
                current_names = set()
                processed = 0
                pending = {}
                with ThreadPoolExecutor(
                    max_workers=max_workers, thread_name_prefix="perfsage-index"
                ) as executor:
                    for path in paths:
                        processed += 1
                        relative = path.relative_to(root).as_posix()
                        current_names.add(relative)
                        try:
                            stat = path.stat()
                        except OSError:
                            continue
                        prior = existing.get(relative)
                        if prior and prior[1:] == (stat.st_size, stat.st_mtime_ns):
                            unchanged += 1
                        else:
                            if prior:
                                file_id = prior[0]
                                connection.execute(
                                    "DELETE FROM symbols WHERE file_id=?", (file_id,)
                                )
                                connection.execute(
                                    "UPDATE files SET size=?, mtime_ns=? WHERE id=?",
                                    (stat.st_size, stat.st_mtime_ns, file_id),
                                )
                            else:
                                cursor = connection.execute(
                                    "INSERT INTO files(root_id, relative_path, size, mtime_ns) VALUES(?,?,?,?)",
                                    (root_id, relative, stat.st_size, stat.st_mtime_ns),
                                )
                                file_id = cursor.lastrowid
                            pending[executor.submit(_extract_symbols, path)] = file_id
                        if progress and processed % 1000 == 0:
                            progress(
                                "checked %d/%d files for root %d/%d; changed=%d unchanged=%d"
                                % (
                                    processed, len(paths), root_number,
                                    len(resolved_roots), indexed + len(pending), unchanged,
                                )
                            )
                        if len(pending) >= max_workers * 4:
                            completed, _ = wait(
                                pending, return_when=FIRST_COMPLETED
                            )
                            for future in completed:
                                found = future.result()
                                _insert_symbols(connection, pending.pop(future), found)
                                indexed += 1
                                symbols += len(found)
                                if progress and indexed % 1000 == 0:
                                    progress("indexed %d changed source files" % indexed)
                    while pending:
                        completed, _ = wait(
                            pending, return_when=FIRST_COMPLETED
                        )
                        for future in completed:
                            found = future.result()
                            _insert_symbols(connection, pending.pop(future), found)
                            indexed += 1
                            symbols += len(found)
                            if progress and indexed % 1000 == 0:
                                progress("indexed %d changed source files" % indexed)
                removed_names = set(existing) - current_names
                for relative in removed_names:
                    connection.execute(
                        "DELETE FROM files WHERE root_id=? AND relative_path=?",
                        (root_id, relative),
                    )
                removed += len(removed_names)
                connection.commit()
                if progress:
                    progress(
                        "completed root %d/%d; processed=%d changed=%d unchanged=%d removed=%d"
                        % (root_number, len(resolved_roots), processed, indexed, unchanged, removed)
                    )
            connection.execute(
                "INSERT OR REPLACE INTO metadata(key,value) VALUES('last_build_unix',?)",
                (str(time.time()),),
            )
            connection.commit()
        return IndexBuildStats(
            roots=len(resolved_roots),
            discovered_files=discovered,
            indexed_files=indexed,
            unchanged_files=unchanged,
            removed_files=removed,
            symbol_count=symbols,
            elapsed_seconds=round(time.perf_counter() - started, 3),
        )

    def search(
        self, anchors: Sequence[str], *, limit: int = 12, preferred_path: str = ""
    ) -> List[IndexedLocation]:
        if not self.exists or limit <= 0:
            return []
        results: List[IndexedLocation] = []
        seen = set()
        with self._connect() as connection:
            self._assert_schema(connection)
            for anchor in anchors:
                token = _anchor_token(anchor)
                if not token:
                    continue
                path_hint = _anchor_path_hint(anchor, token)
                rows = connection.execute(
                    """
                    SELECT r.path, f.relative_path, s.line, s.name, s.kind
                    FROM symbols s
                    JOIN files f ON f.id=s.file_id
                    JOIN roots r ON r.id=f.root_id
                    WHERE s.name = ? COLLATE NOCASE
                    ORDER BY CASE WHEN f.relative_path LIKE ? COLLATE NOCASE THEN 0 ELSE 1 END,
                             CASE WHEN f.relative_path LIKE ? COLLATE NOCASE THEN 0 ELSE 1 END,
                             CASE s.kind WHEN 'type' THEN 0 WHEN 'method' THEN 1 ELSE 2 END,
                             length(f.relative_path), s.line
                    LIMIT ?
                    """,
                    (
                        token,
                        "%%%s%%" % preferred_path if preferred_path else "%",
                        "%%%s%%" % path_hint,
                        limit * 2,
                    ),
                ).fetchall()
                if not rows:
                    container = _anchor_container_token(anchor, token)
                    if container:
                        rows = connection.execute(
                            """
                            SELECT r.path, f.relative_path, s.line, s.name, s.kind
                            FROM symbols s
                            JOIN files f ON f.id=s.file_id
                            JOIN roots r ON r.id=f.root_id
                            WHERE s.name = ? COLLATE NOCASE
                            ORDER BY CASE WHEN f.relative_path LIKE ? COLLATE NOCASE THEN 0 ELSE 1 END,
                                     length(f.relative_path), s.line
                            LIMIT ?
                            """,
                            (container, "%%%s%%" % container, limit * 2),
                        ).fetchall()
                exact_path = _anchor_exact_relative_path(anchor)
                if not rows and exact_path:
                    rows = connection.execute(
                        """
                        SELECT r.path, f.relative_path, 1, '', 'file'
                        FROM files f JOIN roots r ON r.id=f.root_id
                        WHERE f.relative_path = ? COLLATE NOCASE
                        ORDER BY length(f.relative_path)
                        LIMIT ?
                        """,
                        (exact_path, limit),
                    ).fetchall()
                for root, relative, line, symbol, kind in rows:
                    key = (root, relative, line)
                    if key in seen:
                        continue
                    seen.add(key)
                    results.append(
                        IndexedLocation(
                            root=Path(root),
                            relative_path=relative,
                            line=int(line),
                            anchor=anchor,
                            symbol=symbol,
                            kind=kind,
                        )
                    )
                    if len(results) >= limit:
                        return results
        return results

    def describe(self) -> Dict[str, int]:
        if not self.exists:
            return {"root_count": 0, "file_count": 0, "symbol_count": 0}
        with self._connect() as connection:
            self._assert_schema(connection)
            return {
                "root_count": connection.execute("SELECT count(*) FROM roots").fetchone()[0],
                "file_count": connection.execute("SELECT count(*) FROM files").fetchone()[0],
                "symbol_count": connection.execute("SELECT count(*) FROM symbols").fetchone()[0],
            }

    def indexed_roots(self) -> Tuple[Path, ...]:
        if not self.exists:
            return ()
        with self._connect() as connection:
            self._assert_schema(connection)
            return tuple(Path(row[0]).resolve() for row in connection.execute(
                "SELECT path FROM roots ORDER BY id"
            ))

    def _connect(self):
        connection = sqlite3.connect(str(self.path))
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
        return connection

    def _create_schema(self, connection) -> None:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS roots(
                id INTEGER PRIMARY KEY,
                path TEXT NOT NULL UNIQUE
            );
            CREATE TABLE IF NOT EXISTS files(
                id INTEGER PRIMARY KEY,
                root_id INTEGER NOT NULL REFERENCES roots(id) ON DELETE CASCADE,
                relative_path TEXT NOT NULL,
                size INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL,
                UNIQUE(root_id, relative_path)
            );
            CREATE TABLE IF NOT EXISTS symbols(
                id INTEGER PRIMARY KEY,
                file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                line INTEGER NOT NULL,
                signature TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_symbols_name ON symbols(name COLLATE NOCASE);
            CREATE INDEX IF NOT EXISTS idx_files_path ON files(relative_path COLLATE NOCASE);
            """
        )
        current = connection.execute(
            "SELECT value FROM metadata WHERE key='schema_version'"
        ).fetchone()
        if current and int(current[0]) != INDEX_SCHEMA_VERSION:
            raise ValueError("unsupported code index schema version: %s" % current[0])
        connection.execute(
            "INSERT OR REPLACE INTO metadata(key,value) VALUES('schema_version',?)",
            (str(INDEX_SCHEMA_VERSION),),
        )

    def _assert_schema(self, connection) -> None:
        try:
            current = connection.execute(
                "SELECT value FROM metadata WHERE key='schema_version'"
            ).fetchone()
        except sqlite3.DatabaseError as exc:
            raise ValueError("invalid PerfSage code index: %s" % self.path) from exc
        if not current or int(current[0]) != INDEX_SCHEMA_VERSION:
            raise ValueError("unsupported or incomplete PerfSage code index")

    @staticmethod
    def _upsert_root(connection, root: Path) -> int:
        connection.execute("INSERT OR IGNORE INTO roots(path) VALUES(?)", (str(root),))
        return connection.execute("SELECT id FROM roots WHERE path=?", (str(root),)).fetchone()[0]

    @staticmethod
    def _list_files(
        root: Path, *, rg_executable: str = "rg",
        include_non_production: bool = False
    ) -> List[Path]:
        command = [rg_executable, "--files"]
        for pattern in SOURCE_GLOBS:
            command.extend(["--glob", pattern])
        for pattern in source_exclude_globs(
            include_non_production=include_non_production
        ):
            command.extend(["--glob", pattern])
        command.append(str(root))
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if completed.returncode not in (0, 1):
            raise ValueError("failed to enumerate source files under %s" % root)
        return [Path(line) for line in completed.stdout.splitlines() if line.strip()]


def _insert_symbols(connection, file_id: int, found) -> None:
    connection.executemany(
        "INSERT INTO symbols(file_id, name, kind, line, signature) VALUES(?,?,?,?,?)",
        [
            (file_id, name, kind, line, signature)
            for name, kind, line, signature in found
        ],
    )


def _anchor_token(anchor: str) -> str:
    value = str(anchor or "").replace("\\", "/").strip()
    if not value:
        return ""
    if "/" in value:
        value = value.rsplit("/", 1)[-1]
    if "::" in value:
        value = value.rsplit("::", 1)[-1]
    elif "." in value and not re.search(r"\.(?:java|kt|cpp|cc|c|h|hpp|aidl|rs)$", value, re.I):
        value = value.rsplit(".", 1)[-1]
    if "." in value:
        value = value.rsplit(".", 1)[0]
    return value if len(value) >= 3 else ""


def _anchor_path_hint(anchor: str, token: str) -> str:
    value = str(anchor or "").replace("\\", "/")
    if "/" in value:
        return value.rsplit("/", 1)[-1].split(".", 1)[0]
    parts = [part for part in re.split(r"::|\.", value) if part]
    if len(parts) >= 2 and parts[-1] == token:
        return parts[-2]
    return token


def _anchor_container_token(anchor: str, token: str) -> str:
    value = str(anchor or "").replace("\\", "/")
    if "/" in value:
        return ""
    parts = [part for part in re.split(r"::|\.", value) if part]
    if len(parts) >= 2 and parts[-1].casefold() == token.casefold():
        container = parts[-2]
        return container if len(container) >= 3 else ""
    return ""


def _anchor_exact_relative_path(anchor: str) -> str:
    """Return only a repository-relative source path safe for indexed equality.

    A filename-only or fuzzy ``%token%`` lookup scans the entire files table and
    is prohibitively expensive for million-file Android workspaces.
    """
    value = str(anchor or "").replace("\\", "/").strip().lstrip("/")
    if ":/" in value[:4]:
        return ""
    if "/" not in value or not re.search(r"\.(?:java|kt|cpp|cc|c|h|hpp|aidl|rs)$", value, re.I):
        return ""
    return value


def _extract_symbols(path: Path) -> List[Tuple[str, str, int, str]]:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    symbols: List[Tuple[str, str, int, str]] = []
    seen = set()
    suffix = path.suffix.lower()
    for line_number, line in enumerate(lines, 1):
        stripped = line.strip()
        if not stripped or stripped.startswith(("//", "*", "#")):
            continue
        for match in _TYPE_RE.finditer(stripped):
            item = (match.group(2), "type", line_number, stripped[:500])
            if item[:3] not in seen:
                seen.add(item[:3])
                symbols.append(item)
        matcher = _CPP_FUNCTION_RE if suffix in {".c", ".cc", ".cpp", ".h", ".hpp"} else _JAVA_METHOD_RE
        match = matcher.match(stripped)
        if match:
            name = match.group(1).rsplit("::", 1)[-1]
            if name not in _CONTROL_NAMES:
                item = (name, "method", line_number, stripped[:500])
                if item[:3] not in seen:
                    seen.add(item[:3])
                    symbols.append(item)
        # Generated and compact sources can contain a class and several method
        # declarations on one physical line.  Index every declaration so a
        # later report never needs a repository-wide textual fallback.
        if suffix in {".java", ".kt", ".aidl", ".rs"}:
            for method_match in _JAVA_METHOD_ANY_RE.finditer(stripped):
                name = method_match.group(1)
                if name in _CONTROL_NAMES:
                    continue
                item = (name, "method", line_number, stripped[:500])
                if item[:3] not in seen:
                    seen.add(item[:3])
                    symbols.append(item)
    return symbols
