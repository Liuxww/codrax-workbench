"""Project verified feature membership onto report scopes without rerunning analysis."""
from collections import defaultdict
from copy import deepcopy
import hashlib
import json


def active_scope_views(result):
    index = result.get("frame_scope_index", {})
    cases = result.get("issue_cases", [])
    operations, apps = [], defaultdict(list)

    def measured_text(case):
        evidence = case.get("evidence", {})
        values = [m["value_us"] / 1000 for m in evidence.get("measurements", []) if "value_us" in m]
        if not values:
            return ""
        label = "相对匹配基线，该特征耗时增加" if evidence.get("measurement_basis") == "paired_delta" else "该特征耗时"
        return "%s %.2f～%.2f ms（仅统计已取证帧）。" % (label, min(values), max(values))

    def project(case, keys, scope):
        value = deepcopy(case)
        impact = value["impact"]
        groups = {name: set(impact.get(name, [])) & keys for name in
                  ("affected_frame_keys", "negative_frame_keys", "unknown_frame_keys")}
        matched, negative, unknown = (groups[n] for n in groups)
        affected_jank = {k for k in matched if index.get(k, {}).get("is_jank")}
        impact.update({k: sorted(v) for k, v in groups.items()})
        impact.update(candidate_frame_count=len(matched | negative | unknown), verified_frame_count=len(matched),
            affected_jank_frames=len(affected_jank), negative_frame_count=len(negative), unknown_frame_count=len(unknown),
            unknown_jank_frames=sum(bool(index.get(k, {}).get("is_jank")) for k in unknown),
            exact=bool(case.get("evidence", {}).get("discriminating_fact")) and not unknown,
            trial_ids=sorted({str(index[k].get("test_scene_trial_id")) for k in matched if k in index}),
            scope_note="当前范围逐帧验证；特征出现不等于已证明它导致丢帧")
        impact["affected_trials"] = len({(index[k].get("app_name"), index[k].get("test_scene_name"),
            str(index[k].get("test_scene_trial_id"))) for k in matched if k in index})
        value["scope"] = scope
        value["issue_case_id"] = case["issue_case_id"] + "-" + hashlib.sha256(json.dumps(scope, sort_keys=True).encode()).hexdigest()[:10]
        value["status"] = case["status"] if matched else "needs_review" if unknown else "rejected"
        value["evidence"]["measurements"] = [m for m in value.get("evidence", {}).get("measurements", []) if m["frame_key"] in keys]
        value["evidence"]["representative_frame_keys"] = [k for k in value.get("evidence", {}).get("representative_frame_keys", []) if k in keys]
        label = scope.get("atom_scene_operation") or scope.get("test_scene_name") or scope.get("app_name")
        value["what"] = "%s：%s" % (label, case["title"])
        value["why"] = "该范围内逐帧核对，%d帧命中特征（其中%d帧丢帧），%d帧未命中，%d帧尚未验证。" % (len(matched), len(affected_jank), len(negative), len(unknown))
        value["why"] += measured_text(value)
        return value

    for case in cases:
        scope = case.get("scope", {})
        apps[scope.get("app_name", "")].append(case)
        grouped = defaultdict(set)
        relevant = set().union(*(set(case.get("impact", {}).get(k, [])) for k in
            ("affected_frame_keys", "negative_frame_keys", "unknown_frame_keys")))
        for key in relevant:
            row = index.get(key)
            if row:
                grouped[(row.get("app_name"), row.get("test_scene_name"), row.get("operation_ordinal"), row.get("atom_scene_operation"))].add(key)
        for parts, keys in grouped.items():
            local = project(case, keys, dict(zip(("app_name", "test_scene_name", "operation_ordinal", "atom_scene_operation"), parts)))
            if local["status"] != "rejected":
                operations.append(local)
    app_views = []
    for app, rows in apps.items():
        features = defaultdict(list)
        for row in rows:
            fact = row.get("evidence", {}).get("discriminating_fact")
            features[json.dumps(fact.get("signature"), sort_keys=True) if fact else row["issue_case_id"]].append(row)
        for group in features.values():
            combined = deepcopy(group[0])
            combined["status"] = next((status for status in ("confirmed", "suspected", "needs_review")
                if any(r.get("status") == status for r in group)), combined["status"])
            for key in ("affected_frame_keys", "negative_frame_keys", "unknown_frame_keys"):
                combined["impact"][key] = sorted({k for r in group for k in r.get("impact", {}).get(key, [])})
            combined["evidence"]["measurements"] = [m for r in group for m in r.get("evidence", {}).get("measurements", [])]
            all_keys = set().union(*(set(combined["impact"].get(k, [])) for k in
                ("affected_frame_keys", "negative_frame_keys", "unknown_frame_keys")))
            view = project(combined, all_keys, {"app_name": app})
            names = sorted({r["scope"]["test_scene_name"] for r in group})
            view["why"] = "涉及用例：%s。%s" % ("、".join(names), view["why"])
            view["test_scenes"] = names
            app_views.append(view)
    order = lambda row: (-row.get("impact", {}).get("affected_jank_frames", 0), row["issue_case_id"])
    case_views = deepcopy(cases)
    for case in case_views:
        case["why"] += measured_text(case)
    return {"application": sorted(app_views, key=order), "test_case": sorted(case_views, key=order),
            "operation": sorted(operations, key=order)}
