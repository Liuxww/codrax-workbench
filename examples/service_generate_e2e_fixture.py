"""End-to-end fixture for the internal FrameReportService.generate integration.

This file constructs *input facts*, never report cards, insights, or model
answers.  The internal project should import ``run_generate`` and only replace
the FrameReportService import/configuration with its real production service.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
from random import Random
from typing import Any, Dict, List, Tuple

CASES: Tuple[Tuple[str, str, str], ...] = (
    ("io_blocking", "同步读取配置文件", "rule_confirmed"),
    ("sleep_blocking", "主线程等待业务线程", "rule_confirmed"),
    ("priority_inversion", "关键线程优先级反转", "codrax_validated"),
    ("lock_contention", "锁竞争阻塞", "codrax_validated"),
    ("synchronous_binder", "同步Binder调用阻塞", "codrax_validated"),
    ("cpu_scheduling_delay", "Runnable等待CPU", "rule_confirmed"),
    ("compute_supply_shortage", "绘制阶段算力供给不足", "rule_confirmed"),
    ("phase_high_load", "Measure阶段高负载", "rule_confirmed"),
    ("gc_long_pause", "GC暂停影响关键窗口", "codrax_validated"),
    ("jit_compilation", "JIT编译影响交互", "codrax_validated"),
    ("shader_compilation", "Shader编译影响渲染", "codrax_validated"),
    ("gpu_long_task", "GPU长任务", "codrax_validated"),
)


def _cause_context(category: str, variant: int = 0) -> Dict[str, Any]:
    context: Dict[str, Any] = {
        "availability": {
            "frame_func_info": "available", "main_thread_blocked_function": "available",
            "io_file": "not_extracted", "blocking_threads": "not_extracted",
            "high_load_threads": "available", "phase_name": "available",
        },
        "frame_func_info": [{"function_name": "UI_Measure", "running_time": 6.0, "total_time": 12.0}],
        "main_thread_blocked_function": "UI_doFrame",
        "high_load_threads": [{"thread_name": "RenderThread", "cpu_load": 8.0}],
        "phase_name": "Measure",
    }
    if category == "io_blocking":
        context["availability"]["io_file"] = "available"
        context["main_thread_blocked_function"] = "DemoFrameCoordinator.readConfigOnFrame"
        # Two frames share one actionable object while another frame uses a
        # different object. This verifies that category equality alone no
        # longer merges recommendations.
        path = (
            "/data/user/0/demo/shared_prefs/config.xml"
            if variant < 2 else "/data/user/0/demo/databases/metrics.db"
        )
        context["io_file"] = [{"path": path, "count": 3 if variant < 2 else 1}]
    if category in {"sleep_blocking", "priority_inversion", "lock_contention", "synchronous_binder"}:
        context["availability"]["blocking_threads"] = "available"
        if category == "sleep_blocking":
            states = {"running_time": 1.0, "runnable_time": 0.5, "sleep_time": 6.0, "d_time": 0.0, "io_time": 0.0}
            thread_name = "result-worker" if variant < 3 else "cache-worker"
            caller = "futex_wait"
        elif category == "lock_contention":
            states = {"running_time": 0.5, "runnable_time": 0.5, "sleep_time": 0.5, "d_time": 7.0, "io_time": 0.0}
            thread_name = "database-owner" if variant < 2 else "package-owner"
            caller = "mutex_lock_slowpath" if variant < 2 else "rwsem_down_write_slowpath"
        else:
            states = {"running_time": 1.0, "runnable_time": 6.0, "sleep_time": 1.0, "d_time": 0.0, "io_time": 0.0}
            thread_name = "binder:demo" if variant < 3 else "binder:secondary"
            caller = "mutex_lock_slowpath"
        context["blocking_threads"] = [{
            "thread_name": thread_name, "cost": 8.0, **states, "priority": 120,
            "mean_supply": 0.18, "waiting_lock": "demo_lock", "caller": caller,
        }]
    if category == "synchronous_binder":
        # The 2.1 contract carries the otherwise opaque Binder identity in
        # blocking_threads. The thread/caller pair is the actionable object.
        context["main_thread_blocked_function"] = "DemoNotificationClient.refresh"
    if category == "cpu_scheduling_delay":
        context["high_load_threads"] = [{
            "thread_name": "memory-reclaim" if variant < 2 else "background-indexer",
            "cpu_load": 9.0 if variant < 2 else 6.0,
        }]
    if category == "compute_supply_shortage":
        context["high_load_threads"] = [{
            "thread_name": "surfaceflinger" if variant < 2 else "memory-reclaim",
            "cpu_load": 8.5 if variant < 2 else 7.0,
        }]
    if category == "phase_high_load":
        context["phase_name"] = "Measure"
        # Most Measure regressions are application/product UI work. Keep those
        # mapped leaves, but include one explicitly framework-owned synthetic
        # sample so the E2E report proves that the AOSP modification gate can
        # open without treating every high-load phase as a system defect.
        function_name = (
            "UI_Measure" if variant < 2 else
            "UI_TextMeasure" if variant == 2 else
            "android.view.ViewRootImpl.performTraversals"
        )
        context["frame_func_info"] = [{
            "function_name": function_name,
            "running_time": 7.0, "total_time": 12.0,
        }]
    if category == "gc_long_pause":
        context["frame_func_info"] = [{
            "function_name": "Runtime.gc" if variant == 0 else "Heap::TransitionCollector",
            "running_time": 6.0, "total_time": 9.0,
        }]
    if category == "jit_compilation":
        context["frame_func_info"] = [{
            "function_name": "Jit::CompileMethod" if variant < 2 else "ProfileSaver::ProcessProfilingInfo",
            "running_time": 5.0, "total_time": 8.0,
        }]
    if category == "shader_compilation":
        context["frame_func_info"] = [
            {"function_name": name, "running_time": 4.0, "total_time": 6.0}
            for name in (
                ["shaderc_compile_into_spv", "vkCreateShaderModule"]
                if variant < 2 else ["preparePipelines"]
            )
        ]
    if category == "gpu_long_task":
        context["phase_name"] = "Draw"
        context["frame_func_info"] = [{
            "function_name": (
                "RT_DrawFrame" if variant < 2 else "SurfaceFlinger::commit"
            ),
            "running_time": 8.0,
            "total_time": 13.0,
        }]
    # Function-call count is a raw OSS aggregate fact.  Keep it on every demo
    # function row so the generated report exercises the production column.
    for index, item in enumerate(context.get("frame_func_info") or []):
        item.setdefault("cnt", max(1, 6 - index + variant))
    return context


def _realistic_root_cause(
    category: str, fallback: str, context: Dict[str, Any], variant: int
) -> Tuple[str, str]:
    """Mirror Codax Engineering's production root-cause naming conventions."""
    blockers = context.get("blocking_threads") or []
    blocker = blockers[0] if blockers else {}
    phase = str(context.get("phase_name") or "")
    io_files = context.get("io_file") or []
    io_name = str((io_files[0] if io_files else {}).get("path") or "").replace("\\", "/").split("/")[-1]
    functions = context.get("frame_func_info") or []
    function = str((functions[0] if functions else {}).get("function_name") or "")
    blocker_name = str(blocker.get("thread_name") or "")
    names = {
        "io_blocking": "%s线程IO阻塞" % ("RenderThread" if variant < 2 else "main"),
        "sleep_blocking": "UI_doFrame函数被阻塞，%s线程锁阻塞" % (blocker_name or "业务线程"),
        "priority_inversion": "%s线程优先级翻转" % (blocker_name or "业务线程"),
        "lock_contention": "%s锁竞争" % str(blocker.get("waiting_lock") or "未知锁"),
        "synchronous_binder": "%s线程同步Binder阻塞" % (blocker_name or "binder"),
        "cpu_scheduling_delay": "main线程Runnable时间长",
        "compute_supply_shortage": "RenderThread线程算力供给不足",
        "phase_high_load": "%s阶段高负载" % (phase or "绘制"),
        "gc_long_pause": "%s引发GC暂停" % (function or "内存回收"),
        "jit_compilation": "%s线程JIT编译" % ("Jit thread pool" if variant < 2 else "Profile Saver"),
        "shader_compilation": "%s线程Shader编译" % ("ShaderCompiler" if variant < 2 else "RenderThread"),
        "gpu_long_task": "GPU耗时过长",
    }
    name = names.get(category, fallback)
    detail = io_name or blocker_name or function or phase or str(variant)
    root_id = "DEMO-%s-%s" % (
        category.upper().replace("_", "-"),
        hashlib.sha256(detail.encode("utf-8")).hexdigest()[:8],
    )
    return name, root_id


def _frame_context(index: int, category: str, cause: str, source: str, variant: int = 0) -> Dict[str, Any]:
    trace_id, function = "synthetic-demo-trace", "demo-frame-%02d" % index
    app, scene, operation = (
        ("DemoSystemUI", "通知面板展开", "点击通知"),
        ("DemoLauncher", "连续滑动列表", "快速滑动"),
        ("DemoSettings", "进入详情页", "页面切换"),
    )[(index - 1) % 3]
    # Most target jank frames regress from a smooth baseline; every third one
    # deliberately matches a baseline jank frame.  This makes the report show
    # both "baseline not janky" and "baseline also janky" comparisons without
    # manufacturing report cards after the fact.
    baseline_is_jank = index % 3 == 0
    target_cost = 24.0 + index / 3
    baseline_cost = (18.2 + (index % 4) * 0.45) if baseline_is_jank else (14.1 + (index % 3) * 0.35)
    matched_status = "基线丢帧" if baseline_is_jank else "基线未丢帧"
    cause_context = _cause_context(category, variant)
    realistic_cause, root_cause_id = _realistic_root_cause(
        category, cause, cause_context, variant
    )
    return {
        "schema_version": "2.1", "analysis_id": "synthetic-service-generate-e2e-demo",
        "analysis_mode": "version_comparison",
        "frame_key": {"trace_path_id": trace_id, "function_name": function},
        "scene": {"app_name": app, "test_scene_name": scene, "atom_scene_operation": operation},
        "root_causes": [{
            "root_cause_id": root_cause_id, "perfsage_category": category, "rank": 1,
            "cause": realistic_cause,
            "evidence": "%s；%s（影响时差%.1fms）" % (
                realistic_cause,
                "IO文件=%s" % ((cause_context.get("io_file") or [{}])[0].get("path"))
                if category == "io_blocking" else "Trace调度与函数事实已提取",
                4.0 + index / 2,
            ),
            "impact_ms": 4.0 + index / 2, "source": source, "context": cause_context,
        }],
        "frame_metrics": {"function_cost_ms": target_cost, "running_ms": 8.0, "runnable_ms": 4.0, "sleep_ms": 3.0, "d_ms": 0.0, "io_ms": 2.0},
        "diagnostic_context": {"special_mechanisms": ["演示机制"], "device": {"model": "demo-device", "gpu_model": "demo-gpu"}},
        "comparison": {"matched_status": matched_status, "comparison_status": "completed", "baseline_frame_key": {"trace_path_id": "synthetic-demo-base", "function_name": "base-%02d" % index}, "match_reason": "同操作事件匹配", "target_cost_ms": target_cost, "baseline_cost_ms": baseline_cost, "delta_cost_ms": round(target_cost - baseline_cost, 3), "baseline_detail_level": "full"},
    }


def _operation_context() -> Dict[str, Any]:
    """Build raw target/baseline tables with repeated, mixed and count patterns."""
    scenarios = (
        # Ten-ish frames per trial intentionally expose center/spread/tail
        # differences in the boxplot and ECDF, not just a hand-picked peak.
        ("DemoSystemUI", "通知面板展开", "点击通知", 1, "io_blocking", (([13, 14, 15, 16, 18, 20, 21, 23, 24, 27], [13, 14, 14, 15, 15, 15, 16, 16, 17, 18]), ([14, 15, 16, 17, 18, 19, 21, 22, 24, 26], [13, 14, 14, 15, 15, 16, 16, 16, 17, 17]))),
        ("DemoLauncher", "连续滑动列表", "快速滑动", 1, "cpu_scheduling_delay", (([15, 16, 17, 18, 19, 20, 20, 21, 23, 25], [13, 14, 14, 15, 15, 15, 16, 16, 17, 18]), ([14, 16, 17, 18, 18, 19, 20, 22, 23, 24], [13, 14, 14, 15, 15, 16, 16, 16, 17, 18]))),
        ("DemoSettings", "进入详情页", "页面切换", 1, "shader_compilation", (([14, 15, 15, 16, 17, 18, 19, 21, 23, 25], [13, 14, 14, 14, 15, 15, 15, 16, 16, 17]), ([13, 14, 14, 15, 15, 15, 16, 16, 17, 17], [14, 15, 16, 17, 18, 19, 20, 22, 23, 25]))),
        ("DemoSettings", "进入详情页", "加载扩展项", 2, "lock_contention", (([14, 15, 16, 17, 18, 19, 20, 21, 22, 24], [13, 14, 14, 15, 15, 15, 16, 16, 17, 17]), ([14, 15, 16, 18, 19, 20, 20, 21, 23, 25], [13, 14, 14, 15, 15, 16, 16, 16, 17, 18]))),
    )
    result: Dict[str, Any] = {"schema_version": "operation_context/0.1", "analysis": {"pipeline_type": "android_app"}}
    for side, version in (("target", "demo-target"), ("baseline", "demo-baseline")):
        tables: Dict[str, List[Dict[str, Any]]] = {name: [] for name in ("operations", "frames", "jank_frames", "events", "trace_metadata")}
        for scenario_index, (app, scene, operation, ordinal, category, trials) in enumerate(scenarios, 1):
            for trial_index, costs_pair in enumerate(trials, 1):
                # Construct a denser *raw* frame population.  A stable seed
                # makes acceptance tests reproducible, while realistic jitter,
                # rare spikes and an in-operation shuffle avoid a synthetic
                # staircase in time-series and distribution visualisations.
                source_costs = costs_pair[0 if side == "target" else 1]
                rng = Random("perfsage-demo/%s/%d/%d" % (side, scenario_index, trial_index))
                costs = []
                for center in source_costs:
                    for _ in range(3):
                        value = center + rng.gauss(0.0, 0.52)
                        if rng.random() < 0.08:
                            value += rng.uniform(0.8, 2.4)
                        costs.append(round(max(1.0, value), 3))
                rng.shuffle(costs)
                trial = "trial-%d" % trial_index
                trace_id = "%s-trace-%d-%d" % (side, scenario_index, trial_index)
                op_id = "%s-op-%d-%d" % (side, scenario_index, trial_index)
                start_us = scenario_index * 10_000_000 + trial_index * 1_000_000
                common = {"test_version": version, "test_date": "2026-09-05", "app_name": app, "test_scene_name": scene,
                          "test_scene_trial_id": trial, "operation_ordinal": ordinal, "atom_scene_operation": operation, "atom_scene_operate_id": op_id}
                main_thread_id = 1000 + scenario_index
                if side == "baseline" and scenario_index == 4:
                    main_thread_id = 1003
                tables["operations"].append(dict(common, thread_id=main_thread_id, atom_scene_operate_begin_time=start_us,
                                                   atom_scene_duration=1.0, current_page="页面A", operation_type="swipe" if "滑动" in operation else "click", next_page="页面B"))
                # ``status`` is now the canonical event field.  Input events
                # and lifecycle events share this table in the production
                # contract; this fixture includes both without precomputing
                # any quality or insight result.
                start_duration_us = 420 if side == "target" and scenario_index == 4 else 80
                resume_duration_us = 600 if side == "target" and scenario_index == 2 else 80
                tables["events"].extend([
                    dict(common, timestamp=start_us, end_timestamp=start_us + start_duration_us,
                         thread_name="main", thread_id=main_thread_id, status="start"),
                    dict(common, timestamp=start_us + 100, end_timestamp=start_us + 100 + resume_duration_us,
                         thread_name="main", thread_id=main_thread_id, status="resume"),
                    dict(common, timestamp=start_us + 800, end_timestamp=start_us + 900,
                         thread_name="main", thread_id=main_thread_id, status="input",
                         type="swipe" if "滑动" in operation else "click"),
                ])
                # Raw lifecycle divergence used to exercise cross-frame
                # structural detection. No issue/result is precomputed here.
                if side == "target" and scenario_index == 1 and trial_index == 1:
                    tables["events"].extend([
                        dict(common, timestamp=start_us + 300, end_timestamp=start_us + 320,
                             thread_name="main", thread_id=main_thread_id, status="pause"),
                        dict(common, timestamp=start_us + 400, end_timestamp=start_us + 430,
                             thread_name="main", thread_id=main_thread_id, status="resume"),
                    ])
                # A deliberately abnormal test-engineering run: the target
                # sends one extra input event.  It is a raw event fact, so the
                # quality gate—not this fixture—must classify it as suspect
                # and exclude it from formal cross-scope conclusions.
                if side == "target" and scenario_index == 4 and trial_index == 2:
                    tables["events"].append(dict(
                        common, timestamp=start_us + 930, end_timestamp=start_us + 960,
                        thread_name="main", thread_id=main_thread_id, status="input",
                        type="swipe" if "滑动" in operation else "click",
                    ))
                tables["trace_metadata"].append({"test_version": version, "test_date": "2026-09-05", "trace_path_id": trace_id, "trace_begin_time": start_us, "trace_duration": 1.0})
                gpu_not_submitted_left = 6 if side == "target" and category == "io_blocking" else 0
                for frame_index, cost in enumerate(costs):
                    state = {"running_time": 4.0, "runnable_time": 1.0, "sleep_time": 1.0, "interrupt_sleep_time": 0.0, "io_cost": 1.0,
                             "rt_running_time": 3.0, "rt_runnable_time": 1.0, "rt_sleep_time": 0.0, "rt_interrupt_sleep_time": 0.0}
                    if category == "io_blocking": state["io_cost"] = 7.0
                    if category == "cpu_scheduling_delay": state["runnable_time"] = 7.0
                    if category == "shader_compilation": state["rt_running_time"] = 9.0
                    if category == "lock_contention": state["sleep_time"] = 7.0
                    # For the IO-heavy target operation, a bounded subset of
                    # high-cost frames misses GPU submission.  Leaving other
                    # high-cost frames submitted creates a real signal/control
                    # population for Lift instead of a synthetic perfect split.
                    is_display = True
                    if gpu_not_submitted_left and cost > 16.6667:
                        is_display = False
                        gpu_not_submitted_left -= 1
                    frame = dict(common, trace_path_id=trace_id, function_name="%s-frame-%d" % (op_id, frame_index), thread_id=main_thread_id,
                                 kernel_time=start_us + 10_000 + frame_index * 16_667, function_cost=float(cost), is_display=is_display, **state)
                    tables["frames"].append(frame)
                    if cost > 16.6667:
                        tables["jank_frames"].append(dict(common, trace_path_id=trace_id, function_name=frame["function_name"], perfsage_category_1=category))
        tables["operations"].sort(key=lambda row: (row["app_name"], row["test_scene_name"], row["test_scene_trial_id"], row["operation_ordinal"]))
        tables["frames"].sort(key=lambda row: (row["app_name"], row["test_scene_name"], row["test_scene_trial_id"], row["operation_ordinal"], row["kernel_time"]))
        result[side] = tables
    return result


def _enrich_operation_context(operation_context: Dict[str, Any]) -> Dict[str, Any]:
    """Attach jank-frame advanced facts to the one shared operation payload.

    This is deliberately a data fixture: it does not construct insight cards,
    quality classifications, recommendations, or chart data.
    """
    context = deepcopy(operation_context)
    for side in ("target", "baseline"):
        for index, row in enumerate(context[side]["jank_frames"]):
            category = row.get("perfsage_category_1", "phase_high_load")
            cause_context = _cause_context(category)
            # Make the advanced-fact differences meaningful at version scope.
            if category == "io_blocking":
                cause_context["io_file"] = [{
                    "path": "/data/user/0/demo/shared_prefs/config.xml" if side == "target" else "/data/user/0/demo/shared_prefs/base_config.xml",
                    "count": 4 if side == "target" else 1,
                }]
            if category in {"sleep_blocking", "priority_inversion", "lock_contention", "synchronous_binder"}:
                thread = cause_context["blocking_threads"][0]
                thread["caller"] = "mm_lock" if side == "target" else "futex_wait"
                thread["cost"] = 9.0 if side == "target" else 3.0
                thread["mean_supply"] = .16 if side == "target" else .55
            cause_context["high_load_threads"] = [{
                "thread_name": "RenderThread" if side == "target" else "surfaceflinger",
                "cpu_load": 9.0 if side == "target" else 3.0,
            }]
            cause_context["frame_func_info"] = [{
                "function_name": "UI_Measure" if side == "target" else "UI_Draw",
                "running_time": 7.0 if side == "target" else 2.0,
                "total_time": 12.0 if side == "target" else 3.0,
            }]
            row["perfsage_context"] = {
                "root_causes": [{
                    "root_cause_id": "CROSS-%s-%s-%d" % (side, category, index),
                    "perfsage_category": category,
                    "context": cause_context,
                }]
            }
            row.pop("perfsage_category_1", None)
    return context


def build_service_generate_inputs(as_dataframes: bool = False, trace_gallery: bool = False) -> Dict[str, Any]:
    """Return the exact three inputs expected by the adapted service.generate."""
    frame_rows = []
    for index, case in enumerate(CASES, 1):
        for variant in range(2 + index % 3):
            frame_rows.append({"perfsage_context": _frame_context(len(frame_rows) + 1, *case, variant=variant)})
    # Add repeated system-owned frames instead of rewriting the existing
    # application/render-thread samples. Repetition lets the real cross-frame
    # scoring promote these code-level recommendations on evidence and affected
    # frame count, without a demo-only priority override.
    system_cases = (
        [("phase_high_load", "ViewRootImpl遍历阶段耗时", "rule_confirmed", 3)] * 2
        + [("gpu_long_task", "SurfaceFlinger提交阶段耗时", "codrax_validated", 2)] * 3
    )
    for category, cause, source, variant in system_cases:
        context = _frame_context(
            len(frame_rows) + 1, category, cause, source, variant=variant
        )
        # Keep the original twelve baseline-jank matches stable. These added
        # target regressions all compare against smooth baseline frames.
        context["comparison"].update({
            "matched_status": "基线未丢帧",
            "baseline_cost_ms": 14.4,
            "delta_cost_ms": round(context["frame_metrics"]["function_cost_ms"] - 14.4, 3),
        })
        frame_rows.append({"perfsage_context": context})
    from examples.local_trace_fixture import configure_blocking_frame
    # Keep the repeated result-worker samples intact for cross-frame selection;
    # use the distinct final sleep case to demonstrate raw Trace relationships.
    demo_row = [row for row in frame_rows if row['perfsage_context']['root_causes'][0]['perfsage_category']=='sleep_blocking'][-1]
    demo_row['demo_raw_traces'] = configure_blocking_frame(demo_row['perfsage_context'])
    if trace_gallery:
        for scenario, category in [('binder','synchronous_binder'),('shader','shader_compilation')]:
            context = _frame_context(len(frame_rows)+1,category,scenario,'rule_confirmed')
            context['frame_key']={'trace_path_id':'synthetic-trace-gallery','function_name':scenario+'-evidence-demo'}
            raw_traces=configure_blocking_frame(context,scenario)
            frame_rows.append({'perfsage_context':context,'demo_raw_traces':raw_traces})
    # Shared raw identities: operation evidence must join actual analyzed
    # frames, not unrelated per-category demo ids. Add one observed jank per
    # operation/trial as synthetic extraction input (never generated advice).
    operation_context = _enrich_operation_context(_operation_context())
    raw_frames = {(r['trace_path_id'], r['function_name']): r for r in operation_context['target']['frames']}
    seen_operations = set()
    for jank in operation_context['target']['jank_frames']:
        op_key = jank['atom_scene_operate_id']
        if op_key in seen_operations:
            continue
        seen_operations.add(op_key)
        raw = raw_frames[(jank['trace_path_id'], jank['function_name'])]
        root_causes = (jank.get('perfsage_context') or {}).get('root_causes') or []
        category = (
            root_causes[0].get('perfsage_category')
            if root_causes and isinstance(root_causes[0], dict)
            else 'phase_high_load'
        )
        context = _frame_context(len(frame_rows)+1, category, category, 'rule_confirmed')
        context['frame_key'] = {k: raw[k] for k in ('trace_path_id', 'function_name')}
        context['scene'] = {k: raw[k] for k in ('app_name', 'test_scene_name', 'atom_scene_operation')}
        context['frame_metrics'] = {'function_cost_ms': raw['function_cost'],
            'running_ms': raw['running_time'], 'runnable_ms': raw['runnable_time'],
            'sleep_ms': raw['sleep_time'], 'd_ms': raw['interrupt_sleep_time'], 'io_ms': raw['io_cost']}
        context['comparison'] = {'matched_status': '未匹配', 'comparison_status': 'insufficient_data', 'baseline_frame_key': None}
        cause = context['root_causes'][0]
        cause['impact_ms'] = raw['io_cost'] if category == 'io_blocking' else min(3.0, raw['function_cost'])
        cause['evidence'] = '合成提取事实：%s，归因耗时%.2fms；帧标识与操作全量帧一致。' % (cause['cause'], cause['impact_ms'])
        frame_rows.append({'perfsage_context': context})
    app_counts: Dict[str, int] = {}
    baseline_jank_counts: Dict[str, int] = {}
    for row in frame_rows:
        frame_context = row["perfsage_context"]
        app = frame_context["scene"]["app_name"]
        app_counts[app] = app_counts.get(app, 0) + 1
        if (frame_context.get("comparison") or {}).get("matched_status") == "基线丢帧":
            baseline_jank_counts[app] = baseline_jank_counts.get(app, 0) + 1
    app_summary_rows = [{"app_name": app, "target_frame_count": count, "baseline_frame_count": baseline_jank_counts.get(app, 0), "frame_count_delta": count - baseline_jank_counts.get(app, 0),
                         "top5_root_cause_count": len(CASES), "llm_summary": "Fixture only: service computes rendered conclusions."} for app, count in sorted(app_counts.items())]
    payload: Dict[str, Any] = {
        "frame_df": frame_rows, "app_summary_df": app_summary_rows,
        "operation_context": operation_context,
    }
    if as_dataframes:
        import pandas as pd  # Internal runtime already owns DataFrame construction.
        payload["frame_df"] = pd.DataFrame(frame_rows)
        payload["app_summary_df"] = pd.DataFrame(app_summary_rows)
        for side in ("target", "baseline"):
            for table in ("operations", "frames", "jank_frames", "events", "trace_metadata"):
                payload["operation_context"][side][table] = pd.DataFrame(payload["operation_context"][side][table])
    return payload


def run_generate(service: Any, trace_gallery: bool = False) -> Any:
    """The internal end-to-end test calls the *real* FrameReportService here."""
    data = build_service_generate_inputs(as_dataframes=True, trace_gallery=trace_gallery)
    return service.generate(
        data["frame_df"], data["app_summary_df"],
        operation_context=data["operation_context"],
        perfsage_enabled=True,
    )
