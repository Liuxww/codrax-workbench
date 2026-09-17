"""Local immutable history snapshots for explicit cross-version comparison."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple


HISTORY_TABLES = ("operations", "frames", "jank_frames", "events", "trace_metadata")


class HistoryStoreError(ValueError):
    pass


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _snapshot_fingerprint(snapshot: Mapping[str, Any]) -> str:
    digest = hashlib.sha256()
    for table in HISTORY_TABLES:
        digest.update(table.encode("utf-8"))
        for row in snapshot.get(table, []):
            digest.update(_canonical(row).encode("utf-8"))
            digest.update(b"\n")
    return digest.hexdigest()


class HistoryStore:
    schema_version = 1

    def __init__(self, database_path: Any) -> None:
        self.path = Path(database_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialise()

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(str(self.path))
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA secure_delete=ON")
        try:
            yield connection
        finally:
            connection.close()

    def _initialise(self) -> None:
        with self._connect() as connection:
            connection.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS history_schema (
                    version INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS history_dataset (
                    dataset_id TEXT PRIMARY KEY,
                    content_fingerprint TEXT NOT NULL UNIQUE,
                    label TEXT NOT NULL,
                    test_version TEXT,
                    test_date TEXT,
                    status TEXT NOT NULL CHECK(status IN ('importing','ready','failed','superseded')),
                    created_at TEXT NOT NULL,
                    metadata_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS history_row (
                    dataset_id TEXT NOT NULL REFERENCES history_dataset(dataset_id) ON DELETE CASCADE,
                    table_name TEXT NOT NULL,
                    row_ordinal INTEGER NOT NULL,
                    app_name TEXT,
                    test_scene_name TEXT,
                    test_scene_trial_id TEXT,
                    operation_ordinal TEXT,
                    trace_path_id TEXT,
                    function_name TEXT,
                    row_json TEXT NOT NULL,
                    PRIMARY KEY(dataset_id, table_name, row_ordinal)
                );
                CREATE INDEX IF NOT EXISTS idx_history_scope
                    ON history_row(dataset_id, table_name, app_name, test_scene_name,
                                   test_scene_trial_id, operation_ordinal);
                CREATE INDEX IF NOT EXISTS idx_history_frame
                    ON history_row(dataset_id, table_name, trace_path_id, function_name);
                CREATE TABLE IF NOT EXISTS history_selection (
                    position INTEGER PRIMARY KEY,
                    dataset_id TEXT NOT NULL UNIQUE REFERENCES history_dataset(dataset_id)
                );
            """)
            row = connection.execute("SELECT version FROM history_schema LIMIT 1").fetchone()
            if row is None:
                connection.execute("INSERT INTO history_schema(version) VALUES (?)", (self.schema_version,))
            elif int(row[0]) != self.schema_version:
                raise HistoryStoreError("unsupported history schema version: %s" % row[0])
            connection.commit()

    @staticmethod
    def _validate_snapshot(snapshot: Mapping[str, Any]) -> Dict[str, List[Dict[str, Any]]]:
        if not isinstance(snapshot, Mapping):
            raise HistoryStoreError("snapshot must be an object")
        result: Dict[str, List[Dict[str, Any]]] = {}
        for table in HISTORY_TABLES:
            rows = snapshot.get(table, [])
            if hasattr(rows, "to_dict"):
                rows = rows.to_dict("records")
            if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
                raise HistoryStoreError("snapshot.%s must be a DataFrame or list[dict]" % table)
            result[table] = [dict(row) for row in rows]
        if not result["operations"] or not result["frames"]:
            raise HistoryStoreError("snapshot.operations and snapshot.frames must not be empty")
        return result

    def import_snapshot(self, snapshot: Mapping[str, Any], *, label: str = "",
                        metadata: Optional[Mapping[str, Any]] = None) -> str:
        tables = self._validate_snapshot(snapshot)
        fingerprint = _snapshot_fingerprint(tables)
        dataset_id = "history_%s" % fingerprint[:16]
        first = tables["operations"][0]
        metadata_value = dict(metadata or {})
        display_label = str(label or first.get("test_version") or dataset_id)
        with self._connect() as connection:
            existing = connection.execute(
                "SELECT dataset_id FROM history_dataset WHERE content_fingerprint=?",
                (fingerprint,),
            ).fetchone()
            if existing:
                return str(existing["dataset_id"])
            try:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    "INSERT INTO history_dataset VALUES (?,?,?,?,?,?,?,?)",
                    (dataset_id, fingerprint, display_label, str(first.get("test_version") or ""),
                     str(first.get("test_date") or ""), "importing",
                     datetime.now(timezone.utc).isoformat(), _canonical(metadata_value)),
                )
                insert_sql = """INSERT INTO history_row(
                    dataset_id,table_name,row_ordinal,app_name,test_scene_name,
                    test_scene_trial_id,operation_ordinal,trace_path_id,function_name,row_json
                ) VALUES (?,?,?,?,?,?,?,?,?,?)"""
                for table, rows in tables.items():
                    payload = []
                    for ordinal, row in enumerate(rows):
                        payload.append((
                            dataset_id, table, ordinal, str(row.get("app_name") or ""),
                            str(row.get("test_scene_name") or ""),
                            str(row.get("test_scene_trial_id") or ""),
                            str(row.get("operation_ordinal") or ""),
                            str(row.get("trace_path_id") or ""),
                            str(row.get("function_name") or ""), _canonical(row),
                        ))
                    connection.executemany(insert_sql, payload)
                connection.execute("UPDATE history_dataset SET status='ready' WHERE dataset_id=?",
                                   (dataset_id,))
                connection.commit()
            except Exception:
                connection.rollback()
                raise
        return dataset_id

    def list_datasets(self) -> List[Dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute("""
                SELECT d.*, COUNT(r.row_ordinal) AS row_count
                FROM history_dataset d LEFT JOIN history_row r USING(dataset_id)
                GROUP BY d.dataset_id ORDER BY d.created_at
            """).fetchall()
        return [dict(row) for row in rows]

    def inspect_dataset(self, dataset_id: str) -> Dict[str, Any]:
        with self._connect() as connection:
            dataset = connection.execute(
                "SELECT * FROM history_dataset WHERE dataset_id=?", (dataset_id,)
            ).fetchone()
            if dataset is None:
                raise HistoryStoreError("history dataset does not exist: %s" % dataset_id)
            counts = connection.execute("""
                SELECT table_name, COUNT(*) AS row_count FROM history_row
                WHERE dataset_id=? GROUP BY table_name ORDER BY table_name
            """, (dataset_id,)).fetchall()
            selected = connection.execute(
                "SELECT position FROM history_selection WHERE dataset_id=?", (dataset_id,)
            ).fetchone()
        result = dict(dataset)
        result["table_counts"] = {row["table_name"]: row["row_count"] for row in counts}
        result["selected_position"] = selected["position"] if selected else None
        return result

    def select_datasets(self, dataset_ids: Sequence[str]) -> None:
        values = [str(value) for value in dataset_ids]
        if len(values) != len(set(values)):
            raise HistoryStoreError("history selection contains duplicate dataset ids")
        with self._connect() as connection:
            if values:
                placeholders = ",".join("?" for _ in values)
                ready = {row["dataset_id"] for row in connection.execute(
                    "SELECT dataset_id FROM history_dataset WHERE status='ready' AND dataset_id IN (%s)" % placeholders,
                    values,
                )}
                missing = [value for value in values if value not in ready]
                if missing:
                    raise HistoryStoreError("history selection contains missing or non-ready dataset ids")
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("DELETE FROM history_selection")
            connection.executemany("INSERT INTO history_selection(position,dataset_id) VALUES (?,?)",
                                   list(enumerate(values)))
            connection.commit()

    def selected_dataset_ids(self) -> List[str]:
        with self._connect() as connection:
            return [str(row["dataset_id"]) for row in connection.execute(
                "SELECT dataset_id FROM history_selection ORDER BY position"
            )]

    def load_snapshot(self, dataset_id: str, *, app_name=None, test_scene_name=None) -> Dict[str, List[Dict[str, Any]]]:
        info = self.inspect_dataset(dataset_id)
        if info["status"] != "ready":
            raise HistoryStoreError("history dataset is not ready: %s" % dataset_id)
        result = {table: [] for table in HISTORY_TABLES}
        if (app_name is None) != (test_scene_name is None):
            raise HistoryStoreError('history scope requires both app_name and test_scene_name')
        with self._connect() as connection:
            if app_name is None:
                rows = connection.execute("""
                    SELECT table_name,row_json FROM history_row WHERE dataset_id=?
                    ORDER BY table_name,row_ordinal
                """, (dataset_id,)).fetchall()
            else:
                rows = connection.execute("""
                    SELECT table_name,row_json FROM history_row WHERE dataset_id=? AND (
                        (app_name=? AND test_scene_name=?) OR
                        (table_name='trace_metadata' AND trace_path_id IN (
                            SELECT trace_path_id FROM history_row WHERE dataset_id=?
                            AND table_name='frames' AND app_name=? AND test_scene_name=?)))
                    ORDER BY table_name,row_ordinal
                """, (dataset_id,app_name,test_scene_name,dataset_id,app_name,test_scene_name)).fetchall()
        for row in rows:
            result[row["table_name"]].append(json.loads(row["row_json"]))
        return result

    def preview_delete_dataset(self, dataset_id: str) -> Dict[str, Any]:
        info = self.inspect_dataset(dataset_id)
        return {"dataset_id": dataset_id, "label": info["label"],
                "status": info["status"], "table_counts": info["table_counts"],
                "selected_position": info["selected_position"],
                "can_delete": info["selected_position"] is None}

    def delete_dataset(self, dataset_id: str) -> Dict[str, Any]:
        preview = self.preview_delete_dataset(dataset_id)
        if not preview["can_delete"]:
            raise HistoryStoreError("history dataset is selected; clear or update selection first")
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            deleted_rows = connection.execute(
                "SELECT COUNT(*) FROM history_row WHERE dataset_id=?", (dataset_id,)
            ).fetchone()[0]
            cursor = connection.execute("DELETE FROM history_dataset WHERE dataset_id=?", (dataset_id,))
            if cursor.rowcount != 1:
                connection.rollback()
                raise HistoryStoreError("history dataset does not exist: %s" % dataset_id)
            connection.commit()
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return {"dataset_id": dataset_id, "deleted_rows": int(deleted_rows), "status": "deleted"}

    def vacuum(self) -> None:
        with self._connect() as connection:
            connection.execute("VACUUM")
