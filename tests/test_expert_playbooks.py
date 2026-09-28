import json
import re
import unittest
from pathlib import Path

from jsonschema import validate

from perfsage.expert_playbooks import evaluate_expert_playbook, load_expert_playbooks
from perfsage.category_taxonomy import category_lineage, relation_for
from perfsage.config import Settings
from perfsage.model import MockModelClient
from perfsage.solution_mining import SolutionMiningWorkflow
from perfsage.solution_mining import _expert_decision_error
from perfsage.solution_mining import _deterministic_code_details
from perfsage.frame_data import CauseAggregate


def context(**blocker):
    return {"top_blocking_thread": {"thread_name": "worker", "cost": 9.0, **blocker}}


class ExpertPlaybookTest(unittest.TestCase):
    def test_playbook_separates_guardrails_from_actions(self):
        decision = evaluate_expert_playbook(
            "shader_compilation", {"scenarios": ["unknown"], "gpu_models": ["GPU-X"]}
        )
        action_text = " ".join(decision["actions"])
        self.assertNotIn("不得指定虚构Shader文件", action_text)
        self.assertTrue(decision["generation_guardrails"])

    def test_condition_only_thread_pool_boundary_does_not_become_an_action(self):
        decision = evaluate_expert_playbook(
            "synchronous_binder",
            {"top_blocking_thread": {"runnable_time": 8.0}},
        )
        action_text = " ".join(decision["actions"])
        self.assertNotIn("只有源码和队列事实共同证明", action_text)
        self.assertTrue(any("只有源码和队列事实共同证明" in item for item in decision["generation_guardrails"]))

    def test_decision_exposes_evidence_scored_branch_selection(self):
        decision = evaluate_expert_playbook(
            "priority_inversion",
            context(runnable_time=8, waiting_lock="mm_lock"),
            ["主线程等待worker锁（影响时差8ms）"],
            sources=["codrax_validated"],
        )
        self.assertEqual("pi-lock-owner", decision["branch_id"])
        self.assertGreater(decision["recommendation_match_score"], 0)
        self.assertTrue(decision["recommendation_match_breakdown"])
        self.assertTrue(any(
            item["signal"] == "fact:waiting_lock"
            for item in decision["recommendation_match_breakdown"]
        ))

    def test_bundled_package_matches_schema(self):
        root = Path(__file__).resolve().parents[1]
        schema = json.loads((root / "contracts" / "expert-playbook.schema.json").read_text(encoding="utf-8"))
        payload = json.loads((root / "src" / "perfsage" / "knowledge" / "expert_playbooks.json").read_text(encoding="utf-8"))
        validate(instance=payload, schema=schema)
        relation_schema = json.loads((root / "contracts" / "category-relations.schema.json").read_text(encoding="utf-8"))
        relation_payload = json.loads((root / "src" / "perfsage" / "knowledge" / "category_relations.json").read_text(encoding="utf-8"))
        validate(instance=relation_payload, schema=relation_schema)
        self.assertIn("priority_inversion", load_expert_playbooks())
        self.assertIn("shader_compilation", load_expert_playbooks())
        self.assertIn("gc_long_pause", load_expert_playbooks())
        self.assertIn("jit_compilation", load_expert_playbooks())
        shader_cases = [
            (
                {"scenarios": ["first_scene"], "resource_names": ["vkCreateShaderModule"], "call_stack_functions": ["shaderc_compile_into_spv"]},
                "shader-build-time-spirv",
            ),
            (
                {"scenarios": ["camera"], "resource_names": ["finite_filter_pipeline_set"]},
                "shader-finite-scene-prewarm",
            ),
            (
                {"scenarios": ["draw"], "resource_names": ["effects/blur.frag"]},
                "shader-identified-runtime-variant",
            ),
            ({"scenarios": ["unknown"], "gpu_models": ["GPU-X"]}, "shader-context-limited"),
        ]
        for shader_context, expected in shader_cases:
            with self.subTest(expected=expected):
                self.assertEqual(
                    expected,
                    evaluate_expert_playbook("shader_compilation", shader_context)["branch_id"],
                )
        gc_cases = [
            ({"gc_names": ["GC Explicit"]}, "gc-explicit-request"),
            ({"gc_names": ["suspend all: time to suspend"]}, "gc-suspend-latency"),
            ({"gc_names": ["GC for alloc"]}, "gc-allocation-failure"),
            ({"gc_names": ["Young concurrent copying"]}, "gc-young-churn"),
            ({"gc_names": ["Full GC"]}, "gc-full-or-compaction"),
            ({"gc_names": ["Collector transition"]}, "gc-collector-transition"),
            ({"top_cpu_competitors": [{"thread_name": "HeapTaskDaemon", "cpu_load": 5.0}]}, "gc-heap-task-cpu"),
            ({}, "gc-name-limited"),
        ]
        for gc_context, expected in gc_cases:
            with self.subTest(expected=expected):
                decision = evaluate_expert_playbook("gc_long_pause", gc_context)
                self.assertEqual(expected, decision["branch_id"])
                self.assertTrue(decision["official_sources"])
                self.assertTrue(decision["actions"])
                if expected == "gc-heap-task-cpu":
                    branch_text = json.dumps(decision, ensure_ascii=False)
                    self.assertIn("Stop-The-World", branch_text)
                    self.assertIn("禁止", branch_text)
        jit_cases = [
            ({"process_names": ["system_server"], "scenarios": ["system boot"]}, "jit-system-runtime-profile"),
            ({"scenarios": ["冷启动"]}, "jit-startup-cuj"),
            ({"scenarios": ["列表滑动"]}, "jit-interaction-cuj"),
            ({}, "jit-context-limited"),
        ]
        for jit_context, expected in jit_cases:
            with self.subTest(expected=expected):
                decision = evaluate_expert_playbook("jit_compilation", jit_context)
                self.assertEqual(expected, decision["branch_id"])
                self.assertTrue(decision["official_sources"])
        self.assertEqual(
            "jit-profile-delivery-failure",
            evaluate_expert_playbook(
                "jit_compilation", {}, ["RESULT_CODE_ERROR_NO_PROFILE_EMBEDDED"]
            )["branch_id"],
        )
        cache_decision = evaluate_expert_playbook(
            "jit_compilation", {}, ["JIT code cache collection"]
        )
        self.assertEqual("jit-code-cache-pressure", cache_decision["branch_id"])
        self.assertNotIn("增大code cache", " ".join(cache_decision["actions"]))
        supply_cases = [
            ({"supply_samples": [{"target": 0.42, "baseline": 0.78}]}, "supply-target-below-baseline"),
            ({"supply_samples": [{"target": 0.82, "baseline": 0.78}]}, "supply-target-not-below-baseline"),
            ({"supply_samples": [{"target": 0.42}], "thread_names": ["RenderThread"]}, "supply-target-only-periodic"),
            ({"supply_samples": [{"target": 0.42}]}, "supply-target-only-generic"),
            ({"supply_samples": [{"baseline": 0.78}]}, "supply-baseline-only"),
            ({}, "supply-facts-missing"),
        ]
        for supply_context, expected in supply_cases:
            with self.subTest(expected=expected):
                decision = evaluate_expert_playbook("compute_supply_shortage", supply_context)
                self.assertEqual(expected, decision["branch_id"])
                self.assertEqual(
                    "normalized_running_capacity_big_core_full_equals_1",
                    decision["decision_facts"]["supply_semantics"],
                )
        phase_cases = [
            ("input", "phase-input"),
            ("animation", "phase-animation"),
            ("traversal", "phase-traversal"),
            ("measure", "phase-measure"),
            ("layout", "phase-layout"),
            ("draw", "phase-draw-record"),
            ("syncAndDrawFrame", "phase-render-sync"),
            ("dequeueBuffer", "phase-dequeue-buffer"),
            ("queueBuffer", "phase-queue-buffer"),
            ("GPU completion", "phase-gpu-completion"),
            ("SurfaceFlinger composition", "phase-surfaceflinger-composition"),
            ("vendor_unknown_phase", "phase-unknown"),
        ]
        for phase_name, expected in phase_cases:
            with self.subTest(phase_name=phase_name):
                decision = evaluate_expert_playbook(
                    "phase_high_load", {"phase_names": [phase_name]}
                )
                self.assertEqual(expected, decision["branch_id"])
                self.assertTrue(decision["decision_facts"]["leaf_phase_is_primary_fact"])
        gpu_cases = [
            ({"resource_names": ["release fence"]}, "gpu-fence-dependency"),
            ({"phase_names": ["dequeueBuffer"]}, "gpu-bufferqueue-backpressure"),
            ({"process_names": ["SurfaceFlinger"], "resource_names": ["client composition"]}, "gpu-system-composition"),
            ({"frame_function_names": ["glTexImage2D"]}, "gpu-resource-upload"),
            ({"resource_names": ["saveLayer overdraw"]}, "gpu-fillrate-or-blend"),
            ({"resource_names": ["fragment shader execution"]}, "gpu-shader-execution"),
            ({"gpu_models": ["GPU-X"]}, "gpu-context-limited"),
        ]
        for gpu_context, expected in gpu_cases:
            with self.subTest(expected=expected):
                decision = evaluate_expert_playbook("gpu_long_task", gpu_context)
                self.assertEqual(expected, decision["branch_id"])
                self.assertTrue(decision["official_sources"])
        # Expert playbook knowledge alone is not enough to claim a code edit.
        # A retrieved source must also have a relevant performance signal and
        # a direct/one-hop relationship to a runtime code identity.
        mechanism_only_cases = [
            (
                "compute_supply_shortage",
                {"supply_samples": [{"target": 0.42, "baseline": 0.78}], "thread_names": ["RenderThread"]},
                "reportActualWorkDuration",
            ),
            ("phase_high_load", {"phase_names": ["measure"]}, "MeasureSpec"),
            ("gpu_long_task", {"frame_function_names": ["glTexImage2D"]}, "上下文丢失"),
        ]
        for category, decision_context, _expected_text in mechanism_only_cases:
            candidate = CauseAggregate(
                frame_key="trace::frame",
                root_cause_id="ROOT-" + category,
                cause_rank=1,
                cause_name=category,
                category=category,
                sources=["rule_confirmed"],
                scope_level="frame",
                scope_key="trace::frame",
                affected_frames=1,
                affected_apps=1,
                affected_tests=1,
                affected_atoms=1,
                total_attributed_ms=8.0,
                max_frame_impact_ms=8.0,
                sample_frame_keys=["trace::frame"],
                sample_evidence=[category + " evidence"],
                context_summary=decision_context,
            )
            details = _deterministic_code_details(candidate, {
                "by_cause_ref": [{
                    "frame_key": "trace::frame",
                    "root_cause_id": "ROOT-" + category,
                    "sources": [{
                        "source_id": "source-test",
                        "anchor": "Example.doFrame",
                        "content": "void doFrame() {}",
                        "performance_signals": [],
                    }],
                }]
            })
            self.assertEqual([], details["source_refs"])
            self.assertEqual([], details["code_changes"])
            self.assertTrue(details["missing_code_context"])

    def test_branch_references_descend_to_single_source_file(self):
        decision = evaluate_expert_playbook(
            "shader_compilation",
            {"scenarios": ["camera"], "resource_names": ["finite_filter_pipeline_set"]},
        )
        self.assertEqual("shader-finite-scene-prewarm", decision["branch_id"])
        evidence = decision["aosp_source_evidence"]
        self.assertEqual(1, len(evidence))
        self.assertEqual("hwui_render_submission", evidence[0]["id"])
        self.assertEqual(1, len(evidence[0]["source_files"]))
        self.assertEqual(
            "core/java/android/view/ThreadedRenderer.java",
            evidence[0]["source_files"][0]["path"],
        )
        docs = decision["official_sources"]
        self.assertEqual(1, len(docs))
        self.assertEqual(
            "Android Developers: Vulkan shader compilers on Android",
            docs[0]["title"],
        )

    def test_priority_inversion_selects_each_state_specific_branch(self):
        cases = [
            ({}, (), "pi-no-blocker-facts"),
            (context(runnable_time=8, waiting_lock="mm_lock"), (), "pi-lock-owner"),
            (context(io_time=8, runnable_time=1), (), "pi-io-or-uninterruptible-wait"),
            (context(d_time=8, running_time=1), (), "pi-io-or-uninterruptible-wait"),
            (context(sleep_time=8, runnable_time=1), (), "pi-sleep-or-event-wait"),
            (context(runnable_time=8, caller="binder transact"), (), "pi-runnable-sync-binder"),
            (context(runnable_time=8, running_time=1), (), "pi-runnable-generic"),
            (context(running_time=8, runnable_time=1, mean_supply=0.63), (), "pi-running-supply-split"),
            (context(running_time=0, runnable_time=0), (), "pi-state-unknown"),
        ]
        for value, evidence, expected in cases:
            with self.subTest(expected=expected):
                decision = evaluate_expert_playbook("priority_inversion", value, evidence)
                self.assertEqual(expected, decision["branch_id"])
                self.assertTrue(decision["actions"])
                self.assertTrue(decision["official_sources"])

    def test_playbook_does_not_emit_magic_scheduling_numbers(self):
        playbook = load_expert_playbooks()["priority_inversion"]
        text = json.dumps(playbook, ensure_ascii=False)
        self.assertIsNone(re.search(r"(?:priority|优先级|uclamp)(?:\s|[=:：])*-?\d+", text, re.I))
        self.assertNotIn("绑定到大核", text)

    def test_wakeup_statistics_never_become_directed_dependency(self):
        value = context(runnable_time=8)
        value["wakeup_blocking_threads"] = [{"thread_name": "child", "cost": 4}]
        value["wakeup_relationship_available"] = False
        decision = evaluate_expert_playbook("priority_inversion", value)
        self.assertFalse(decision["decision_facts"]["directed_dependency_available"])

    def test_runnable_branch_never_uses_running_supply(self):
        decision = evaluate_expert_playbook(
            "priority_inversion",
            context(runnable_time=8, running_time=1, mean_supply=0.12),
        )
        self.assertEqual("pi-runnable-generic", decision["branch_id"])
        self.assertFalse(decision["decision_facts"]["mean_supply_applicable"])
        self.assertNotIn("mean_supply", decision["decision_facts"])
        runnable_text = json.dumps(
            {
                "mechanism": decision["mechanism"],
                "actions": decision["actions"],
                "required_action_terms": decision["required_action_terms"],
            },
            ensure_ascii=False,
        )
        self.assertNotIn("供给不足", runnable_text)
        self.assertNotIn("mean_supply", runnable_text)
        running_decision = evaluate_expert_playbook(
            "priority_inversion",
            context(running_time=8, runnable_time=1, mean_supply=0.63),
        )
        self.assertEqual("pi-running-supply-split", running_decision["branch_id"])
        self.assertTrue(running_decision["decision_facts"]["mean_supply_applicable"])
        self.assertEqual(0.63, running_decision["decision_facts"]["mean_supply"])

    def test_cpu_scheduling_delay_expert_decision(self):
        decision = evaluate_expert_playbook(
            "cpu_scheduling_delay",
            {
                "top_cpu_competitors": [
                    {"thread_name": "worker-2", "cpu_load": 3.2, "mean_supply": 0.1},
                    {"thread_name": "worker-1", "cpu_load": 8.4, "mean_supply": 0.9},
                ]
            },
        )
        self.assertEqual("cpu-delay-generic-competition", decision["branch_id"])
        facts = decision["decision_facts"]
        self.assertEqual("worker-1", facts["top_competitor_thread"])
        self.assertEqual(8.4, facts["top_competitor_cpu_load_ms"])
        self.assertEqual("equivalent_big_core_running_time_ms", facts["cpu_load_semantics"])
        self.assertNotIn("mean_supply", json.dumps(facts, ensure_ascii=False))
        cases = [
            ("kswapd0", "cpu-delay-memory-reclaim"),
            ("ShaderCompiler", "cpu-delay-shader-compiler"),
            ("Jit thread pool", "cpu-delay-runtime-compiler"),
            ("Binder:123_2", "cpu-delay-binder-worker"),
        ]
        for thread_name, expected in cases:
            with self.subTest(thread_name=thread_name):
                decision = evaluate_expert_playbook(
                    "cpu_scheduling_delay",
                    {"top_cpu_competitors": [{"thread_name": thread_name, "cpu_load": 6.0}]},
                )
                self.assertEqual(expected, decision["branch_id"])
        missing = evaluate_expert_playbook("cpu_scheduling_delay", {})
        self.assertEqual("cpu-delay-missing-competitors", missing["branch_id"])
        self.assertIn("high_load_threads", " ".join(missing["actions"]))
        candidate = CauseAggregate(
            frame_key="trace-a::frame-1",
            root_cause_id="ROOT-CPU",
            cause_rank=1,
            cause_name="UI线程Runnable过长",
            category="cpu_scheduling_delay",
            sources=["rule_confirmed"],
            scope_level="frame",
            scope_key="trace-a::frame-1",
            affected_frames=1,
            affected_apps=1,
            affected_tests=1,
            affected_atoms=1,
            total_attributed_ms=8.0,
            max_frame_impact_ms=8.0,
            sample_frame_keys=["trace-a::frame-1"],
            sample_evidence=["Runnable 8ms"],
            context_summary={
                "top_cpu_competitors": [
                    {"thread_name": "worker", "cpu_load": 6.0}
                ]
            },
        )
        error = _expert_decision_error(
            {
                "actions": [{"change": "依据mean_supply提高供给"}],
                "code_changes": [],
            },
            candidate,
        )
        self.assertIn("错误使用", error)

    def test_priority_inversion_is_sleep_blocking_specialization(self):
        relation = relation_for("priority_inversion")
        self.assertEqual("sleep_blocking", relation["parent_category"])
        self.assertEqual("most_specific_only", relation["accounting_policy"])
        self.assertTrue(relation["root_cure_precedes_mitigation"])
        self.assertEqual(
            ["sleep_blocking", "priority_inversion"],
            category_lineage("priority_inversion"),
        )

    def test_non_runnable_blocker_marks_specialization_as_unsupported(self):
        decision = evaluate_expert_playbook(
            "priority_inversion", context(io_time=8, runnable_time=1)
        )
        self.assertFalse(decision["decision_facts"]["specialization_supported"])
        self.assertEqual("sleep_blocking", decision["category_lineage"][0])
        self.assertIn("不满足priority_inversion", decision["mechanism"])

    def test_parent_and_child_on_same_frame_select_child_once(self):
        row = {
            "trace_path_id": "trace-a",
            "function_name": "frame-1",
            "app_name": "app",
            "test_scene_name": "scroll",
            "atom_scene_operation": "move",
            "function_cost": 25,
            "matched_status": "未匹配",
            "codrax_cause_1": "主线程等待后台结果",
            "root_cause_id_1": "ROOT-SLEEP",
            "perfsage_category_1": "sleep_blocking",
            "evidence_1": "等待8ms",
            "codrax_impact_ms_1": 8,
            "cause_source_1": "codrax_validated",
            "codrax_cause_2": "后台线程优先级翻转",
            "root_cause_id_2": "ROOT-PI",
            "perfsage_category_2": "priority_inversion",
            "evidence_2": "worker Runnable 7ms",
            "codrax_impact_ms_2": 7,
            "cause_source_2": "codrax_validated",
            "blocking_threads_json_2": json.dumps([
                {"thread_name": "worker", "cost": 7, "runnable_time": 7, "running_time": 0}
            ]),
        }
        result = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        ).run([row], jank_threshold_ms=16.67)
        self.assertEqual(1, len(result["solutions"]))
        solution = result["solutions"][0]
        self.assertEqual("ROOT-PI", solution["primary_root_cause_id"])
        self.assertEqual("priority_inversion", solution["accounting_category"])
        self.assertEqual(["ROOT-SLEEP"], solution["supporting_root_cause_ids"])

    def test_synchronous_binder_is_sleep_specialization_and_aggregates_threads(self):
        relation = relation_for("synchronous_binder")
        self.assertEqual("sleep_blocking", relation["parent_category"])
        decision = evaluate_expert_playbook(
            "synchronous_binder",
            {
                "blocking_threads": [
                    {"thread_name": "binder:1", "cost": 4, "runnable_time": 3, "running_time": 1},
                    {"thread_name": "binder:2", "cost": 6, "runnable_time": 5, "running_time": 1},
                ],
                "wakeup_relationship_available": False,
            },
        )
        self.assertEqual("binder-runnable-set", decision["branch_id"])
        self.assertEqual(2, decision["decision_facts"]["binder_thread_count"])
        self.assertEqual(10.0, decision["decision_facts"]["binder_total_blocked_ms"])
        self.assertEqual(8.0, decision["decision_facts"]["binder_state_total_ms"]["runnable"])
        self.assertTrue(decision["decision_facts"]["benefit_must_use_root_impact_ms"])
        self.assertFalse(decision["decision_facts"]["directed_dependency_available"])

    def test_binder_state_specific_branches(self):
        cases = [
            ({}, "binder-no-thread-facts"),
            ({"blocking_threads": [{"thread_name": "b", "cost": 5, "io_time": 4}]}, "binder-io-or-d"),
            ({"blocking_threads": [{"thread_name": "b", "cost": 5, "running_time": 4}]}, "binder-running-set"),
            ({"blocking_threads": [{"thread_name": "b", "cost": 5, "sleep_time": 4}]}, "binder-sleep-set"),
            ({"blocking_threads": [{"thread_name": "b", "cost": 5}]}, "binder-state-unknown"),
        ]
        for value, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(
                    expected,
                    evaluate_expert_playbook("synchronous_binder", value)["branch_id"],
                )

    def test_sleep_and_binder_on_same_frame_select_binder_once(self):
        row = {
            "trace_path_id": "trace-b",
            "function_name": "frame-2",
            "app_name": "app",
            "test_scene_name": "launch",
            "atom_scene_operation": "open",
            "function_cost": 25,
            "matched_status": "未匹配",
            "codrax_cause_1": "主线程等待后台结果",
            "root_cause_id_1": "ROOT-SLEEP",
            "perfsage_category_1": "sleep_blocking",
            "evidence_1": "等待9ms",
            "codrax_impact_ms_1": 9,
            "cause_source_1": "codrax_validated",
            "codrax_cause_2": "Binder线程阻塞主线程",
            "root_cause_id_2": "ROOT-BINDER",
            "perfsage_category_2": "synchronous_binder",
            "evidence_2": "Binder集合阻塞8ms",
            "codrax_impact_ms_2": 8,
            "cause_source_2": "codrax_validated",
            "key_thread_info_json_2": json.dumps([
                {"thread_name": "binder:1", "cost": 3, "running_time": 2},
                {"thread_name": "binder:2", "cost": 5, "running_time": 4},
            ]),
        }
        result = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        ).run([row], jank_threshold_ms=16.67)
        self.assertEqual(1, len(result["solutions"]))
        solution = result["solutions"][0]
        self.assertEqual("ROOT-BINDER", solution["primary_root_cause_id"])
        self.assertEqual(["sleep_blocking", "synchronous_binder"], solution["category_lineage"])
        self.assertNotIn("expert_decision", solution)

    def test_rule_lock_templates_remain_sleep_blocking(self):
        common = context(d_time=7, sleep_time=1, waiting_lock="page_lock")
        indirect = evaluate_expert_playbook(
            "sleep_blocking",
            common,
            cause_name="measure函数被阻塞，worker线程锁阻塞",
            sources=["rule_confirmed"],
        )
        named = evaluate_expert_playbook(
            "sleep_blocking",
            common,
            cause_name="worker线程被锁阻塞",
            sources=["rule_confirmed"],
        )
        self.assertEqual("sleep-rule-function-blocked-by-lock-thread", indirect["branch_id"])
        self.assertEqual("sleep-rule-thread-blocked-by-lock", named["branch_id"])
        self.assertEqual(["sleep_blocking"], indirect["category_lineage"])

        mechanism_cases = [
            ({"call_stack_functions": ["android.os.MessageQueue.nativePollOnce"]}, "sleep-message-queue-idle"),
            ({"call_stack_functions": ["java.lang.Thread.sleep"]}, "sleep-fixed-delay"),
            ({"call_stack_functions": ["java.util.concurrent.Future.get"]}, "sleep-future-or-result-wait"),
            ({"call_stack_functions": ["java.util.concurrent.locks.Condition.await"]}, "sleep-condition-wait"),
            ({"call_stack_functions": ["android.os.BinderProxy.transact"]}, "sleep-binder-wait"),
            (context(d_time=8, caller="do_page_fault"), "sleep-d-uninterruptible"),
            ({**context(io_time=8), "io_files": [{"path": "/data/state", "count": 2}]}, "sleep-io-with-file"),
            (context(runnable_time=8, mean_supply=0.1), "sleep-downstream-runnable"),
            (context(running_time=8), "sleep-downstream-running"),
            (context(sleep_time=8), "sleep-downstream-sleeping"),
        ]
        for wait_context, expected in mechanism_cases:
            with self.subTest(expected=expected):
                branch = evaluate_expert_playbook(
                    "sleep_blocking", wait_context, sources=["codrax_validated"]
                )
                self.assertEqual(expected, branch["branch_id"])
                if expected == "sleep-downstream-runnable":
                    self.assertNotIn("mean_supply", branch["decision_facts"])

        root = Path(__file__).resolve().parents[1]
        payload = json.loads(
            (root / "examples" / "perfsage_context_internal.json").read_text(
                encoding="utf-8"
            )
        )
        idle_cause = payload["root_causes"][2]
        idle_cause.update({
            "rank": 1,
            "root_cause_id": "ROOT-IDLE",
            "perfsage_category": "sleep_blocking",
            "cause": "主线程Sleep阻塞",
            "evidence": "MessageQueue.nativePollOnce 8ms（影响时差8ms）",
            "impact_ms": 8.0,
            "source": "codrax_validated",
        })
        idle_cause["context"]["frame_func_info"] = [{
            "function_name": "android.os.MessageQueue.nativePollOnce",
            "running_time": 0.1,
            "total_time": 8.0,
        }]
        payload["root_causes"] = [idle_cause]
        portfolio = SolutionMiningWorkflow(
            MockModelClient(), Settings(enable_model_refinement=False)
        ).run([{"perfsage_context": payload}], jank_threshold_ms=16.67)
        idle_solution = portfolio["solutions"][0]
        self.assertNotIn("expert_decision", idle_solution)
        self.assertEqual({"low": 0.0, "high": 0.0}, {
            "low": idle_solution["recovery_ratio"]["low"],
            "high": idle_solution["recovery_ratio"]["high"],
        })
        self.assertEqual([], idle_solution["code_changes"])

    def test_codrax_lock_text_uses_lock_contention_from_input_category(self):
        decision = evaluate_expert_playbook(
            "lock_contention",
            context(d_time=8, waiting_lock="mm_lock"),
            cause_name="mm_lock锁阻塞",
            sources=["codrax_validated"],
        )
        self.assertEqual("lock-codrax-d-dominant", decision["branch_id"])
        self.assertEqual("lock_contention", decision["decision_facts"]["input_category"])
        self.assertTrue(decision["decision_facts"]["classification_owned_by_upstream"])

    def test_lock_word_never_reclassifies_rule_sleep_input(self):
        sleep = evaluate_expert_playbook(
            "sleep_blocking",
            context(d_time=8),
            cause_name="worker线程被锁阻塞",
            sources=["rule_confirmed"],
        )
        self.assertEqual("sleep_blocking", sleep["decision_facts"]["input_category"])
        self.assertNotIn("lock_contention", sleep["category_lineage"])

    def test_io_blocking_uses_io_dominance_and_preserves_file_counts(self):
        decision = evaluate_expert_playbook(
            "io_blocking",
            {
                "io_files": [
                    {"path": "/data/log/frame.log", "count": 9},
                    {"path": "/data/cache/state.tmp", "count": 3},
                ],
                "top_blocking_thread": {
                    "thread_name": "worker", "cost": 8, "io_time": 6,
                    "running_time": 1, "runnable_time": 1,
                },
            },
            sources=["rule_confirmed"],
        )
        self.assertEqual("io-diagnostic-log", decision["branch_id"])
        self.assertTrue(decision["decision_facts"]["io_is_dominant"])
        self.assertEqual(2, decision["decision_facts"]["io_file_count"])
        self.assertEqual(12, decision["decision_facts"]["io_total_occurrences"])
        self.assertTrue(decision["decision_facts"]["benefit_must_use_root_impact_ms"])

    def test_io_blocking_without_files_is_contract_error_branch(self):
        decision = evaluate_expert_playbook(
            "io_blocking", context(io_time=8), sources=["rule_confirmed"]
        )
        self.assertEqual("io-missing-required-files", decision["branch_id"])

    def test_io_blocking_exposes_thread_state_conflict(self):
        decision = evaluate_expert_playbook(
            "io_blocking",
            {
                "io_files": [{"path": "/data/state.xml", "count": 2}],
                "top_blocking_thread": {
                    "thread_name": "w", "cost": 8, "running_time": 6, "io_time": 1
                },
            },
            sources=["rule_confirmed"],
        )
        self.assertEqual("io-thread-state-conflict", decision["branch_id"])

    def test_evidence_limited_shader_branch_is_a_concrete_verification_plan(self):
        decision = evaluate_expert_playbook(
            "shader_compilation",
            {"scenario": "冷启动", "gpu_model": "Mali-G715"},
            evidence=["RenderThread Shader 编译 9ms"],
            sources=["codrax_validated"],
        )
        self.assertEqual("shader-context-limited", decision["branch_id"])
        self.assertEqual("verify", decision["recommendation_mode"])
        self.assertIn("还缺少编译入口", decision["actions"][0])
        self.assertNotIn("需核查：", decision["actions"][0])
        self.assertIn("补齐身份后再分支", decision["actions"][1])
        self.assertFalse(any(action.startswith("只有") for action in decision["actions"]))

    def test_d_dominant_caller_selects_kernel_work_direction(self):
        decision = evaluate_expert_playbook(
            "sleep_blocking",
            context(d_time=8, caller="mm_lock", waiting_lock="page_lock"),
            cause_name="worker线程被锁阻塞",
            sources=["rule_confirmed"],
        )
        facts = decision["decision_facts"]
        self.assertEqual("memory_fault_or_mapping", facts["kernel_caller_resolution"]["semantic_type"])
        self.assertIn("caller=mm_lock", decision["actions"][0])
        self.assertIn("源码确认", decision["actions"][0])


if __name__ == "__main__":
    unittest.main()
