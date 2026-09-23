"""Bounded investigation and explicit verification for complete test cases."""
from collections import Counter, defaultdict
from statistics import median
import math

from .diagnosis_orchestrator import (
    DiagnosisOrchestrator, DiagnosisInputError, _frame_key, _number, _stable_id,
)
from .progressive_facts import call_tree_features, wakeup_tree_features
from .trace_context import TraceQuery, TraceQueryResult, execute_deduplicated_batch
from .analysis_directions import directional_shift_gate


class ActiveDiagnosisOrchestrator(DiagnosisOrchestrator):
    def __init__(self, trace_provider=None, *, analysis_mode="difference",
                 max_trace_queries=128, interaction_matching=False, **kwargs):
        super().__init__(trace_provider, **kwargs)
        if analysis_mode not in {"difference", "optimization"}:
            raise ValueError("analysis_mode must be difference or optimization")
        self.analysis_mode = analysis_mode
        self.max_trace_queries = max(0, int(max_trace_queries))
        if interaction_matching:
            from .interaction_alignment import InteractionFrameMatcher
            self._alignment = InteractionFrameMatcher().align_operations

    def analyze_test_case(self, context):
        self._cache = {}
        self._query_count = 0
        self._events = []
        self._timeline = None
        self._capabilities = None
        self._retrieval = None
        result = super().analyze_test_case(context)
        result["analysis_mode"] = self.analysis_mode
        from .diagnosis_orchestrator import _records
        jank_keys = {_frame_key(r) for r in _records((context.get("target") or {}).get("jank_frames", []))}
        result["frame_scope_index"] = {_frame_key(r): {
            **{k: r.get(k) for k in ("app_name", "test_scene_name", "test_scene_trial_id", "operation_ordinal", "atom_scene_operation")},
            "is_jank": _frame_key(r) in jank_keys}
            for r in _records((context.get("target") or {}).get("frames", []))}
        grouped = {}
        for case in result["issue_cases"]:
            fact = case["evidence"].get("discriminating_fact")
            key = repr(fact["signature"]) if fact else case["hypothesis_id"]
            previous = grouped.get(key)
            origins = (previous.get("source_hypothesis_ids", []) if previous else []) + [case["hypothesis_id"]]
            if previous and previous["impact"]["unknown_frame_count"] <= case["impact"]["unknown_frame_count"]:
                previous["source_hypothesis_ids"] = origins
            else:
                case["source_hypothesis_ids"] = origins
                grouped[key] = case
        result["issue_cases"] = list(grouped.values())
        for status in ("confirmed", "suspected", "needs_review", "rejected"):
            result["summary"][status + "_count"] = sum(c["status"] == status for c in result["issue_cases"])
        result["summary"]["issue_case_count"] = len(result["issue_cases"])
        result["summary"]["trace_query_count"] = self._query_count
        result["summary"]["verification_complete_count"] = sum(
            c["impact"]["exact"] for c in result["issue_cases"])
        result["diagnostics"]["query_budget"] = self.max_trace_queries
        result["diagnostics"]["budget_used"] = self._query_count
        result["diagnostics"]["retrieval"]["query_count"] = self._query_count
        result["diagnostics"]["retrieval"]["status_counts"] = dict(Counter(r["status"] for r in self._cache.values()))
        result["diagnostics"]["query_failures"] = [dict(side=k[0], frame_key=k[1], fact_type=k[2], **r)
            for k, r in self._cache.items() if r["status"] == "error"]
        return result

    def _trace(self, storage, step, label, message, *, next_step, **details):
        if self._timeline is None:
            self._timeline = storage
        if step == "evidence_extraction":
            next_step = "汇总已逐帧核查的特征命中和未验证范围"
        super()._trace(self._timeline, step, label, message, next_step=next_step, **details)

    def analyze(self, context):
        """Service-compatible entry; preserve one investigation per test case."""
        from .diagnosis_orchestrator import _records
        frames = _records((context.get("target") or {}).get("frames", []))
        scopes = sorted({(r.get("app_name"), r.get("test_scene_name")) for r in frames})
        results = []
        for app, scene in scopes:
            selected = {"analysis": context.get("analysis", {})}
            for side in ("target", "baseline"):
                selected[side] = {}
                for name, values in (context.get(side) or {}).items():
                    if name == "trace_metadata":
                        selected[side][name] = _records(values)
                    else:
                        selected[side][name] = [r for r in _records(values)
                            if r.get("app_name") == app and r.get("test_scene_name") == scene]
            results.append(self.analyze_test_case(selected))
        return merge_active_results(results)

    def _prepare(self, context, *, align=True):
        data = super()._prepare(context, align=align)
        # Ambiguous identities invalidate pairing and impact membership.
        for side in ("target", "baseline"):
            seen = set()
            for index, row in enumerate(data[side + "_frames"]):
                for field in ("trace_path_id", "function_name", "test_scene_trial_id",
                              "operation_ordinal", "kernel_time", "function_cost"):
                    if row.get(field) is None:
                        raise DiagnosisInputError("%s.frames[%d].%s: required field missing" % (side, index, field))
                for field in ("kernel_time", "function_cost"):
                    value = row[field]
                    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                        raise DiagnosisInputError("%s.frames[%d].%s: expected finite non-negative number; actual_type=%s" % (side, index, field, type(value).__name__))
                key = _frame_key(row)
                if key in seen:
                    raise DiagnosisInputError("%s.frames[%d]: duplicate trace_path_id/function_name" % (side, index))
                seen.add(key)
            if any(_frame_key(r) not in seen for r in data[side + "_jank"]):
                raise DiagnosisInputError("%s.jank_frames: frame key not present in frames" % side)
        data["matches"] = {k: v for k, v in data["matches"].items() if v.get("quality") == "high"}
        return data

    def _observe(self, data):
        # Existing observations are retained only where their semantics apply.
        observations = super()._observe(data)
        if self.analysis_mode == "optimization":
            observations = [o for o in observations if o["kind"] == "existing_cause"]
        groups = defaultdict(list)
        for row in data["target_frames"]:
            groups[(str(row["test_scene_trial_id"]), row["operation_ordinal"],
                    row.get("atom_scene_operation", ""))].append(row)
        def add(kind, rows, description, magnitude, metadata):
            if not rows:
                return
            keys = list(dict.fromkeys(_frame_key(r) for r in rows))
            trials = sorted({str(r["test_scene_trial_id"]) for r in rows})
            observations.append({
                "observation_id": _stable_id("obs", [kind, keys]), "kind": kind,
                "signature": [kind, rows[0]["operation_ordinal"], keys[0]],
                "description": description, "frame_keys": keys,
                "baseline_frame_keys": [data["matches"][k]["baseline_frame_key"] for k in keys if k in data["matches"]],
                "trial_ids": trials, "median_magnitude": magnitude,
                "affected_jank_frames": len(set(keys) & data["target_jank_keys"]),
                "coverage_ratio": len(keys) / max(1, len(data["target_frames"])),
                "trial_coverage_ratio": len(trials) / max(1, len(groups)),
                "metadata": metadata,
            })
        for (_, ordinal, operation), rows in groups.items():
            rows.sort(key=lambda r: r["kernel_time"])
            costs = [r["function_cost"] for r in rows]
            center = median(costs)
            mad = median(abs(v - center) for v in costs)
            if self.analysis_mode == "optimization":
                outliers = [r for r in rows if r["function_cost"] > center + max(2.0, 3 * 1.4826 * mad)]
                add("cost_outlier", outliers, "%s中出现偏离本操作典型耗时的帧" % operation,
                    max((r["function_cost"] - center for r in outliers), default=0),
                    {"median_ms": center, "mad_ms": mad})
                expensive = [r for r in rows if r["function_cost"] > 16.6667]
                add("sustained_work", expensive, "%s中%d帧耗时超过16.67ms，需检查可避免的帧内工作" % (operation, len(expensive)),
                    median([r["function_cost"] for r in expensive]) if expensive else 0,
                    {"threshold_ms": 16.6667})
            else:
                changed, improved = [], []
                deltas = []
                for row in rows:
                    match = data["matches"].get(_frame_key(row))
                    base = data["baseline_by_key"].get(match["baseline_frame_key"]) if match else None
                    if not base:
                        continue
                    delta = row["function_cost"] - base["function_cost"]
                    if delta >= max(1, base["function_cost"] * .2):
                        changed.append(row)
                        deltas.append(delta)
                    elif -delta >= max(1, row["function_cost"] * .2):
                        improved.append(row)
                systematic = directional_shift_gate(len(changed), len(improved))
                if len(rows) >= 8 and not systematic:
                    changed = [row for row in changed if _frame_key(row) in data["target_jank_keys"]]
                    deltas = [row["function_cost"]-
                        data["baseline_by_key"][data["matches"][_frame_key(row)]["baseline_frame_key"]]["function_cost"]
                        for row in changed]
                add("all_frame_shift", changed, "%s中%d个可靠配对帧耗时劣化（含未丢帧）" % (operation, len(changed)),
                    median(deltas) if deltas else 0, {"metric": "function_cost",
                    "positive_material_frames": len(changed), "negative_material_frames": len(improved),
                    "systematic_shift": systematic, "method": "jank_or_directional_sign_gate"})
            # Adjacent-window shift: robust medians; an observation, not a causal test.
            window = 5
            for split in range(window, len(rows) - window + 1):
                before = median(costs[split-window:split])
                after = median(costs[split:split+window])
                threshold = max(2.0, 3 * 1.4826 * mad)
                if after - before < threshold:
                    continue
                if self.analysis_mode == "difference":
                    paired = []
                    for r in rows[split-window:split+window]:
                        m = data["matches"].get(_frame_key(r))
                        paired.append(data["baseline_by_key"].get(m["baseline_frame_key"]) if m else None)
                    if any(p is None for p in paired):
                        continue
                    base_shift = median(p["function_cost"] for p in paired[window:]) - median(p["function_cost"] for p in paired[:window])
                    if after - before - base_shift < threshold:
                        continue
                add("sequence_change", rows[split:split+window],
                    "%s在第%d帧附近出现连续耗时上升" % (operation, split + 1), after-before,
                    {"before_median_ms": before, "after_median_ms": after, "window_frames": window})
                break
        return observations

    def _fact_type(self, observation):
        if observation["kind"] in {"cost_outlier", "sustained_work", "all_frame_shift", "sequence_change"}:
            return "frame_call_tree"
        return super()._fact_type(observation)

    def _query(self, side, key, fact_type, data):
        return self._query_many([(side, key, fact_type)], data)[0]

    def _query_many(self, requests, data):
        """Fetch one evidence plan in a single provider round.

        Providers may group these queries again by Trace, so a plan covering
        many frames does not repeatedly open the same Trace file.
        """
        requests = list(requests)
        pending = []
        if getattr(self,"_capabilities",None) is None and self.trace_provider:
            self._capabilities = set(self.trace_provider.capabilities())
        for side, key, fact_type in requests:
            identity = (side, key, fact_type)
            if identity in getattr(self,"_cache",{}):
                continue
            if not self.trace_provider or self._query_count >= self.max_trace_queries:
                self._cache[identity] = {"status": "not_extracted", "reason": "provider_missing_or_budget_exhausted"}
                continue
            if fact_type not in self._capabilities:
                self._cache[identity] = {"status": "unsupported"}
                continue
            row = data[side + "_by_key"][key]
            query = TraceQuery(_stable_id("active", identity),
                {"trace_path_id": str(row["trace_path_id"]), "function_name": str(row["function_name"])},
                fact_type, "traverse", {"start_time_us": row["kernel_time"],
                    "end_time_us": row["kernel_time"] + row["function_cost"] * 1000,
                    "thread_roles": ["main", "render_thread"], "min_duration_us": 100.0}, side)
            pending.append((identity, query))
            self._query_count += 1
        if pending:
            if self._retrieval is not None:
                self._retrieval["query_count"] = self._query_count
            self._trace(self._events, "trace_query_start", "批量请求帧事实",
                        "本轮合并请求%d项树形事实，由数据接口按Trace复用解析。" % len(pending),
                        next_step="读取批量返回并校验", query_count=len(pending))
            try:
                returned = execute_deduplicated_batch(self.trace_provider, [item[1] for item in pending])
                for (identity, _), result in zip(pending, returned):
                    side, key, fact_type = identity
                    record = {"status": result.status, "error_code": result.error_code,
                              "complete": result.coverage.get("complete") is True,
                              "side": side, "frame_key": key, "fact_type": fact_type}
                    if result.status == "available":
                        if len(result.facts) != 1:
                            raise ValueError("facts: expected exactly one tree")
                        record["features"] = (call_tree_features if fact_type == "frame_call_tree" else wakeup_tree_features)(result.facts[0])
                    self._cache[identity] = record
            except Exception as exc:
                for identity, _ in pending:
                    self._cache.setdefault(identity, {"status": "error", "error_code": type(exc).__name__,
                        "diagnostic": exc.diagnostic() if hasattr(exc, "diagnostic") else {"rule": "provider batch call or tree validation failed"}})
            statuses = Counter(self._cache[identity].get("status", "error") for identity, _ in pending)
            self._trace(self._events, "trace_query", "批量提取帧事实",
                        "本轮%d项查询完成：%s。" % (len(pending), dict(statuses)),
                        next_step="校验树形数据并与配对帧比较", status_counts=dict(statuses))
        return [self._cache[(side, key, fact_type)] for side, key, fact_type in requests]

    def _measure_many(self, keys, fact_type, data):
        keys = list(dict.fromkeys(keys))
        requests = [("target", key, fact_type) for key in keys]
        if self.analysis_mode == "difference":
            requests.extend(("baseline", data["matches"][key]["baseline_frame_key"], fact_type)
                            for key in keys if key in data["matches"])
        self._query_many(requests, data)
        return {key: self._measure(key, fact_type, data) for key in keys}

    def _collect_evidence(self, hypotheses, data):
        # Keep representative extraction small; verification later reuses this cache.
        evidence = defaultdict(list)
        for hypothesis in hypotheses:
            fact_type = hypothesis["evidence_plan"]["fact_type"]
            if not fact_type:
                continue
            for key in hypothesis["evidence_plan"]["representative_frame_keys"]:
                evidence[hypothesis["hypothesis_id"]].append(self._query("target", key, fact_type, data))
                match = data["matches"].get(key)
                if match and self.analysis_mode == "difference":
                    evidence[hypothesis["hypothesis_id"]].append(self._query("baseline", match["baseline_frame_key"], fact_type, data))
        self._retrieval = {"status": "completed" if self.trace_provider else "not_configured",
                           "query_count": self._query_count}
        return evidence, self._retrieval

    @staticmethod
    def _features(record):
        values = {}
        for f in record.get("features", []):
            if "path" in f:
                if len(f["path"]) < 2:
                    continue
                signature = ("call", f["thread_role"], tuple(f["path"]))
                values[signature] = (f["total_duration_us"], f["count"])
            elif f.get("blocked_thread") != "<frame_root>":
                signature = ("wait", f["blocked_thread"], f["dependency_thread"])
                values[signature] = (f["dependency_duration_us"], f["occurrences"])
        return values

    def _measure(self, key, fact_type, data):
        target = self._query("target", key, fact_type, data)
        if target.get("status") != "available":
            return {}, False
        values = self._features(target)
        if self.analysis_mode == "optimization":
            return {s: v[0] for s, v in values.items()
                    if (s[0] == "call" and ((v[1] >= 3 and v[0] >= 1000) or v[0] >= 16667))
                    or (s[0] == "wait" and v[0] >= 2000)}, target.get("complete", False)
        match = data["matches"].get(key)
        if not match:
            return {}, False
        baseline = self._query("baseline", match["baseline_frame_key"], fact_type, data)
        if baseline.get("status") not in {"available", "empty"}:
            return {}, False
        base_values = self._features(baseline)
        return {s: v[0] - base_values.get(s, (0, 0))[0] for s, v in values.items()
                if (s in base_values or baseline.get("complete"))
                and v[0] - base_values.get(s, (0, 0))[0] >= 100}, bool(target.get("complete") and baseline.get("complete"))

    def _verify(self, hypothesis, evidence, data):
        plan = hypothesis["evidence_plan"]
        selected_type = plan["fact_type"]
        discovered = Counter()
        for key in plan["representative_frame_keys"]:
            if selected_type:
                values, _ = self._measure(key, selected_type, data)
                discovered.update(values)
        if not discovered and selected_type and self.trace_provider:
            selected_type = "frame_wakeup_tree" if selected_type == "frame_call_tree" else "frame_call_tree"
            self._trace(self._events, "hypothesis_revision", "调整探查方向",
                        "首轮未形成可区分证据，补查另一类事实。", next_step="检查代表帧调用或等待关系")
            for key in plan["representative_frame_keys"][:1]:
                values, _ = self._measure(key, selected_type, data)
                discovered.update(values)
        signature = max(discovered, key=discovered.get) if discovered else None
        # Once a concrete feature is found, inspect the complete case, including
        # normal frames. Budget exhaustion stays explicitly unverified.
        keys = list(dict.fromkeys(hypothesis["impact_candidate_frame_keys"]))
        if signature:
            initial_keys = set(keys)
            keys.extend(k for k in data["target_by_key"] if k not in initial_keys)
        confirmed, negative, unknown = [], [], []
        measurements = []
        if signature:
            self._trace(self._events, "impact_verification", "逐帧验证特征",
                        "对%d个候选帧检查同一特征，预算剩余%d次查询。" % (len(keys), self.max_trace_queries-self._query_count),
                        next_step="记录命中、未命中和未检查帧")
        for key in keys:
            if not signature:
                unknown.append(key)
                continue
            values, complete = self._measure(key, selected_type, data)
            if signature in values:
                confirmed.append(key)
                measurements.append({"frame_key": key, "value_us": values[signature]})
            elif complete:
                negative.append(key)
            else:
                unknown.append(key)
        # Confirmation refers to the observed feature, not proof of an avoidable cost.
        status = "confirmed" if confirmed and self.analysis_mode == "difference" else "suspected"
        if not confirmed:
            status = "rejected" if negative and not unknown else "needs_review"
        scope = dict(data["scope"])
        text = " → ".join(signature[2]) if signature and signature[0] == "call" else (
            "%s等待%s" % (signature[1], signature[2]) if signature else "")
        detail = ("逐对验证%s：%d帧命中" if self.analysis_mode == "difference" else
                  "检查%s：%d帧存在重复调用或较长等待") % (text, len(confirmed)) if signature else "尚未提取到能解释该现象的具体调用或依赖特征"
        if signature and signature[0] == "call":
            action = "检查%s在同一帧内的各次调用是否使用相同输入、是否产生可复用结果；若确认为重复计算，在该调用入口合并重复请求或复用结果，并保留输入变化时重新计算。" % text
        elif signature:
            action = "检查%s提交给%s的具体任务及返回值使用位置；确定哪些准备工作必须在提交帧前完成，再评估提前准备或复用结果，验证异步化是否改变结果可见时序。" % (signature[1], signature[2])
        elif hypothesis["kind"] == "lifecycle_shape_change":
            action = self._action(hypothesis, None, "suspected")
        else:
            action = "检查该操作列出的代表帧；当前取证尚不能定位责任函数，建议先核实匹配和数据来源。"
        return {
            "issue_case_id": _stable_id("case", [self.analysis_mode, scope, hypothesis["hypothesis_id"]]),
            "hypothesis_id": hypothesis["hypothesis_id"], "scope": scope,
            "title": (text + ("耗时增加" if self.analysis_mode == "difference" else "存在优化机会")) if signature else hypothesis["statement"].split("：", 1)[0], "status": status,
            "what": hypothesis["statement"], "why": detail + "；未检查/无法判断%d帧。" % len(unknown),
            "action": action, "causal_claim": False, "priority_score": hypothesis["score"],
            "evidence": {"representative_frame_keys": plan["representative_frame_keys"],
                         "discriminating_fact": {"signature": signature, "summary": detail} if signature else None,
                         "measurements": measurements, "fact_type": selected_type,
                         "measurement_basis": "paired_delta" if self.analysis_mode == "difference" else "target_duration"},
            "impact": {"affected_jank_frames": len(set(confirmed) & data["target_jank_keys"]),
                       "affected_frame_keys": confirmed, "affected_trials": len({str(data["target_by_key"][k]["test_scene_trial_id"]) for k in confirmed}),
                       "trial_ids": sorted({str(data["target_by_key"][k]["test_scene_trial_id"]) for k in confirmed}),
                       "exact": bool(signature) and not unknown, "basis": "verified_trace_signature_in_candidate_scope",
                       "candidate_frame_count": len(keys), "verified_frame_count": len(confirmed),
                       "negative_frame_count": len(negative), "unknown_frame_count": len(unknown),
                       "unknown_jank_frames": len(set(unknown) & data["target_jank_keys"]),
                       "unknown_frame_keys": unknown, "negative_frame_keys": negative,
                       "scope_note": "完整用例逐帧核查；达到查询预算后的帧列为未检查" if signature else "尚未确定具体特征，仅列轻扫候选"},
        }


def merge_active_results(results):
    cases, histories, traces = [], [], []
    frame_scopes = {}
    totals = Counter()
    for result in results:
        cases.extend(result.get("issue_cases", []))
        histories.extend(result.get("history_observations", []))
        traces.extend(result.get("analysis_trace", []))
        frame_scopes.update(result.get("frame_scope_index", {}))
        for k, v in result.get("summary", {}).items():
            if isinstance(v, int) and not isinstance(v, bool):
                totals[k] += v
    totals["issue_case_count"] = len(cases)
    return {"schema_version": "active_diagnosis_batch/0.1", "mode": "active",
            "issue_cases": cases, "history_observations": histories,
            "analysis_trace": traces, "summary": dict(totals),
            "frame_scope_index": frame_scopes,
            "diagnostics": {"batches": [r.get("diagnostics", {}) for r in results]}}
