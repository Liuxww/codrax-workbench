"""Frozen robust-anomaly/3 semantics through the complete native unit ABI.

Expected inventories are independent of the retired Python planner.  Synthetic
inputs exercise genuine candidate extraction, ranking and budget admission;
successful DLL loading or an empty output cannot satisfy these assertions.
"""
import hashlib
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source


def _trace(path, durations, name="Choreographer#doFrame", tid=100):
    lines = []
    clock = 1_000_000_000
    for ordinal, duration in enumerate(durations):
        start = clock
        end = start + duration
        for stamp, payload in ((start, "B|%d|%s %d" % (tid, name, ordinal)), (end, "E")):
            lines.append("app-%d ( %d) [000] .... %d.%09d: tracing_mark_write: %s\n" %
                         (tid, tid, stamp // 1_000_000_000, stamp % 1_000_000_000, payload))
        clock = end + 1_000_000
    path.write_text("".join(lines), encoding="utf-8")
    return path


def _run(tmp_path, target, baseline=None, budget=2000, mode="external"):
    source_rows = [_source("target", target)]
    if baseline is not None:
        source_rows.append(_source("baseline", baseline, side="baseline"))
    source_rows = [dict(row, sha256=hashlib.sha256(Path(row["path"]).read_bytes()).hexdigest())
                   for row in source_rows]
    config = _config(mode)
    config["budgets"]["max_unlabelled_observations"] = budget
    manifest = dict(run_id="fragment-parity", config=config, sources=source_rows,
                    metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, "fragment-parity", "frozen-fragment-parity",
                       native_unit.implementation_identity())
    request["input_assets"] = [dict(source, cache_directory=str(tmp_path / "facts" / source["source_id"]))
                               for source in source_rows]
    return native_unit.execute(request)["analysis"]


def _business_inventory(analysis):
    return {key: value for key, value in analysis["fragment_inventory"].items() if key != "sources"}


def test_native_fragment_budget_retains_anomaly_and_omission_accounting(tmp_path):
    target = _trace(tmp_path / "target.ftrace", [30_000_000] * 30)
    baseline = _trace(tmp_path / "baseline.ftrace", [1_000_000] * 30)
    analysis = _run(tmp_path, target, baseline, budget=5)
    inventory = _business_inventory(analysis)
    assert inventory == dict(
        status="budget_exhausted", candidate_fragments=60, candidate_sources=2,
        cohorts=[dict(normalized_function="choreographer#doframe {n}", target_count=30,
                      baseline_count=30, reference_count=30, selection_kind="baseline_robust",
                      threshold_ns=1_100_000, target_anomaly_count=30,
                      target_duration_median_ns=30_000_000, baseline_duration_median_ns=1_000_000)],
        planned_fragments=31, materialized_fragments=5, summarized_only_fragments=55,
        normal_fragments_not_planned=29, omitted_planned_fragments=26,
        selected_anomaly_fragments=30, materialized_anomaly_fragments=5,
        omitted_anomaly_fragments=25, materialized_sources=1, omitted_sources=1, budget=5)
    assert analysis["coverage"]["fragment_candidates"] == 60
    assert analysis["coverage"]["budget_omitted_fragments"] == 26
    assert "unlabelled_fragment_materialization_budget_exhausted" in analysis["limitations"]


@pytest.mark.parametrize("budget", [1, 2, 3, 10])
def test_native_mad_uses_full_population_before_budgeting(tmp_path, budget):
    target = _trace(tmp_path / "target.ftrace", [10_000_000] * 4 + [100_000_000])
    baseline = _trace(tmp_path / "baseline.ftrace", [10_000_000] * 5)
    inventory = _business_inventory(_run(tmp_path, target, baseline, budget=budget))
    assert inventory["cohorts"][0]["threshold_ns"] == 11_000_000
    assert inventory["cohorts"][0]["target_anomaly_count"] == 1
    assert inventory["planned_fragments"] == 3
    assert inventory["materialized_fragments"] == min(budget, 3)
    assert inventory["materialized_anomaly_fragments"] == 1
    assert inventory["omitted_anomaly_fragments"] == 0
    assert inventory["status"] == ("budget_exhausted" if budget < 3 else "complete")


def test_native_insufficient_reference_is_not_an_anomaly_or_normal_proof(tmp_path):
    target = _trace(tmp_path / "target.ftrace", [10_000_000, 100_000_000])
    analysis = _run(tmp_path, target)
    inventory = _business_inventory(analysis)
    assert inventory["cohorts"][0]["selection_kind"] == "insufficient_reference"
    assert inventory["cohorts"][0]["threshold_ns"] is None
    assert inventory["selected_anomaly_fragments"] == 0
    assert inventory["materialized_fragments"] == 1
    assert not analysis["population_discovery"]["investigate_observation_ids"]
    assert not analysis["groups"]


def test_native_fallback_is_bounded_and_does_not_invent_jank(tmp_path):
    target = _trace(tmp_path / "target.ftrace", [1_000_000] * 25, name="work")
    analysis = _run(tmp_path, target)
    inventory = _business_inventory(analysis)
    assert inventory["candidate_fragments"] == 20
    assert inventory["materialized_fragments"] == 1
    assert inventory["selected_anomaly_fragments"] == 0
    assert not analysis["metrics"]


def test_configured_detector_does_not_run_unlabelled_planner(tmp_path):
    target = _trace(tmp_path / "target.ftrace", [1_000_000] * 25)
    inventory = _business_inventory(_run(tmp_path, target, mode="frame_duration"))
    assert inventory["status"] == "not_applicable"
    assert inventory["candidate_fragments"] == inventory["materialized_fragments"] == 0
    assert inventory["cohorts"] == []


GROUP_FIXTURES = json.loads((Path(__file__).parent / "fixtures" / "native_parallel" /
                            "population_groups.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", GROUP_FIXTURES, ids=lambda case: case["name"])
def test_global_adaptive_groups_match_frozen_python_oracle(case):
    from copy import deepcopy
    from test_native_parallel_4_population_history import _receipt, _reduce
    findings = deepcopy(case["findings"])
    selected = [row for row in findings if row["selection"]["selected"]]
    hypotheses = [dict(id="hypothesis-%d" % index, mechanism=signature[0],
                       signature_key=json.dumps(signature, separators=(",", ":")),
                       signature=signature, title="synthetic signature",
                       target_supported_observation_ids=[row["observation_id"] for row in selected
                           if any(hypothesis["mechanism"] == signature[0]
                                  for hypothesis in row["hypotheses"])],
                       baseline_supported_observation_ids=[], validation_complete=True)
                  for index, signature in enumerate(case["signatures"])]
    receipt = _receipt("group-unit", "s", [dict(observation_id=row["observation_id"], duration_ns=100)
                                           for row in selected], hypotheses=hypotheses)
    receipt["analysis"]["findings"] = findings
    receipt["analysis"]["optimizations"] = [dict(observation_id=row["observation_id"], recommendation_status="executable")
                                               for row in selected]
    actual = _reduce([receipt], sources=[dict(source_id="s", side="target")])
    for key, expected in case["expected"].items():
        if key=="scope_views":
            # Unit-local query views are not part of the current reduced result.
            # Keep the archived fixture and every remaining business comparison.
            assert key not in actual
            continue
        value=actual[key]
        if key=="groups":
            # Frozen grouping output predates the separate workflow history
            # projection. Compare every original field without regenerating it.
            for group,old in zip(value,expected):
                assert set(group)-set(old)=={"history","history_identity"}
                assert group["history"]["status"]=="not_requested"
                assert group["history"]["selected_runs"]==[]
                assert group["history"]["previous_runs"]==[]
                assert group["history"]["candidates"]==[]
            value=[{name:item for name,item in group.items() if name not in ("history","history_identity")}
                   for group in value]
        if case["name"]=="same_function_different_mechanism" and key=="formal_groups":
            # The unchanged frozen grouping-only projection, with the fixture's
            # given validated signatures, is checked directly by the native
            # native_grouping_oracle_smoke driver. This full reducer has no
            # cross-signature checks: another supported mechanism cannot refute
            # this one or make the missing check complete.
            assert value==[]
        elif case["name"]=="same_function_different_mechanism" and key=="grouping_coverage":
            assert {name:item for name,item in value.items() if name not in ("formally_validated","pending_validation")} == {
                name:item for name,item in expected.items() if name not in ("formally_validated","pending_validation")}
            assert value["formally_validated"]==0 and value["pending_validation"]==2
        else:
            assert value == expected, key
    if case["name"]=="same_function_different_mechanism":
        validation=actual["hypothesis_validation"]
        assert validation["candidate_explained_target_frames"]==2
        assert validation["explained_target_frames"]==0
        assert set(validation["unexplained_target_observation_ids"])=={"a","b"}
        assert all(not row["validation_complete"] and row["target_unassessed_observation_ids"]
                   for row in validation["hypotheses"])
        assert all(row["status"]=="supported" for row in validation["matrix"])
        assert actual["impact_attribution"]["problems"]==[]
    # The complete controller now appends its independently audited report
    # projection; every original finding field and its order remain frozen.
    assert len(actual["findings"]) == len(findings)
    projected = [deepcopy({key: row[key] for key in original})
                 for row, original in zip(actual["findings"], findings)]
    for current, original in zip(projected, findings):
        for hypothesis, prior in zip(current.get("hypotheses", []), original.get("hypotheses", [])):
            if "root_cause_display" not in prior and "root_cause_display" in hypothesis:
                # Display metadata is additive; all frozen decision fields stay exact.
                display = hypothesis.pop("root_cause_display")
                assert display["schema"] == "native-root-cause-display/1"
                assert display["mechanism"] == prior["mechanism"]
                assert display["raw_function_name_preserved"] is True
                assert isinstance(display["title"], str) and display["title"]
    assert projected == findings  # Grouping cannot reorder/replace causes.
    assert all(set(row) - set(original) <= {
        "native_frame_explanations", "native_frame_explanation_audit", "constraints", "supplementary_policy",
        "native_frame_explanation_evidence", "native_optimization_audit", "native_optimization_proposals",
        "dependency_supply_evidence"}
        for row, original in zip(actual["findings"], findings))
    assert all(row.get("dependency_supply_evidence",[])==[] for row in actual["findings"])
    assert all(isinstance(row.get("native_frame_explanations", []), list)
               for row in actual["findings"])
    assert all(isinstance(row["native_optimization_audit"], dict)
               and isinstance(row["native_optimization_proposals"], list)
               for row in actual["findings"])
    for finding in actual["findings"]:
        evidence=finding.get("native_frame_explanation_evidence", [])
        assert isinstance(evidence,list)
        assert all(row["status"]=="insufficient" and row["impact_admission"] in
                   ("below_threshold","not_quantified") for row in evidence)
    affected = {member for group in actual["groups"]
                if group["validation"]["counterexample_observations"] for member in group["members"]}
    assert all(row["recommendation_status"] == "evidence_only" for row in actual["optimizations"]
               if row["observation_id"] in affected)


def _catalog_ref(path, sources, rows):
    value = dict(analysis=dict(fragment_candidates=dict(schema="native-fragment-candidates/1",
                  source_identities=sources, rows=rows, thread_signals=[])))
    data = json.dumps(value, separators=(",", ":")).encode()
    path.write_bytes(data)
    return dict(path=str(path), bytes=len(data), sha256=hashlib.sha256(data).hexdigest())


def _candidate(source, side, row_id, duration):
    return dict(source_id=source, side=side, thread_id=100, row_id=row_id, key="100:%d" % row_id,
                name="Choreographer#doFrame 1", duration_ns=duration)


def _plan(tmp_path, refs, budget=2000):
    return native_unit.plan_fragments(dict(schema="native-fragment-plan-request/1", catalog_refs=refs,
        budgets=dict(max_unlabelled_observations=budget), work_directory=str(tmp_path / "sort-work")))


def test_disk_planner_exact_median_and_mad_use_only_baseline_reference(tmp_path):
    sources = [dict(source_id="t", side="target"), dict(source_id="b", side="baseline")]
    rows = [_candidate("t", "target", i, value) for i, value in enumerate([15_000_000, 16_000_000])]
    rows += [_candidate("b", "baseline", i, value) for i, value in enumerate([10_000_000, 12_000_000])]
    plan = _plan(tmp_path, [_catalog_ref(tmp_path / "catalog.json", sources, rows)])
    assert plan["inventory"]["cohorts"] == [dict(normalized_function="choreographer#doframe {n}",
        target_count=2, baseline_count=2, reference_count=2, selection_kind="baseline_robust",
        threshold_ns=15_447_800, target_anomaly_count=1,
        target_duration_median_ns=15_500_000, baseline_duration_median_ns=11_000_000)]
    assert plan["by_source"]["t"]["100:1"]["selected"] is True
    assert plan["by_source"]["t"]["100:0"]["selected"] is False
    assert plan["inventory"]["materialized_fragments"] == 3
    assert list((tmp_path / "sort-work").iterdir()) == []


def test_disk_planner_merges_sort_runs_and_applies_one_global_budget(tmp_path):
    sources = [dict(source_id="t", side="target"), dict(source_id="b", side="baseline")]
    rows = [_candidate("t", "target", i, 10_000_000) for i in range(70_000)]
    rows += [_candidate("t", "target", i, 100_000_000) for i in (70_000, 70_001)]
    rows += [_candidate("b", "baseline", i, 10_000_000) for i in range(30)]
    plan = _plan(tmp_path, [_catalog_ref(tmp_path / "catalog.json", sources, rows)], budget=3)
    inventory = plan["inventory"]
    assert inventory["candidate_fragments"] == 70_032
    assert inventory["planned_fragments"] == 4
    assert inventory["materialized_fragments"] == 3
    assert inventory["omitted_planned_fragments"] == 1
    assert inventory["selected_anomaly_fragments"] == inventory["materialized_anomaly_fragments"] == 2
    assert inventory["cohorts"][0]["threshold_ns"] == 11_000_000
    assert set(plan["by_source"]["t"]) == {"100:70000", "100:70001"}
    # Equal priority/duration/pressure is broken by source ID, so b precedes t.
    assert set(plan["by_source"]["b"]) == {"100:0"}
    assert plan["planning_resources"] == dict(sort_buffer_records=65_536, merge_fan_in=32,
                                               retained_selections=3, trace_facts_retained=0)
    assert list((tmp_path / "sort-work").iterdir()) == []


def test_disk_planner_rejects_candidate_outside_catalogue_source_lineage(tmp_path):
    ref = _catalog_ref(tmp_path / "bad.json", [dict(source_id="t", side="target")],
                       [_candidate("other", "target", 0, 1_000_000)])
    with pytest.raises(native_unit.NativeUnitRejected, match="identity"):
        _plan(tmp_path, [ref])
    assert list((tmp_path / "sort-work").iterdir()) == []


def test_two_phase_global_selection_equals_single_unit_without_retaining_all_facts(tmp_path):
    sources = []
    for source_id, side, durations in (("t1", "target", [10_000_000] * 4 + [100_000_000]),
                                       ("t2", "target", [10_000_000] * 4 + [90_000_000]),
                                       ("b1", "baseline", [10_000_000] * 5),
                                       ("b2", "baseline", [10_000_000] * 5)):
        path = _trace(tmp_path / (source_id + ".ftrace"), durations)
        sources.append(dict(_source(source_id, path, side=side), sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    config = _config("external")
    config["budgets"]["max_unlabelled_observations"] = 4
    full_manifest = dict(run_id="two-phase", config=config, sources=sources,
                         metrics=[], local_scopes=[], comparison_context={})
    def request_for(source_rows, suffix):
        manifest = dict(full_manifest, sources=source_rows)
        request = _request(manifest, "two-phase-" + suffix, "two-phase", native_unit.implementation_identity())
        request["input_assets"] = [dict(source, cache_directory=str(tmp_path / "facts" / source["source_id"]))
                                   for source in source_rows]
        return request
    direct = native_unit.execute(request_for(sources, "single"))["analysis"]
    inventories = []
    refs = []
    for source in sources:
        request = request_for([source], source["source_id"] + "-inventory")
        request["planning_mode"] = "fragment_inventory"
        outcome = native_unit.execute(request)
        assert not outcome["analysis"].get("findings")
        data = json.dumps(outcome, separators=(",", ":")).encode()
        path = tmp_path / (source["source_id"] + "-inventory.json")
        path.write_bytes(data)
        refs.append(dict(path=str(path), sha256=hashlib.sha256(data).hexdigest(), bytes=len(data)))
        inventories.append(outcome)
    plan = _plan(tmp_path, refs, budget=4)
    assert plan["inventory"] == _business_inventory(direct)
    outcomes = []
    for source, inventory in zip(sources, inventories):
        request = request_for([source], source["source_id"] + "-analysis")
        request["manifest"]["fragment_plan"] = plan
        request["continuation"] = dict(previous=dict(assets=inventory["continuation"]["assets"]))
        request["input_assets"] = inventory["continuation"]["assets"]
        outcome = native_unit.execute(request)
        assert outcome["analysis"]["fragment_inventory"]["sources"][0]["source_diagnostics"]["recovery_status"] == "reused"
        outcomes.append(outcome)
    references = [dict(outcome["receipt"], analysis=outcome["analysis"]) for outcome in outcomes]
    reduced = native_unit.reduce(dict(schema="native-analysis-unit-reduce/1", receipts=references,
        frozen_input=dict(kind="trace", analysis_fingerprint="two-phase", implementation={},
                          manifest=dict(full_manifest, fragment_plan=plan), excluded_sources=[])))
    inventory = {key: value for key, value in reduced["fragment_inventory"].items()
                 if key not in ("sources", "global_plan_identity")}
    assert inventory == _business_inventory(direct)
    assert reduced["coverage"]["materialized_fragments"] == 4
    assert len(reduced["fragment_inventory"]["sources"]) == 4
    def selections(analysis):
        return {row["observation_id"]: row["scope_identity"]["observation"]["selection_hint"]
                for row in analysis["findings"]}
    assert selections(reduced) == selections(direct)
    wrong = request_for([dict(sources[0], side="baseline")], "bad-source")
    wrong["manifest"]["fragment_plan"] = plan
    with pytest.raises(native_unit.NativeUnitRejected, match="source|identity"):
        native_unit.execute(wrong)



def test_normal_controls_include_non_draw_frame_like_spans_and_uniform_sampling(tmp_path):
    from perfsage.vnext.contracts import stable_id
    path = _trace(tmp_path / "controls.ftrace", [100_000_000])
    lines = path.read_text(encoding="utf-8")
    for index in range(6):
        start = 2_000_000_000 + index * 10_000_000
        for stamp, payload in ((start, "B|100|measure %d" % index), (start + 1_000_000, "E")):
            lines += "app-100 (100) [000] .... %d.%09d: tracing_mark_write: %s\n" % (stamp // 1_000_000_000, stamp % 1_000_000_000, payload)
    lines = lines.replace("app-100", "com.example.app-100")
    lines = ("com.example.app-100 (100) [000] .... 0.900000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120\n" + lines +
             "com.example.app-100 (100) [000] .... 3.000000000: sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n")
    path.write_text(lines, encoding="utf-8")
    source = dict(_source("target", path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config("external")
    config["frame_platform"] = "aosp"
    config["iterative_analysis"]["max_normal_control_frames_per_source"] = 5
    metric = dict(metric_id="jank", record_id="jank", source_id="target", side="target",
                  metric_kind="jank", metric_definition_id="frame_duration", definition_revision="1",
                  threshold_ns=33_333_334, count=1, is_anomalous=True,
                  scope=dict(test_case_name="control-case"),
                  locations=[dict(trace_id="target", thread_id=100, start=1_000_000_000,
                                  end=1_100_000_000, unit="ns")])
    manifest = dict(run_id="controls", config=config, sources=[source], metrics=[metric],
                    local_scopes=[dict(source_id="target", side="target", test_case_name="control-case",
                                       start_us=0, end_us=4_000_000, time_domain="trace")], comparison_context={})
    request = _request(manifest, "controls", "controls", native_unit.implementation_identity())
    request["input_assets"] = [dict(source, cache_directory=str(tmp_path / "facts"))]
    analysis = native_unit.execute(request)["analysis"]
    controls = analysis["deep_investigation_plan"]["normal_control_observations"]
    positions = [0, 1, 2, 4, 5]  # round(2.5) is half-even, as in the old planner.
    assert [row["start_ns"] for row in controls] == [2_000_000_000 + i * 10_000_000 for i in positions]
    assert [row["observation_id"] for row in controls] == [stable_id("normal-frame-control", ["target", 100, i + 1, 2_000_000_000 + i * 10_000_000, 2_001_000_000 + i * 10_000_000]) for i in positions]
    assert all(row["control_status"] == "normal_verified" and not row["selection"]["selected"] for row in controls)
    assert analysis["coverage"]["normal_control_observations"] == 5


def _matched_reference_outcome(tmp_path):
    from test_native_frame_matching_parity import _trace as frame_trace, _native
    target = tmp_path / "target.ftrace"
    baseline = tmp_path / "baseline.ftrace"
    frame_trace(target, [(41, 1., .08, ("ShaderCompile",))], marker_duration=.06)
    frame_trace(baseline, [(901, 1., .01, ("ShaderCompile",))])
    return _native(tmp_path, target, baseline, raw=True)


def test_matched_baseline_reference_is_deeply_measured_and_validated_separately(tmp_path):
    outcome = _matched_reference_outcome(tmp_path)
    analysis = outcome["analysis"]
    matched = analysis["comparison_contract"]["frame_matching"]["rows"]
    assert len(matched) == 1 and matched[0]["status"] == "baseline_normal"
    reference_id = matched[0]["baseline_observation_id"]
    assert reference_id in analysis["deep_investigation_plan"]["representative_fact_ids"]
    views = [row for row in analysis["scope_views"] if row.get("observation_id") == reference_id]
    assert len(views) == 1 and views[0]["metric_kind"] == "jank_reference"
    assert views[0]["analysis_depth"] == "deep" and views[0]["selected"] is False
    assert views[0]["query_profile"] == "all"
    assert analysis["coverage"]["baseline_reference_observations"] == 1
    assert analysis["hypothesis_validation"]["hypotheses"]
    checks = [row for row in analysis["hypothesis_validation"]["matrix"] if row.get("observation_id") == reference_id]
    assert checks and all(row["role"] == "baseline_reference" for row in checks)
    assert all(row["status"] != "refuted" or row["reason"] == "complete_signature_check" for row in checks)


def test_population_receipt_preserves_fields_before_business_projection(tmp_path):
    outcome = _matched_reference_outcome(tmp_path)
    analysis = outcome["analysis"]
    payload = outcome["receipt"]["payload"]
    validation = payload["hypothesis_validation"]
    assert validation == analysis["hypothesis_validation"]
    assert payload["normal_control_matrix"] == validation["normal_control_matrix"]
    assert payload["scope_views"] == analysis["scope_views"]
    assert payload["deep_investigation_plan"]["rounds"] == analysis["deep_investigation_plan"]["rounds"]
    assert outcome["continuation"]["population"]["unexplained_target_observation_ids"] == validation["unexplained_target_observation_ids"]
    # Reduction needs the original rows even after the public projection builds its owner map.
    assignments = payload["impact_attribution"]["primary_assignment"]
    assert isinstance(assignments, list)
    assert analysis["impact_attribution"]["primary_assignment"] == {
        row["observation_id"]: row["hypothesis_id"] for row in assignments
    }


def test_whole_trace_without_business_scope_does_not_expand_normal_controls(tmp_path):
    from test_native_parallel_1_sources_scopes import FACT_TRACE, _execute
    outcome = _execute(tmp_path, [_source("target", FACT_TRACE)], mode="frame_duration")
    analysis = outcome["analysis"]
    assert analysis["deep_investigation_plan"]["normal_control_observations"] == []
    assert analysis["coverage"]["normal_control_observations"] == 0
    assert not any(row.get("analysis_purpose") == "normal_control" for row in analysis["findings"])


def test_continuation_audit_counts_only_native_selected_graphs(monkeypatch):
    from perfsage.vnext import run_continuation
    saved={"analysis":{"findings":[
        {"observation_id":"a","result":{"wakeup_source_graph":{"nodes":[{},{}],"frontier":[{}]}}},
        {"observation_id":"b","result":{"wakeup_source_graph":{"nodes":[{}],"frontier":[]}}}]}}
    monkeypatch.setattr(run_continuation,"_load_outcome",lambda reference:saved)
    refs=[{"continuation_observation_ids":["a","b"]}]
    assert run_continuation._continuation_node_counts(refs,["a"]) == {"a":{"nodes":2,"frontier":1}}
    assert run_continuation._continuation_node_counts(refs,[]) == {
        "a":{"nodes":2,"frontier":1},"b":{"nodes":1,"frontier":0}}


def test_complete_fact_bundle_does_not_upgrade_shallow_or_unknown_investigation():
    from test_native_parallel_4_population_history import _receipt, _reduce
    receipt=_receipt("depth-unit","s",[
        {"observation_id":"root","duration_ns":100},
        {"observation_id":"control","duration_ns":100},
        {"observation_id":"unavailable","duration_ns":100}])
    views=receipt["payload"]["scope_views"]
    for view,depth in zip(views,["deep","shallow",None]):
        view["analysis_depth"]=depth
        view["query_profile"]="all"
    views[1]["metric_kind"]="jank_control"
    views[1]["role"]="normal_control"
    views[2]["measurement_status"]="unavailable"
    result=_reduce([receipt],sources=[dict(source_id="s",side="target")])
    assert result["coverage"]["deep_observations"]==1
    assert result["coverage"]["shallow_only_observations"]==2
    assert result["coverage"]["normal_control_observations"]==1
