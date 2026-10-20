"""U01-owned static design inventory/audit; never imports or runs a Trace backend.

Run with repository runtime Python. --freeze writes this task's coverage JSON;
default checks the frozen design against current source and writes its receipt.
This is metadata auditing, not a second mechanism implementation or native oracle.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
MATRIX = HERE / "A10-U01-coverage.json"
RECEIPT = HERE / "A10-U01-check.json"
K01 = "src/perfsage/knowledge/knowledge_coverage_matrix.json"
MAPPING = "docs/architecture-v1/optimization-conclusion-mapping.md"
CONTRACT = HERE / "A10-U01-analysis-contract.md"


@lru_cache(maxsize=256)
def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def digest(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def reference(path, token):
    lines = read(path).splitlines()
    found = [i + 1 for i, line in enumerate(lines) if token in line]
    if not found:
        raise ValueError(f"missing source anchor: {path}::{token}")
    return {"path": path, "anchor": token, "line_at_freeze": found[0]}


def declarations():
    """Independent source sets; reject source additions absent from design rows."""
    projection = read("native/unit_verdict_projection.cpp")
    supplement = read("native/unit_supplementary_explanations.cpp")
    primary = projection.split("kMechanisms{{", 1)[1].split("}};", 1)[0]
    rules = supplement.split("const Rule rules[] = {", 1)[1].split("\n};", 1)[0]
    definitions = supplement.split("static const Definition definitions[]={", 1)[1].split("\n  };", 1)[0]
    work = supplement.split("const std::vector<WorkRule> work_rules = {", 1)[1].split("\n};", 1)[0]
    return {
        "core": re.findall(r'"([a-z][a-z0-9_]*)"', primary),
        "rule": re.findall(r'\{\s*"([a-z][a-z0-9_]*)"', rules),
        "aosp_definition": re.findall(r'\{W::\w+,"([a-z][a-z0-9_]*)"', definitions),
        "work_rule": re.findall(r'\{\s*"([a-z][a-z0-9_]*)"', work),
    }


def profiles():
    # Contract assertions only. No classifier evaluates facts using this table.
    definitions = [
        ("work_cpu", ["closed synchronous source call", "measured Running intersections", "coverage"],
         ["source generation", "physical execution", "thread incarnation", "source_call", "target/content generation when reused"],
         "work -> proven required result/consumer; call containment alone is not async dependency",
         "same name or repeated count with different input is necessary work", "inspect_work_calls"),
        ("scheduler", ["Runnable spans", "allowed CPU/priority domain", "frequency or IRQ where claimed"],
         ["thread incarnation", "CPU", "scheduler namespace", "same execution/clock"],
         "resource constraint -> delayed ready task; co-running thread is only a candidate",
         "idle CPU outside allowed affinity; short burst; low frequency without causal evidence", "inspect_scheduler"),
        ("dependency", ["wait spans", "synchronous transaction/object", "completion/reply", "upstream measured intervals"],
         ["waiter/owner incarnations", "transaction/sync object lifecycle", "same execution/clock"],
         "required predecessor/completion -> waiting consumer; investigation walks incoming edges",
         "waker in IRQ or unrelated notification is not lock owner", "inspect_dependency"),
        ("binder", ["synchronous flags", "request/receive/reply endpoints", "service work and exact wait"],
         ["transaction in process lifecycle", "client/server incarnation", "reply identity"],
         "service result/reply -> blocked requester",
         "oneway transaction or same transaction number after lifecycle reuse", "inspect_lifecycle"),
        ("ffrt", ["submit/ready/run/wait/terminal when observed", "typed dependency"],
         ["process incarnation", "task/gid generation", "wait kind", "consumer task"],
         "required task terminal -> consumer wait completion",
         "same gid on another process or reused task; execution marker does not prove ready queue delay", "inspect_lifecycle"),
        ("io", ["measured IO/wait", "request/file operation", "completion where claimed", "capture coverage"],
         ["request lifecycle", "dev/inode or file incarnation", "fd generation", "same execution/thread"],
         "required request completion -> consumer; interval overlap alone is association",
         "D state or minor fault alone does not prove disk IO, file ownership or bytes", "inspect_io_access"),
        ("network", ["stage-specific Running/wait", "request/connection endpoints", "bytes if claimed"],
         ["request/connection generation", "process incarnation", "response/result consumer"],
         "required network result -> local consumer; local CPU separate from remote wait",
         "DNS/TLS marker or socket read cannot identify remote slow function", "inspect_work_calls"),
        ("runtime", ["GC execution/pause/complete witness", "target intersection", "allocation when claimed"],
         ["runtime/process incarnation", "GC cycle or allocation lifetime", "target thread"],
         "required runtime completion -> stopped target; concurrent work only if dependency established",
         "concurrent GC CPU is not application STW pause", "inspect_lifecycle"),
        ("buffer", ["producer wait", "queue acquire/release", "same generation", "source/target fence where required"],
         ["queue incarnation", "buffer generation/sequence", "consumer", "display/output if presentation"],
         "same-queue required release -> blocked producer; buffer production -> real consumer",
         "nearby release of another queue; fence wait exit with timeout; release is not presentation", "inspect_buffer_release"),
        ("stage", ["version-applicable public marker", "measured state spans", "linked specific subwork"],
         ["source_call", "frame/task/transaction identity", "thread/process incarnation"],
         "specific required work -> consumer, stage is measurement context only",
         "stage name or task count is not specific cause or ready action", "read_scope_measurement"),
        ("content", ["submission", "target requirement", "consumer/output", "successful visible endpoint if claimed"],
         ["target/content generation", "queue/buffer generation", "layer/display/output", "clock mapping"],
         "target production -> consumption -> successful visible presentation",
         "submission/last log/window end or unrelated displayed layer is not visible feedback", "inspect_target_presentation"),
        ("unknown", ["retained original observation", "explicit missing fact/edge or constraint"],
         ["frozen observation", "source/side/execution"],
         "no proven causal edge; retain original unknown or exclusion",
         "closest function or largest CPU cannot fill unknown", "request_missing_adapter"),
        ("alias", ["actual inner state_hypothesis", "original source id and details"],
         ["original observation/work/object identity", "source/side/execution"],
         "use actual inner mechanism and its direction, never infer from suffix",
         "hash/name/prefix is not a new mechanism or duplicate impact", "read_scope_measurement"),
    ]
    return {key: {"facts": facts, "identity": identity, "direction": direction,
                  "counterexample": counter, "query_action": action}
            for key, facts, identity, direction, counter, action in definitions}


def select_profile(identity, stages):
    if "<" in identity or identity in {"runtime_gc_pause", "shader_compilation", "android_monitor_wait"}:
        return "alias"
    if identity in {"unknown", "excluded_by_constraint"}:
        return "unknown"
    if identity in stages:
        return "stage"
    if any(word in identity for word in ("content_", "submitted", "not_drawn", "window_presentation")):
        return "content"
    if identity.startswith("network_"):
        return "network"
    if identity in {"binder_wait", "harmony_ipc_wait"}:
        return "binder"
    if "ffrt" in identity:
        return "ffrt"
    if "buffer" in identity or identity in {"graphics_readback_wait", "graphics_readback_fence_wait", "gpu_completion_wait"}:
        return "buffer"
    if any(word in identity for word in ("lock", "monitor", "synchronous_wait", "sleep_dependency")):
        return "dependency"
    if identity.startswith(("cpu_", "priority_", "frequency_", "interrupt_")):
        return "scheduler"
    if identity in {"io_blocking", "memory_page_fault", "memory_reclaim", "memory_direct_reclaim", "storage_sync"}:
        return "io"
    if identity.startswith(("gc_", "runtime_")):
        return "runtime"
    return "work_cpu"


def freeze():
    knowledge = json.loads(read(K01))
    pool = json.loads(read("src/perfsage/knowledge/research_pool_index.json"))
    pool_topics = {t["id"]: t for t in pool["topics"]}
    declared = declarations()
    native_files = list((ROOT / "native").glob("*.cpp")) + list((ROOT / "native").glob("*.h"))
    sources = {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8") for p in native_files}
    stages = {row["id"] for row in knowledge["axes"]["stage_mechanisms"] if row["proposal_role"] == 1}
    mapped = {}
    for line_number, line in enumerate(read(MAPPING).splitlines(), 1):
        if not line.startswith("| `"):
            continue
        cells = [s.strip() for s in line.split("|")[1:-1]]
        ids = re.findall(r'`([^`]+)`', cells[0])
        # These are fields/states/model provenance, explicitly not root IDs.
        if len(ids) != 1 or ids[0] in {"root_cause_scope", "llm_candidate"}:
            continue
        mapped[ids[0]] = {"line": line_number, "required": cells[1],
                          "exclusion": cells[3] if len(cells) >= 5 else cells[-1],
                          "verification": cells[-1]}
    for identity in sorted(set(sum(declared.values(), []))):
        mapped.setdefault(identity, {"required": "Use actual native witness and contract profile, not name-only inference",
                                    "exclusion": "No full responsibility or action claim without identity/coverage",
                                    "verification": "Requires native positive/negative/missing-evidence checks"})
    rows = []
    for identity, mapping in mapped.items():
        token = identity.split("<", 1)[0]
        hits = []
        for path, source in sources.items():
            if token and token in source:
                hits.append(reference(path, token))
        if not hits:
            raise ValueError(f"unanchored design conclusion: {identity}")
        families = [name for name, ids in declared.items() if identity in ids]
        kind = "stage_observation_only" if identity in stages else "alias_or_dynamic" if "<" in identity or identity in {"runtime_gc_pause", "shader_compilation"} else "existing_producer_conditional"
        profile = select_profile(identity, stages)
        if profile == "content":
            kind = "content_observation_or_unresolved_classification"
        if profile == "unknown":
            kind = "unresolved_or_constraint_exit"
        scopes = {"ordinary_frame": kind, "fence_window": kind,
                  "startup": kind, "operation_response": "unsupported_objective"}
        if profile == "content":
            scopes.update(ordinary_frame="not_a_generic_frame_root",
                          fence_window="content_or_submission_context_conditional",
                          startup="endpoint_context_only_not_generic_cause")
        entries = ["native/unit_verdict_projection.cpp::project_frame"] if "core" in families else [
            "native/unit_business.cpp::project_native_frame_explanations"]
        if profile == "content":
            entries = ["native/unit_content_paths.cpp::ContentPathIndex::observe",
                       "native/unit_scopes.cpp::plan_scopes"]
        if profile == "alias":
            entries = ["native/decision_projection.cpp::perfsage_conclusion_identity",
                       "native/unit_supplementary_explanations.cpp::merge_frame_explanations"]
        topics = [t["id"] for t in knowledge["topics"] if identity in t.get("mechanisms", [])]
        rows.append({"id": identity, "declared_families": families,
                     "contract_profile": profile, "kind": kind,
                     "actual_source_refs": hits, "entry_functions": entries,
                     "source_ref_semantics": "Lexical anchors prove source presence; actual producer family and composition entries are separate, not every mention is an emitter",
                     "platform": "oh_or_guest_host" if identity.startswith(("harmony_", "oh_")) else
                                 "aosp_or_guest_application" if identity.startswith(("android_", "aosp_", "art_", "compose_")) else
                                 "fact_adapter_and_version_conditional",
                     "scope_coverage": scopes,
                     "scope_qualification": "Native producer existence only; actual facts/identity/target admission required. Content classification scopes need separate gates.",
                     "per_mechanism_requirements": mapping["required"],
                     "per_mechanism_counterexample": mapping["exclusion"],
                     "verification_obligation": mapping["verification"],
                     "mapping_ref": {"path": MAPPING, "line_at_freeze": mapping.get("line")},
                     "k01_topics": topics,
                     "research_source_refs": sorted({s for t in topics for s in pool_topics.get(t, {}).get("sources", [])}),
                     "version_gate": {"knowledge": "optimization-knowledge/4-resource-solutions",
                         "public_evidence": "public-mechanisms/9-hitrace-envelope",
                         "device_build": "unknown_until_input_mapping_verified",
                         "rule": "retain_actual_core_build_and_query_semantics; research pin is not commercial-device compatibility"},
                     "production_frequency": None,
                     "verification": "static_source_inspected_not_native_execution_acceptance"})
    # Every gap gets a verified EXISTING seam, not a fabricated missing function.
    seams = {
        "RP01": ("native/unit_supplementary_explanations.cpp", "aosp_work_candidates", "A10/R12"),
        "RP02": ("native/unit_list_solution.cpp", "prepare_list_change", "A10/R12;A05/S01"),
        "RP03": ("native/public_mechanisms.cpp", "perfsage_public_mechanisms", "A10/R12"),
        "RP04": ("native/unit_content_paths.cpp", "reverse_fence", "A10/R12;RS2 buffer owner"),
        "RP05": ("native/unit_supplementary_explanations.cpp", "candidates", "A10/R12;A05/S01"),
        "RP06": ("native/public_mechanisms.cpp", "perfsage_transaction_identities", "A10/R12"),
        "RP07": ("native/unit_buffer_dependencies.cpp", "release_facts", "A10/R12;RS2 buffer owner"),
        "RP08": ("native/unit_content_paths.cpp", "reverse_fence", "A10/R12"),
        "RP09": ("native/unit_scopes.cpp", "auto_startup_scopes", "A11/R13;A05/S01"),
        "RP10": ("native/unit_scopes.cpp", "auto_startup_scopes", "A11/R13"),
        "RP11": ("native/unit_scopes.cpp", "auto_guest_startup_scopes", "A11/R13"),
        "RP12": ("native/unit_scopes.cpp", "aosp_first_frame_endpoint", "A11/R13;A10/R12"),
        "RP13": ("native/unit_clock.cpp", "source_clock_alignment", "A03/M02;A11/R14"),
        "RP14": ("native/unit_frame_matching.cpp", "match_frame_population", "A03/M02"),
        "RP15": ("native/unit_population.cpp", "reduce_receipts", "A04/H02;A01-V05"),
        "RP16": ("native/unit_comparison.cpp", "plan_comparisons", "A03/M03;A04/H02"),
        "RP17": ("native/unit_optimization_advisor.cpp", "optimization_portfolio", "A06/O04;A10/U02"),
        "RP18": ("native/unit_buffer_dependencies.cpp", "investigate", "A06/O05;A10/R12"),
        "RP19": ("native/unit_operations.cpp", "build_operation_inventory", "A11/R14;A06/O06"),
        "RP20": ("native/unit_investigation.cpp", "investigate_scopes", "A10/U02;A06/O06"),
        "RP21": ("native/unit_optimization_evidence.cpp", "resolve_checked", "A05/S01;A05/S03"),
        "RP22": ("native/unit_optimization_advisor.cpp", "optimization_portfolio", "A05/S04;A06/O01"),
        "RP23": ("src/perfsage/evolution/applicability.py", "def matches(", "A17/K02;A09/E04"),
        "RP24": ("src/perfsage/evolution/pipeline.py", "def evaluate(", "A09/E04;A16/E05"),
        "RP25": ("native/unit_verdict_projection.cpp", "project_frame", "A10/R12;A05/S01"),
        "RP26": ("native/unit_lifecycle_facts.cpp", "LifecycleFactsSource::query", "A10/R12;A11/R13"),
        "RP27": ("native/unit_investigation.cpp", "io_access_context", "RS2-2/RS2-4;A10/R12"),
        "RP28": ("native/mechanism_investigation.cpp", "void gc(", "A11/R13;A10/R12"),
        "RP29": ("native/unit_supplementary_explanations.cpp", "aosp_work_candidates", "A10/R12;RS2-3;A05/S01"),
        "RP30": ("native/unit_supplementary_explanations.cpp", "function_work_causes", "A10/R12;A11/R13;A05/S01"),
        "RP31": ("native/unit_verdict_projection.cpp", "project_frame", "A10/R12"),
        "RP32": ("native/unit_operations.cpp", "build_operation_inventory", "A11/R14;A13/C12;A02/N02;A07/P01"),
        "X-STAGE": ("native/public_mechanisms.cpp", "perfsage_public_mechanism_role", "A17/K02"),
        "X-L2-ADAPTER": ("native/unit_optimization_evidence.cpp", "resolve_checked", "A05/S01"),
        "X-KB-ORPHAN": ("src/perfsage/knowledge/coverage_matrix.py", "def validate(", "A17/K02;A01"),
        "X-ASSISTANT-KB": ("src/perfsage/workbench/performance_knowledge.py", "def knowledge_context(", "A13/C11;A17/K02"),
        "X-PATTERN-CATALOG": ("native/unit_optimization_knowledge.cpp", "reviewed_recipes", "A17/K02;A05/S01"),
        "X-FOUNDATION": ("src/perfsage/evolution/cli.py", "def main(", "A17/R00;RP08"),
    }
    topic_map = {t["id"]: t for t in knowledge["topics"]}
    gaps = []
    for gap in knowledge["gaps"]:
        topic = topic_map[gap["topic"]]
        path, token, owner = seams[gap["topic"]]
        owners = owner.split(";")
        if gap["kind"] in {"no_action_recipe", "no_recipe", "no_l2_adapter"} or "no-l2" in gap["id"] or "l2-adapter" in gap["id"]:
            owners = ["A05/S01"] + owners
            if gap["kind"] != "no_action_recipe":
                path, token = "native/unit_optimization_evidence.cpp", "resolve_checked"
        extra_facts = ["guest producer process/queue incarnation/sequence", "host queue/buffer generation",
                       "trusted cross-domain clock and explicit bridge mapping"] if gap["id"] == "GAP.RP08.guest-private-bridge" else []
        gaps.append({**gap, "u01_required_facts": extra_facts,
                     "evidence_requirement": "not_applicable_design_boundary" if gap["kind"] == "design_boundary" else "required",
                     "existing_seam": reference(path, token),
                     "seam_semantics": "Existing consumer boundary, not proof missing adapter/rule is implemented",
                     "implementation_owner": owners[0], "coordination_owners": sorted(set(owners[1:])),
                     "research_owner": topic.get("owner"),
                     "review_owner": topic.get("reviewer"), "u01_disposition": topic.get("u01"),
                     "evidence_refs": topic.get("docs", []) + topic.get("code", []),
                     "native_requirement": "New computation/rule in C++; Python metadata/admission/persistence only",
                     "validation_obligation": "native positive/negative/identity/version/missing-evidence; retain first root and fixed budget",
                     "frequency": None})
    snapshot_paths = sorted({K01, MAPPING, "AGENTS.md", "docs/agent-tasks/sprint-20261018/ledger.json",
                            "docs/agent-tasks/sprint-20261018/g00-design-map.md",
                            "docs/agent-tasks/sprint-20261018/A17-handoff.md",
                            "src/perfsage/knowledge/research_pool_index.json"} |
                           {ref["path"] for row in rows for ref in row["actual_source_refs"]} |
                           {g["existing_seam"]["path"] for g in gaps})
    ledger = json.loads(read("docs/agent-tasks/sprint-20261018/ledger.json"))
    prerequisite_states = {s["id"]: {k: s.get(k) for k in ("state", "claim", "delivery_evidence")}
                           for t in ledger["tasks"] for s in t.get("subtasks", []) if s["id"] in {"G00", "K01"}}
    document = {
        "schema": "u01-analysis-coverage/1", "contract_revision": "u01-analysis-contract/1",
        "owner": "A10", "task_id": "U01", "state": "design_delivery_not_production_acceptance",
        "objectives": ["frame_jank", "startup_delay", "interaction_latency"],
        "prerequisites": {"G00": "handoff_and_receipts_present", "K01": "actual_handoff_present_ledger_stale",
                          "ledger_at_snapshot": prerequisite_states,
                          "initial_observation": "research_pool_index missing from K01 artifacts at first inspection; later validator/tests passed after upstream concurrent update"},
        "source_snapshots": [{"path": p, "sha256": digest(p)} for p in snapshot_paths],
        "research_source_catalog": [{key: source.get(key) for key in ("id", "repository", "pin", "pin_kind", "paths")}
                                    for source in pool["source_catalog"]],
        "declaration_sets": declared, "fact_identity_direction_profiles": profiles(),
        "conclusion_rows": rows, "gap_rows": gaps,
        "k01_selection": {"include": [t["id"] for t in knowledge["topics"] if t["u01"] == "include"],
                          "defer": [t["id"] for t in knowledge["topics"] if t["u01"] == "defer"]},
        "query_actions": ["read_scope_measurement", "inspect_work_calls", "inspect_scheduler",
                          "inspect_dependency", "inspect_lifecycle", "inspect_io_access",
                          "inspect_buffer_release", "inspect_target_presentation", "request_missing_adapter"],
        "local_gap_proposals": [
            {"id": "U01.WORK-COLUMNS", "missing": "WorkEvidenceView typed lifetime/identity columns and producer",
             "seam": reference("native/analysis_unit_contract.h", "struct ScopeEvidence"), "owner": "A10/U02", "merge_owner": "A01", "gate": "U-WORK"},
            {"id": "U01.DEPTH-SUMMARY", "missing": "analysis-depth-summary producer and persistence/readback",
             "seam": reference("native/analysis_unit_contract.h", "struct InvestigationResults"), "owner": "A10/U02", "merge_owner": "A02/N02", "gate": "U-WORK"},
            {"id": "U01.QUERY-ENTITLEMENT", "missing": "No total query entitlement implied by ScopeQueryPort; new branch allowance is zero",
             "seam": reference("native/unit_investigation.cpp", "(void)budget;"), "owner": "A10/U02", "merge_owner": "A00/A01", "gate": "U-WORK"},
            {"id": "U01.STARTUP-BUDGET-MAPPING", "missing": "max_wait_queries_per_startup and max_explanation_queries are distinct; confirm actual effective accounting",
             "seam": reference("native/unit_lifecycle_facts.cpp", "data_->max_queries="), "owner": "A11/R13", "merge_owner": "A01", "gate": "U-WORK"},
        ],
        "internal_limits_design_only": {"work_per_scope": 256, "edges_per_scope": 512,
            "work_per_unit": 8192, "edges_per_unit": 16384, "derived_bytes_per_unit": 8388608,
            "new_string_bytes": 262144, "comparisons_per_unit": 65536,
            "summary_rows_per_shard": 4096, "summary_bytes_per_shard": 1048576,
            "unaligned_new_fact_queries": 0},
        "design_examples": [{"id": f"U01-C{i:02d}", "evidence": f"A10-U01-analysis-contract.md#8-设计验收实例不是执行通过记录",
                             "execution_status": "design_only_not_native_test"} for i in range(1, 12)],
        "common_interface_proposals": {"gate": "U-WORK", "coordination": "A00",
            "producer": "A10/U02", "consumers": ["A01", "A06", "A11", "A02", "A07"],
            "fields": ["analysis.analysis_depth_summary", "analysis.work_evidence_summary"],
            "status": "proposed_pending_consumer_alignment_not_registered"},
        "unchanged_versions": ["native-analysis-unit-request/1", "native-analysis-unit-reduce/1",
            "perfsage-vnext-analysis/1", "repair-proposal/1", "optimization-knowledge/4-resource-solutions",
            "public-mechanisms/9-hitrace-envelope", "native ABI and fact cache unchanged"],
    }
    MATRIX.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return document


def validate(document):
    errors = []
    if document.get("schema") != "u01-analysis-coverage/1":
        errors.append("wrong schema")
    rows = document.get("conclusion_rows", [])
    ids = [r["id"] for r in rows]
    if len(ids) != len(set(ids)):
        errors.append("duplicate conclusion identity")
    for family, expected in declarations().items():
        if document.get("declaration_sets", {}).get(family) != expected:
            errors.append("declaration set drift: " + family)
        for identity in expected:
            if identity not in ids:
                errors.append("missing existing conclusion: " + identity)
    known_profiles = document.get("fact_identity_direction_profiles", {})
    for row in rows:
        if row.get("contract_profile") not in known_profiles:
            errors.append("missing fact/identity/direction profile: " + row["id"])
        if not row.get("per_mechanism_requirements") or not row.get("per_mechanism_counterexample"):
            errors.append("missing mechanism condition/counterexample: " + row["id"])
        if set(row.get("scope_coverage", {})) != {"ordinary_frame", "fence_window", "startup", "operation_response"}:
            errors.append("missing scope: " + row["id"])
        if row.get("scope_coverage", {}).get("operation_response") != "unsupported_objective":
            errors.append("unimplemented response claimed supported: " + row["id"])
        for ref in row.get("actual_source_refs", []):
            if ref["anchor"] not in read(ref["path"]):
                errors.append("missing source token: " + row["id"])
        for entry in row.get("entry_functions", []):
            path, symbol = entry.split("::", 1)
            if symbol not in read(path):
                errors.append("missing actual composition function: " + entry)
    k01 = json.loads(read(K01))
    if {g["id"] for g in document.get("gap_rows", [])} != {g["id"] for g in k01["gaps"]}:
        errors.append("K01 gap identity coverage differs")
    for gap in document.get("gap_rows", []):
        facts_present = bool(gap.get("required_facts") or gap.get("u01_required_facts"))
        boundary = gap.get("kind") == "design_boundary" and gap.get("evidence_requirement") == "not_applicable_design_boundary"
        if not gap.get("implementation_owner") or not (facts_present or boundary) or not gap.get("evidence_refs"):
            errors.append("gap missing implementation owner/facts/evidence: " + gap["id"])
        seam = gap["existing_seam"]
        if seam["anchor"] not in read(seam["path"]):
            errors.append("gap seam absent: " + gap["id"])
    if document.get("internal_limits_design_only", {}).get("unaligned_new_fact_queries") != 0:
        errors.append("unaligned branch must stay disabled")
    if len(document.get("k01_selection", {}).get("include", [])) != 15:
        errors.append("K01 include set changed; do not expand action eligibility")
    if len(document.get("design_examples", [])) != 11:
        errors.append("missing design example")
    for row in document.get("design_examples", []):
        if row["id"] not in CONTRACT.read_text(encoding="utf-8"):
            errors.append("design example absent from prose: " + row["id"])
        if row["execution_status"] != "design_only_not_native_test":
            errors.append("design example falsely marked native acceptance")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--freeze", action="store_true")
    args = parser.parse_args()
    data = freeze() if args.freeze else json.loads(MATRIX.read_text(encoding="utf-8"))
    errors = validate(data)
    negatives = []
    fixtures = [
        ("omit existing root", lambda d: d["conclusion_rows"].pop(0)),
        ("claim response implemented", lambda d: d["conclusion_rows"][0]["scope_coverage"].update(operation_response="supported")),
        ("remove gap owner", lambda d: d["gap_rows"][0].update(implementation_owner=None)),
        ("invent query allowance", lambda d: d["internal_limits_design_only"].update(unaligned_new_fact_queries=1)),
        ("claim design example native tested", lambda d: d["design_examples"][0].update(execution_status="passed")),
        ("remove identity/fact profile", lambda d: d["conclusion_rows"][0].update(contract_profile="missing")),
        ("remove actual gap", lambda d: d["gap_rows"].pop(0)),
    ]
    # Compare to the baseline error set: a negative must introduce a NEW error.
    for name, mutate in fixtures:
        changed = deepcopy(data)
        mutate(changed)
        rejected = bool(set(validate(changed)) - set(errors))
        negatives.append({"case": name, "rejected": rejected})
        if not rejected:
            errors.append("negative fixture not rejected: " + name)
    drift = [{"path": r["path"], "frozen_sha256": r["sha256"], "current_sha256": digest(r["path"])}
             for r in data["source_snapshots"] if digest(r["path"]) != r["sha256"]]
    result = {"schema": "u01-static-design-check/1", "task": "U01", "errors": errors,
              "counts": {"conclusions": len(data["conclusion_rows"]), "gaps": len(data["gap_rows"]),
                         "profiles": len(data["fact_identity_direction_profiles"]),
                         "source_snapshots": len(data["source_snapshots"]), "design_examples": 11},
              "negative_fixtures": negatives, "concurrent_source_drift": drift,
              "coverage_sha256": hashlib.sha256(MATRIX.read_bytes()).hexdigest(),
              "contract_sha256": hashlib.sha256(CONTRACT.read_bytes()).hexdigest(),
              "audit_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "scope": "Static design metadata only; no native build, DLL, Trace, report, publication or production acceptance"}
    RECEIPT.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return bool(errors)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
