"""Durable report intake and bounded recovery, independent of upstream caches."""
from collections import Counter
from collections.abc import Mapping
from copy import deepcopy
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import traceback

from .frame_data import FrameDataAdapter, FrameDataError, _records

LOGGER = logging.getLogger("perfsage.pipeline")


def _default(value):
    if hasattr(value, "item"):
        return value.item()
    if isinstance(value, Path):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    raise TypeError("report intake cannot serialize type %s" % type(value).__name__)


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=_default)


def _digest(value):
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _mapping(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            return {}
    return value if isinstance(value, Mapping) else {}


def identity(row):
    context = _mapping(row.get("perfsage_context"))
    key = _mapping(context.get("frame_key")) or row
    values = [key.get("trace_path_id"), key.get("function_name")]
    if any(v is None or isinstance(v, (Mapping, list, bool)) or not str(v).strip()
           or isinstance(v, float) and not math.isfinite(v) for v in values):
        return None
    return "::".join(str(v) for v in values)


def atomic_text(path, text):
    return _atomic_write(path,lambda stream:stream.write(text))


def atomic_json(path, value, **options):
    """Keep formatted output without materializing a second full result string."""
    return _atomic_write(path,lambda stream:json.dump(value,stream,**options))


def _atomic_write(path, write):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            write(stream)
            stream.flush()
            os.fsync(stream.fileno())
        # Windows readers/virus scanners can briefly hold the destination
        # without delete sharing. Retry the atomic replacement, never truncate
        # the previous checkpoint or treat a persistent denial as success.
        for attempt in range(6):
            try:
                os.replace(temporary, path)
                break
            except PermissionError as exc:
                if getattr(exc, 'winerror', None) not in (5, 32, 33) or attempt == 5:
                    raise
                LOGGER.warning('stage=checkpoint_write event=replace_retry path=%s attempt=%d winerror=%s',
                               path, attempt + 1, exc.winerror)
                time.sleep(0.05 * (2 ** attempt))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


class ReportState:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS inputs (
                    record_id TEXT PRIMARY KEY, position INTEGER, frame_key TEXT,
                    digest TEXT, payload TEXT, status TEXT DEFAULT 'pending', issues TEXT DEFAULT '[]');
                CREATE TABLE IF NOT EXISTS batches (batch_id TEXT PRIMARY KEY,
                    engine TEXT, members TEXT, portfolio TEXT);
                CREATE TABLE IF NOT EXISTS artifacts (name TEXT PRIMARY KEY, payload TEXT);
            """)

    def connect(self):
        return sqlite3.connect(str(self.path), timeout=30)

    def replace_inputs(self, rows):
        counts = Counter(identity(row) for row in rows)
        prepared = []
        for i, row in enumerate(rows):
            key = identity(row)
            record_id = key if key and counts[key] == 1 else "unidentified:%d" % i
            prepared.append((record_id, i, key, _digest(row), _json(row)))
        with self.connect() as db:
            old = {r[0]: r[1:] for r in db.execute("SELECT record_id,digest,status,issues FROM inputs")}
            db.execute("DELETE FROM inputs")
            for entry in prepared:
                previous = old.get(entry[0])
                status, issues = previous[1:] if previous and previous[0] == entry[3] else ("pending", "[]")
                db.execute("INSERT INTO inputs VALUES(?,?,?,?,?,?,?)", entry + (status, issues))
            db.execute("DELETE FROM artifacts WHERE name IN ('options','extras')")

    def rows(self):
        with self.connect() as db:
            return [dict(record_id=r[0], position=r[1], frame_key=r[2], digest=r[3],
                         row=json.loads(r[4]), status=r[5], issues=json.loads(r[6]))
                    for r in db.execute("SELECT * FROM inputs ORDER BY position")]

    def mark(self, record_id, status, issues=()):
        with self.connect() as db:
            db.execute("UPDATE inputs SET status=?,issues=? WHERE record_id=?", (status, _json(list(issues)), record_id))

    def put(self, name, value):
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO artifacts VALUES(?,?)", (name, _json(value)))

    def get(self, name, default=None):
        with self.connect() as db:
            row = db.execute("SELECT payload FROM artifacts WHERE name=?", (name,)).fetchone()
        return json.loads(row[0]) if row else default

    def save_batch(self, engine, entries, portfolio):
        members = {e["record_id"]: e["digest"] for e in entries}
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO batches VALUES(?,?,?,?)",
                       (_digest([engine, members]), engine, _json(members), _json(portfolio)))
            db.executemany("UPDATE inputs SET status='completed',issues='[]' WHERE record_id=?",
                           [(e["record_id"],) for e in entries])

    def reusable(self, engine, entries):
        current = {e["record_id"]: e["digest"] for e in entries}
        covered, portfolios = set(), []
        with self.connect() as db:
            batches = db.execute("SELECT members,portfolio FROM batches WHERE engine=? ORDER BY rowid DESC", (engine,)).fetchall()
        for members_json, portfolio_json in batches:
            members = json.loads(members_json)
            if not set(members) & covered and all(current.get(k) == v for k, v in members.items()):
                covered.update(members)
                portfolios.append(json.loads(portfolio_json))
        return covered, portfolios

    def repair(self, rows, replacements=None):
        updates = dict(replacements or {})
        for row in rows:
            key = identity(row)
            if not key:
                raise FrameDataError("repair requires frame identity; use replacements={record_id: corrected_row} for an unidentified row")
            if key in updates:
                raise FrameDataError("duplicate repair identity")
            updates[key] = row
        with self.connect() as db:
            for record_id, row in updates.items():
                old = db.execute("SELECT status FROM inputs WHERE record_id=?", (record_id,)).fetchone()
                if not old or old[0] == "completed":
                    raise FrameDataError("repair record must exist and be incomplete: %s" % record_id)
                db.execute("UPDATE inputs SET frame_key=?,digest=?,payload=?,status='pending',issues='[]' WHERE record_id=?",
                           (identity(row), _digest(row), _json(row), record_id))

    def append(self, rows):
        keys = [identity(row) for row in rows]
        if any(not key for key in keys) or len(set(keys)) != len(keys):
            raise FrameDataError("append_frames requires unique trace_path_id/function_name in each batch")
        with self.connect() as db:
            position = db.execute("SELECT COALESCE(MAX(position),-1)+1 FROM inputs").fetchone()[0]
            for key, row in zip(keys, rows):
                payload, digest = _json(row), _digest(row)
                existing = db.execute("SELECT record_id,digest FROM inputs WHERE frame_key=?", (key,)).fetchall()
                if len(existing) > 1:
                    raise FrameDataError("ambiguous existing frame identity; repair the isolated records first")
                if existing:
                    if existing[0][1] != digest:
                        db.execute("UPDATE inputs SET digest=?,payload=?,status='pending',issues='[]' WHERE record_id=?",
                                   (digest, payload, existing[0][0]))
                else:
                    db.execute("INSERT INTO inputs VALUES(?,?,?,?,?,'pending','[]')", (key, position, key, digest, payload))
                    position += 1


def _engine(service, threshold):
    root = Path(__file__).resolve().parents[2]
    # Excludes templates: changing layout must not rerun model/code analysis.
    files = sorted((root / "src/perfsage").glob("*.py")) + sorted((root / "data").rglob("*.json"))
    revision = [(str(p.relative_to(root)), p.stat().st_mtime_ns, p.stat().st_size) for p in files]
    settings = getattr(service.workflow, "settings", None)
    return _digest([revision, type(service.workflow).__module__, type(service.workflow).__qualname__,
                    vars(settings) if settings is not None else {}, threshold, service.report_context, service.code_roots])


def _issues(exc):
    current = exc
    while current:
        if getattr(current, "issues", None):
            return list(current.issues)
        current = current.__cause__
    message = str(exc)
    known = next((field for field in ("function_cost", "trace_path_id", "function_name", "perfsage_context", "root_cause_id", "perfsage_category") if field in message), "perfsage_context")
    return [{"json_path": "$." + known, "rule_code": "FRAME_INPUT_INVALID",
             "rule": "帧身份、基础时长或根因字段无法按契约解析", "exception_type": type(exc).__name__,
             "remediation": "核对该字段的真实来源、类型和必填约束；修正此帧后补交，不要重跑整批"}]


def _projection(row, issues=()):
    """Display-only base facts. Never feed invalid evidence to solution mining."""
    context = _mapping(row.get("perfsage_context"))
    key, scene, metrics = (_mapping(context.get(name)) for name in ("frame_key", "scene", "frame_metrics"))
    fields = {name: (key.get(name) if key else row.get(name)) for name in ("trace_path_id", "function_name")}
    for name in ("app_name", "test_scene_name", "atom_scene_operation"):
        value = scene.get(name, row.get(name))
        if isinstance(value, str):
            fields[name] = value
    value = metrics.get("function_cost_ms") if context else row.get("function_cost", row.get("fucntion_cost"))
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
        fields["function_cost"] = value
    paths = [i.get("json_path", "") for i in issues]
    def usable(number):
        return isinstance(number, (int, float)) and not isinstance(number, bool) and math.isfinite(number) and number >= 0
    for name in ("running", "runnable", "sleep", "d", "io"):
        metric = name + "_ms"
        number = metrics.get(metric) if context else row.get(name)
        if usable(number) and not any(p in {"$", "$.frame_metrics"} or metric in p for p in paths):
            fields[name] = number
    comparison = _mapping(context.get("comparison"))
    base_key = _mapping(comparison.get("baseline_frame_key"))
    if (not any(p.startswith("$.comparison") or p == "$" for p in paths)
        and comparison.get("matched_status") in {"基线丢帧", "基线未丢帧"}
        and all(isinstance(base_key.get(k), (str, int)) and not isinstance(base_key.get(k), bool)
                and str(base_key[k]).strip() for k in ("trace_path_id", "function_name"))
        and usable(comparison.get("baseline_cost_ms"))):
        fields.update(matched_trace_path_id=base_key["trace_path_id"], matched_function_name=base_key["function_name"],
                      matched_function_cost=comparison["baseline_cost_ms"], matched_status=comparison["matched_status"])
        if isinstance(comparison.get("match_reason"), str):
            fields["match_reason"] = comparison["match_reason"]
    for name in ("trace_url", "base_trace_url"):
        value = context.get(name, row.get(name))
        if isinstance(value, str):
            fields[name] = value
    return fields


def _merge(portfolios, rows, threshold):
    if not portfolios:
        return {"solutions": []}
    if len(portfolios) == 1:
        return deepcopy(portfolios[0])
    solutions = [s for p in portfolios for s in p.get("solutions", [])]
    if not solutions:
        return {"solutions": []}
    from .solution_mining import _merge_frame_solutions, _select_report_recommendations, _limit_research_repetition
    analysis = FrameDataAdapter(threshold).build(rows)
    # Cross-batch merge uses the existing evidence-specific fingerprint.
    solutions = _merge_frame_solutions(solutions, analysis.frames)
    solutions.sort(key=lambda s: -(s.get("evidence_summary") or {}).get("affected_frames", 0))
    for rank, solution in enumerate(solutions, 1):
        solution["rank"] = rank
    _limit_research_repetition(solutions, max_uses_per_paper=1)
    selection = _select_report_recommendations(solutions, analysis.frames)
    overlays = {}
    for p in portfolios:
        overlays.update((p.get("metadata") or {}).get("trace_fact_overlays") or {})
    return {"schema_version": "2.0", "solutions": solutions,
            "summary": "已汇总%d个成功批次的建议；未完成帧单独列出。" % len(portfolios),
            "warnings": list(dict.fromkeys(w for p in portfolios for w in p.get("warnings", []))),
            "metadata": {"frame_count": len(rows), "trace_fact_overlays": overlays,
                         "report_recommendation_selection": selection,
                         "recovered_batch_metadata": [p.get("metadata", {}) for p in portfolios]}}


def process_saved(service, state, options, *, analyze_frames=True):
    from .report_service import build_report_data
    from .reporting import ReportRenderer
    threshold = options["jank_threshold_ms"]
    entries = state.rows()
    keys = Counter(e["frame_key"] for e in entries if e["frame_key"])
    valid, display = [], []
    for entry in entries:
        try:
            if not entry["frame_key"] or keys[entry["frame_key"]] > 1:
                raise FrameDataError("trace_path_id/function_name is missing or duplicated")
            FrameDataAdapter(threshold).build([entry["row"]])
            valid.append(entry)
            display.append(entry["row"])
        except FrameDataError as exc:
            issues = _issues(exc)
            state.mark(entry["record_id"], "context_invalid", issues)
            for issue in issues:
                LOGGER.error(_json(dict(stage="report_frame_validation", status="isolated",
                    row_index=entry["position"], record_id=entry["record_id"], frame_key=entry["frame_key"], **issue)))
            projected = _projection(entry["row"], issues)
            if entry["frame_key"] and keys[entry["frame_key"]] == 1:
                try:
                    FrameDataAdapter(threshold).build([projected])
                    display.append(projected)
                except FrameDataError:
                    pass
    engine = _engine(service, threshold)
    covered, portfolios = state.reusable(engine, valid)
    pending = [e for e in valid if e["record_id"] not in covered]
    LOGGER.info(_json({"stage": "report_recovery", "status": "restored",
        "input_frame_count": len(entries), "cached_frame_count": len(covered),
        "cached_batch_count": len(portfolios), "pending_frame_count": len(pending),
        "invalid_frame_count": len(entries)-len(valid), "state_path": str(state.path)}))
    for entry in valid:
        state.mark(entry["record_id"], "completed" if entry["record_id"] in covered else "pending")
    extras = state.get("extras", {})

    def publish():
        portfolio = _merge(portfolios, [e["row"] for e in valid], threshold)
        service.last_portfolio = portfolio
        report = build_report_data(display, portfolio=portfolio, jank_threshold_ms=threshold, **extras)
        statuses = state.rows()
        counts = Counter(e["status"] for e in statuses)
        progress = {"input_frame_count": len(entries), "completed_frame_count": counts["completed"],
                    "context_invalid_frame_count": counts["context_invalid"],
                    "analysis_failed_frame_count": counts["analysis_failed"], "pending_frame_count": counts["pending"],
                    "displayed_frame_count": len(display), "unidentified_frame_count": sum(not e["frame_key"] for e in entries),
                    "issues": [dict(record_id=e["record_id"], frame_key=e["frame_key"], status=e["status"], issues=e["issues"])
                               for e in statuses if e["issues"]]}
        progress["status"] = "complete" if counts["completed"] == len(entries) else "partial"
        progress["operation_stage"] = options.get("operation_stage", "not_requested")
        progress["report_stage"] = options.get("report_stage", "frame_advice")
        if progress["operation_stage"] == "pending":
            progress["status"] = "partial"
        report["processing_status"] = progress
        # Input table is authoritative for jank counts, even if detail is quarantined.
        operation_pairs = (extras.get("operation_mining_result") or {}).get("operation_pair_summaries", [])
        known_jank_count = sum((p.get("target") or {}).get("jank_count", 0) for p in operation_pairs)
        total_jank_count = max(len(entries), known_jank_count)
        for location in (report["overview"]["version_comparison"], report["frame"]["overview"]):
            location["target_frame_count"] = total_jank_count
        progress["known_jank_frame_count"] = total_jank_count
        if counts["completed"] < total_jank_count:
            progress["status"] = "partial"
        comparison = report["overview"]["version_comparison"]
        comparison["frame_count_delta"] = total_jank_count - comparison.get("baseline_frame_count", 0)
        comparison["frame_count_delta_ratio"] = round(comparison["frame_count_delta"] / max(1, comparison.get("baseline_frame_count", 0)) * 100, 1)
        for field in ("core_issues", "root_cause_distribution", "issue_list"):
            for item in report["overview"].get(field, []):
                if "total_frame_ratio" in item:
                    item["total_frame_ratio"] = round(item.get("affected_frames", 0) / max(1, total_jank_count) * 100, 1)
        by_key = {e["frame_key"]: e for e in statuses if e["frame_key"]}
        for item in report["frame"]["items"]:
            status = by_key[item["frame_key"]]["status"]
            if status != "completed":
                item["processing_status"] = status
        # Commit report data first: an interrupted HTML write is recoverable without analysis.
        state.put("report", report)
        state.put("portfolio", portfolio)
        atomic_text(service.output_path.with_suffix(".diagnostics.json"), _json(progress))
        atomic_text(service.output_path, ReportRenderer().render(report, report_title=options["report_title"]))
        service.last_processing_status = progress
        LOGGER.info(_json(dict(stage="report_checkpoint", **{k: v for k, v in progress.items() if k != "issues"})))
        if service.on_checkpoint:
            service.on_checkpoint(service.output_path, dict(progress))

    publish()
    if not analyze_frames:
        return service.output_path
    size = service.recovery_batch_size
    for offset in range(0, len(pending), size):
        batch = pending[offset:offset+size]
        LOGGER.info(_json(dict(stage="report_analysis_batch", status="started", frame_count=len(batch), cached_frame_count=len(covered))))
        try:
            portfolio = service.workflow.run([e["row"] for e in batch], jank_threshold_ms=threshold,
                report_context=service.report_context, code_roots=service.code_roots)
        except Exception as exc:
            # System/config failures are visible, not disguised as successful model results.
            for entry in batch:
                state.mark(entry["record_id"], "analysis_failed", [{"json_path": "$.workflow",
                    "rule_code": "ANALYSIS_BATCH_FAILED", "rule": "建议分析批次失败", "exception_type": type(exc).__name__,
                    "remediation": "查看前一条工作流错误；修复配置或实现后执行 resume()，成功批次会复用"}])
            LOGGER.error(_json({"stage": "report_analysis_batch", "status": "failed",
                "exception_type": type(exc).__name__, "reason_code": "ANALYSIS_BATCH_FAILED",
                "locations": [{"file": f.filename, "line": f.lineno, "function": f.name}
                              for f in traceback.extract_tb(exc.__traceback__)],
                "remediation": "根据前一条工作流错误及调用位置修正；使用 resume() 继续，已保存的成功批次不重跑"}))
        else:
            state.save_batch(engine, batch, portfolio)
            portfolios.append(portfolio)
        publish()
    return service.output_path
