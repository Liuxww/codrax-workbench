from __future__ import annotations

import json
import math
from copy import deepcopy
from functools import lru_cache
from importlib import resources
from typing import Any, Dict, Mapping, Sequence

from .category_taxonomy import category_lineage, relation_for
from .file_semantics import FileSemanticCatalog
from .kernel_caller_semantics import resolve_kernel_caller
from .aosp_source_map import source_evidence_for_category


class ExpertPlaybookError(ValueError):
    pass


@lru_cache(maxsize=1)
def load_expert_playbooks() -> Dict[str, Dict[str, Any]]:
    with resources.open_text(
        "perfsage.knowledge", "expert_playbooks.json", encoding="utf-8"
    ) as handle:
        payload = json.load(handle)
    if payload.get("schema_version") != 1:
        raise ExpertPlaybookError("unsupported expert playbook schema_version")
    result: Dict[str, Dict[str, Any]] = {}
    for playbook in payload.get("playbooks", []):
        category = str(playbook.get("category") or "")
        if not category or category in result:
            raise ExpertPlaybookError("expert playbook category must be unique")
        branch_ids = [item.get("id") for item in playbook.get("branches", [])]
        if not branch_ids or len(branch_ids) != len(set(branch_ids)):
            raise ExpertPlaybookError("expert playbook branch ids must be unique")
        result[category] = playbook
    return result


def evaluate_expert_playbook(
    category: str,
    context: Mapping[str, Any],
    evidence: Sequence[str] = (),
    *,
    cause_name: str = "",
    sources: Sequence[str] = (),
) -> Dict[str, Any]:
    playbook = load_expert_playbooks().get(category)
    if not playbook:
        return {}
    facts = _derive_facts(category, context, evidence, cause_name, sources)
    branch = next(
        (item for item in playbook["branches"] if _matches(item.get("when") or {}, facts)),
        None,
    )
    if branch is None:
        raise ExpertPlaybookError("no expert branch matched category=%s" % category)
    actions = list(branch["actions"])
    caller_resolution = facts.get("kernel_caller_resolution") or {}
    tendencies = caller_resolution.get("recommendation_tendency") or []
    if facts.get("d_is_dominant") and tendencies:
        actions.insert(
            0,
            "caller=%s匹配%s内核工作线索：%s；该匹配只确定排查方向，仍需源码确认。"
            % (
                facts.get("kernel_caller"),
                caller_resolution.get("semantic_type"),
                tendencies[0],
            ),
        )
    return {
        "playbook_id": playbook["id"],
        "playbook_version": playbook["version"],
        "branch_id": branch["id"],
        "recommendation_status": branch["recommendation_status"],
        "decision_facts": facts,
        "mechanism": branch["mechanism"],
        "actions": actions,
        "required_action_terms": list(branch["required_action_terms"]),
        "code_strategy": branch["code_strategy"],
        "risks": list(branch["risks"]),
        "global_prohibitions": list(playbook["global_prohibitions"]),
        "source_topics": list(playbook["source_topics"]),
        "official_sources": _official_sources(playbook["source_topics"]),
        "aosp_source_evidence": source_evidence_for_category(category),
        "category_lineage": category_lineage(category),
        "category_relation": relation_for(category),
    }


def _derive_facts(
    category: str,
    context: Mapping[str, Any],
    evidence: Sequence[str],
    cause_name: str,
    sources: Sequence[str],
) -> Dict[str, Any]:
    if category == "io_blocking":
        return _derive_io_facts(context, sources)
    if category in {"sleep_blocking", "lock_contention"}:
        return _derive_lock_wait_facts(
            category, context, evidence, cause_name, sources
        )
    if category == "synchronous_binder":
        return _derive_binder_facts(context)
    if category == "cpu_scheduling_delay":
        return _derive_cpu_scheduling_facts(context)
    if category == "shader_compilation":
        return _derive_shader_compilation_facts(context, evidence, cause_name)
    if category == "gc_long_pause":
        return _derive_gc_facts(context, evidence, cause_name)
    if category == "jit_compilation":
        return _derive_jit_facts(context, evidence, cause_name)
    if category == "compute_supply_shortage":
        return _derive_compute_supply_facts(context)
    if category == "phase_high_load":
        return _derive_render_phase_facts(context, evidence, cause_name)
    if category == "gpu_long_task":
        return _derive_gpu_facts(context, evidence, cause_name)
    if category != "priority_inversion":
        return {}
    blocker = context.get("top_blocking_thread")
    blocker = blocker if isinstance(blocker, Mapping) else {}
    states = {
        "runnable": _number(blocker.get("runnable_time")),
        "running": _number(blocker.get("running_time")),
        "io": _number(blocker.get("io_time")),
        "sleep": _number(blocker.get("sleep_time")),
        "d": _number(blocker.get("d_time")),
    }
    positive_states = {key: value for key, value in states.items() if value is not None and value > 0}
    dominant = max(positive_states, key=positive_states.get) if positive_states else "unknown"
    binder_text = " ".join(
        list(evidence)
        + [str(blocker.get("caller") or "")]
        + [json.dumps(value, ensure_ascii=False) for value in context.get("binder_calls", [])]
    ).lower()
    specialization_supported = bool(blocker) and dominant == "runnable"
    facts = {
        "blocker_available": bool(blocker),
        "blocker_thread": str(blocker.get("thread_name") or ""),
        "dominant_state": dominant,
        "state_ms": {key: value for key, value in states.items() if value is not None},
        "priority": _number(blocker.get("priority")),
        "waiting_lock": bool(str(blocker.get("waiting_lock") or "").strip()),
        "binder_evidence": "binder" in binder_text or bool(context.get("binder_calls")),
        "directed_dependency_available": context.get("wakeup_relationship_available") is True,
        "specialization_supported": specialization_supported,
    }
    # mean_supply only describes CPU capacity received while the thread is
    # Running.  It is not evidence for Runnable scheduling delay and must not
    # leak into that decision branch even when upstream supplies the raw field.
    if dominant == "running":
        facts["mean_supply"] = _number(blocker.get("mean_supply"))
        facts["mean_supply_applicable"] = True
    else:
        facts["mean_supply_applicable"] = False
    return facts


def _derive_io_facts(
    context: Mapping[str, Any], sources: Sequence[str]
) -> Dict[str, Any]:
    files = context.get("io_files")
    files = files if isinstance(files, list) else []
    if not files and isinstance(context.get("io_top_file"), Mapping):
        files = [context["io_top_file"]]
    files = [value for value in files if isinstance(value, Mapping) and value.get("path")]
    top = files[0] if files else {}
    semantic = FileSemanticCatalog.bundled().resolve(str(top.get("path") or "")) if top else {
        "resolution": "missing",
        "semantic_type": "unknown",
        "recommendation_tendency": [],
    }
    blocker = context.get("top_blocking_thread")
    blocker = blocker if isinstance(blocker, Mapping) else {}
    states = {
        "running": _number(blocker.get("running_time")) or 0.0,
        "runnable": _number(blocker.get("runnable_time")) or 0.0,
        "sleep": _number(blocker.get("sleep_time")) or 0.0,
        "d": _number(blocker.get("d_time")) or 0.0,
        "io": _number(blocker.get("io_time")) or 0.0,
    }
    dominant = max(states, key=states.get) if any(states.values()) else "unknown"
    return {
        "cause_source": next(iter(sources), "unknown"),
        "io_files_available": bool(files),
        "io_file_count": len(files),
        "io_total_occurrences": sum(int(_number(value.get("count")) or 0) for value in files),
        "top_io_file": str(top.get("path") or ""),
        "top_io_file_occurrences": int(_number(top.get("count")) or 0),
        "top_file_semantic_type": semantic.get("semantic_type") or "unknown",
        "top_file_semantic_resolution": semantic.get("resolution") or "unknown",
        "dominant_state": dominant,
        "io_is_dominant": dominant == "io",
        "thread_state_available": bool(blocker) and dominant != "unknown",
        "classification_owned_by_upstream": True,
        "benefit_must_use_root_impact_ms": True,
    }


def _derive_lock_wait_facts(
    category: str,
    context: Mapping[str, Any],
    evidence: Sequence[str],
    cause_name: str,
    sources: Sequence[str],
) -> Dict[str, Any]:
    blocker = context.get("top_blocking_thread")
    blocker = blocker if isinstance(blocker, Mapping) else {}
    states = {
        "running": _number(blocker.get("running_time")) or 0.0,
        "runnable": _number(blocker.get("runnable_time")) or 0.0,
        "sleep": _number(blocker.get("sleep_time")) or 0.0,
        "d": _number(blocker.get("d_time")) or 0.0,
        "io": _number(blocker.get("io_time")) or 0.0,
    }
    dominant = max(states, key=states.get) if any(states.values()) else "unknown"
    normalized_name = "".join(str(cause_name or "").split())
    main_blocked = context.get("main_blocked_functions") or []
    frame_functions = context.get("frame_function_names") or []
    stack_text = " ".join(
        [str(value) for value in context.get("call_stack_functions", [])]
        + [str(value) for value in main_blocked]
        + [str(value) for value in frame_functions]
        + [str(value) for value in evidence]
        + [str(cause_name or "")]
    ).lower()
    if "函数被阻塞" in normalized_name and "线程锁阻塞" in normalized_name:
        template = "function_blocked_by_lock_thread"
    elif "线程被锁阻塞" in normalized_name:
        template = "thread_blocked_by_lock"
    elif normalized_name.endswith("锁阻塞"):
        template = "codrax_lock_blocking"
    else:
        template = "unknown"
    source_set = set(sources)
    caller = str(blocker.get("caller") or "").strip()
    wait_text = (stack_text + " " + caller.lower()).strip()
    message_queue_idle = any(
        token in wait_text
        for token in (
            "nativepollonce",
            "messagequeue.nativepollonce",
            "looper::pollonce",
            "epoll_wait",
        )
    )
    fixed_sleep = any(
        token in wait_text
        for token in (
            "thread.sleep",
            "systemclock.sleep",
            "nanosleep",
            "usleep",
            "clock_nanosleep",
        )
    )
    future_wait = any(
        token in wait_text
        for token in (
            "future.get",
            "futuretask.get",
            "completablefuture.get",
            "countdownlatch.await",
            "awaittermination",
            "thread.join",
            "forkjoin", 
        )
    )
    condition_wait = any(
        token in wait_text
        for token in (
            "condition.await",
            "object.wait",
            "pthread_cond_wait",
            "futex_wait",
        )
    )
    binder_wait = any(
        token in wait_text
        for token in (
            "binderproxy.transact",
            "ipcthreadstate::transact",
            "waitforresponse",
            "binder transact",
        )
    )
    return {
        "cause_source": next(iter(sources), "unknown"),
        "rule_confirmed": "rule_confirmed" in source_set,
        "codrax_validated": "codrax_validated" in source_set,
        "cause_template": template,
        "top_thread": str(blocker.get("thread_name") or ""),
        "dominant_state": dominant,
        "d_is_dominant": dominant == "d",
        "waiting_lock_available": bool(str(blocker.get("waiting_lock") or "").strip()),
        "kernel_caller": caller,
        "kernel_caller_available": bool(caller),
        "kernel_caller_resolution": resolve_kernel_caller(caller),
        "main_blocked_function_available": bool(context.get("main_blocked_functions")),
        "blocker_available": bool(blocker),
        "fixed_sleep_evidence": fixed_sleep,
        "future_wait_evidence": future_wait,
        "condition_wait_evidence": condition_wait,
        "message_queue_idle_evidence": message_queue_idle,
        "binder_wait_evidence": binder_wait,
        "io_files_available": bool(context.get("io_files")),
        "classification_owned_by_upstream": True,
        "input_category": category,
    }


def _derive_binder_facts(context: Mapping[str, Any]) -> Dict[str, Any]:
    raw_threads = context.get("blocking_threads")
    if not isinstance(raw_threads, list) or not raw_threads:
        top = context.get("top_blocking_thread")
        raw_threads = [top] if isinstance(top, Mapping) and top else []
    threads = [value for value in raw_threads if isinstance(value, Mapping)]
    state_totals = {
        state: sum(
            _number(thread.get(field)) or 0.0
            for thread in threads
        )
        for state, field in (
            ("running", "running_time"),
            ("runnable", "runnable_time"),
            ("sleep", "sleep_time"),
            ("io", "io_time"),
            ("d", "d_time"),
        )
    }
    dominant = max(state_totals, key=state_totals.get) if any(state_totals.values()) else "unknown"
    binder_calls = context.get("binder_calls")
    binder_calls = binder_calls if isinstance(binder_calls, list) else []
    return {
        "binder_thread_facts_available": bool(threads),
        "binder_thread_count": len(threads),
        "binder_total_blocked_ms": round(
            sum(_number(thread.get("cost")) or 0.0 for thread in threads), 3
        ),
        "binder_state_total_ms": state_totals,
        "dominant_state": dominant,
        "individual_thread_facts_preserved": bool(threads),
        "transaction_semantics_available": bool(binder_calls),
        "directed_dependency_available": context.get("wakeup_relationship_available") is True,
        "specialization_supported": bool(threads),
        "benefit_must_use_root_impact_ms": True,
    }


def _derive_cpu_scheduling_facts(context: Mapping[str, Any]) -> Dict[str, Any]:
    raw = context.get("top_cpu_competitors")
    raw = raw if isinstance(raw, list) else []
    competitors = [
        value
        for value in raw
        if isinstance(value, Mapping)
        and str(value.get("thread_name") or "").strip()
        and (_number(value.get("cpu_load")) or 0.0) > 0
    ]
    competitors = sorted(
        competitors,
        key=lambda value: _number(value.get("cpu_load")) or 0.0,
        reverse=True,
    )[:5]
    top = competitors[0] if competitors else {}
    top_name = str(top.get("thread_name") or "").strip()
    normalized = top_name.lower().replace("_", " ").replace("-", " ")
    if any(token in normalized for token in ("kswapd", "heap task daemon", "heaptrim", "reclaim", "compact")):
        workload = "memory_reclaim"
    elif any(token in normalized for token in ("shader", "glcompile", "gpu compiler")):
        workload = "shader_compilation"
    elif any(token in normalized for token in ("jit", "dex2oat", "compiler", "profile saver")):
        workload = "runtime_compilation"
    elif "binder" in normalized:
        workload = "binder_worker"
    else:
        workload = "generic"
    return {
        "competitor_facts_available": bool(competitors),
        "competitor_count": len(competitors),
        "top_competitor_thread": top_name,
        "top_competitor_cpu_load_ms": _number(top.get("cpu_load")),
        "top_competitor_workload": workload,
        "top_competitors": [
            {
                "thread_name": str(value.get("thread_name")),
                "cpu_load_ms": _number(value.get("cpu_load")),
            }
            for value in competitors
        ],
        "cpu_load_semantics": "equivalent_big_core_running_time_ms",
        "overlap_proven": False,
        "benefit_must_use_root_impact_ms": True,
    }


def _derive_shader_compilation_facts(
    context: Mapping[str, Any], evidence: Sequence[str], cause_name: str
) -> Dict[str, Any]:
    scenarios = [str(value) for value in context.get("scenarios", []) if value]
    threads = [str(value) for value in context.get("thread_names", []) if value]
    resources_ = [str(value) for value in context.get("resource_names", []) if value]
    functions = [str(value) for value in context.get("call_stack_functions", []) if value]
    functions += [str(value) for value in context.get("frame_function_names", []) if value]
    device_models = [str(value) for value in context.get("device_models", []) if value]
    gpu_models = [str(value) for value in context.get("gpu_models", []) if value]
    text_value = " ".join(
        scenarios + threads + resources_ + functions + list(evidence) + [cause_name]
    ).lower()
    if any(token in text_value for token in ("vulkan", "vkcreate", "spir-v", "spirv", "shaderc")):
        graphics_api = "vulkan"
    elif any(token in text_value for token in ("opengl", "gles", "glcompile", "glshader")):
        graphics_api = "opengl_es"
    else:
        graphics_api = "unknown"
    return {
        "build_time_spirv_candidate": any(
            token in text_value for token in ("shaderc_compile_into_spv", "shaderc", "glslang")
        ),
        "finite_variant_set": any(
            token in text_value for token in ("finite", "有限", "pipeline_set", "固定集合")
        ),
        "shader_identity_available": any(
            token in text_value for token in ("shader_id=", "shader_name=", ".vert", ".frag", ".comp")
        ),
        "graphics_api": graphics_api,
        "scene_available": bool(scenarios),
        "compiler_thread": threads[0] if threads else "",
        "device_model": device_models[0] if device_models else "",
        "gpu_model": gpu_models[0] if gpu_models else "",
        "artifact_identity_available": False,
        "classification_owned_by_upstream": True,
        "benefit_must_use_root_impact_ms": True,
    }


def _derive_gc_facts(
    context: Mapping[str, Any], evidence: Sequence[str], cause_name: str
) -> Dict[str, Any]:
    gc_names = [str(value) for value in context.get("gc_names", []) if value]
    threads = [str(value) for value in context.get("thread_names", []) if value]
    functions = [str(value) for value in context.get("call_stack_functions", []) if value]
    functions += [str(value) for value in context.get("frame_function_names", []) if value]
    competitors = context.get("top_cpu_competitors") or []
    competitor_names = [
        str(value.get("thread_name"))
        for value in competitors
        if isinstance(value, Mapping) and value.get("thread_name")
    ]
    text_value = " ".join(
        gc_names + threads + functions + competitor_names + list(evidence) + [cause_name]
    ).lower()
    if any(token in text_value for token in ("gc explicit", "explicit gc", "system.gc", "runtime.gc")):
        mode = "explicit"
    elif any(token in text_value for token in ("suspend all", "time to suspend", "suspendall")):
        mode = "suspend_latency"
    elif any(token in text_value for token in ("gc for alloc", "for alloc", "allocation failure")):
        mode = "allocation_failure"
    elif any(token in text_value for token in ("young concurrent copying", "young gc", "sticky")):
        mode = "young_collection"
    elif any(token in text_value for token in ("full gc", "concurrent copying gc", "mark compact", "homogeneous space compact")):
        mode = "full_or_compaction"
    elif "collector transition" in text_value:
        mode = "collector_transition"
    elif "heaptaskdaemon" in text_value:
        mode = "heap_task_cpu"
    else:
        mode = "unknown"
    return {
        "gc_name_available": bool(gc_names),
        "gc_names": gc_names[:5],
        "gc_mode": mode,
        "heap_task_daemon_evidence": "heaptaskdaemon" in text_value,
        "source_anchor_available": bool(functions),
        "allocation_site_proven": False,
        "classification_owned_by_upstream": True,
        "benefit_must_use_root_impact_ms": True,
    }


def _derive_jit_facts(
    context: Mapping[str, Any], evidence: Sequence[str], cause_name: str
) -> Dict[str, Any]:
    scenarios = [str(value) for value in context.get("scenarios", []) if value]
    processes = [str(value) for value in context.get("process_names", []) if value]
    threads = [str(value) for value in context.get("thread_names", []) if value]
    resources = [str(value) for value in context.get("resource_names", []) if value]
    text_value = " ".join(
        scenarios + processes + threads + resources + list(evidence) + [cause_name]
    ).lower()
    system_runtime = any(
        token in " ".join(processes).lower()
        for token in ("system_server", "zygote", "zygote64")
    ) or any(token in text_value for token in ("bootclasspath", "boot classpath", "services.jar"))
    profile_delivery_failure = any(
        token in text_value
        for token in (
            "no profile embedded",
            "profile non matching",
            "profile mismatch",
            "compiled_with_profile_non_matching",
            "result_code_error_no_profile_embedded",
        )
    )
    code_cache_pressure = any(
        token in text_value
        for token in ("jit code cache", "code cache collection", "code cache gc")
    )
    startup_scene = any(
        token in text_value
        for token in (
            "cold start", "warm start", "hot start", "app start", "startup",
            "launch", "cold_launch", "启动", "冷启", "热启", "首启",
        )
    )
    method_anchors = list(context.get("frame_function_names", []) or [])
    return {
        "system_runtime_owner": system_runtime,
        "profile_delivery_failure": profile_delivery_failure,
        "code_cache_pressure": code_cache_pressure,
        "startup_scene": startup_scene,
        "scenario_available": bool(scenarios),
        "scenarios": scenarios[:5],
        "process_names": processes[:5],
        "jit_thread_evidence": any("jit" in value.lower() for value in threads) or "jit" in text_value,
        "method_anchor_available": bool(method_anchors),
        "method_anchors": [str(value) for value in method_anchors[:10]],
        "classification_owned_by_upstream": True,
        "benefit_must_use_root_impact_ms": True,
    }


def _derive_compute_supply_facts(context: Mapping[str, Any]) -> Dict[str, Any]:
    samples = [
        value for value in context.get("supply_samples", [])
        if isinstance(value, Mapping)
    ]
    targets = [_number(value.get("target")) for value in samples]
    baselines = [_number(value.get("baseline")) for value in samples]
    targets = [value for value in targets if value is not None]
    baselines = [value for value in baselines if value is not None]
    target = sum(targets) / len(targets) if targets else None
    baseline = sum(baselines) / len(baselines) if baselines else None
    comparable = target is not None and baseline is not None
    if comparable and target < baseline:
        comparison = "target_lower"
    elif comparable:
        comparison = "target_not_lower"
    elif target is not None:
        comparison = "target_only"
    elif baseline is not None:
        comparison = "baseline_only"
    else:
        comparison = "missing"
    processes = " ".join(str(value) for value in context.get("process_names", [])).lower()
    threads = " ".join(str(value) for value in context.get("thread_names", [])).lower()
    return {
        "supply_comparison": comparison,
        "target_supply": target,
        "baseline_supply": baseline,
        "supply_delta": (baseline - target) if comparable else None,
        "supply_semantics": "normalized_running_capacity_big_core_full_equals_1",
        "system_thread": any(token in processes for token in ("system_server", "surfaceflinger")),
        "periodic_render_work": any(token in threads for token in ("renderthread", "hwui", "glthread", "game")),
        "mean_supply_applicable": True,
        "classification_owned_by_upstream": True,
        "benefit_must_use_root_impact_ms": True,
    }


def _derive_render_phase_facts(
    context: Mapping[str, Any], evidence: Sequence[str], cause_name: str
) -> Dict[str, Any]:
    names = [str(value) for value in context.get("phase_names", []) if value]
    text_value = " ".join(names + list(evidence) + [cause_name]).lower().replace("_", "")
    if any(token in text_value for token in ("dequeuebuffer", "dequeue buffer")):
        phase = "dequeue_buffer"
    elif any(token in text_value for token in ("queuebuffer", "queue buffer", "swapbuffers")):
        phase = "queue_buffer"
    elif any(token in text_value for token in ("gpu completion", "gpucompletion", "fence wait", "fencewait")):
        phase = "gpu_completion"
    elif any(token in text_value for token in ("surfaceflinger", "composition", "compose")):
        phase = "surfaceflinger_composition"
    elif any(token in text_value for token in ("syncanddrawframe", "sync frame", "renderthread sync")):
        phase = "render_sync"
    elif any(token in text_value for token in ("measure", "测量")):
        phase = "measure"
    elif any(token in text_value for token in ("layout", "布局")):
        phase = "layout"
    elif any(token in text_value for token in ("draw", "record", "displaylist", "绘制")):
        phase = "draw_record"
    elif any(token in text_value for token in ("animation", "animator", "动画")):
        phase = "animation"
    elif any(token in text_value for token in ("input", "touch", "触摸", "输入")):
        phase = "input"
    elif any(token in text_value for token in ("traversal", "dotraversal", "遍历")):
        phase = "traversal"
    else:
        phase = "unknown"
    return {
        "render_phase": phase,
        "phase_names": names[:5],
        "phase_name_available": bool(names),
        "leaf_phase_is_primary_fact": True,
        "classification_owned_by_upstream": True,
        "benefit_must_use_root_impact_ms": True,
    }


def _derive_gpu_facts(
    context: Mapping[str, Any], evidence: Sequence[str], cause_name: str
) -> Dict[str, Any]:
    phase_names = [str(value) for value in context.get("phase_names", []) if value]
    resources = [str(value) for value in context.get("resource_names", []) if value]
    processes = [str(value) for value in context.get("process_names", []) if value]
    functions = [str(value) for value in context.get("frame_function_names", []) if value]
    text_value = " ".join(
        phase_names + resources + processes + functions + list(evidence) + [cause_name]
    ).lower().replace("_", "")
    if any(token in text_value for token in ("fence", "gpu completion", "gpucompletion")):
        mode = "fence_dependency"
    elif any(token in text_value for token in ("dequeuebuffer", "bufferstuffing", "buffer queue", "bufferqueue")):
        mode = "bufferqueue_backpressure"
    elif any(token in text_value for token in ("surfaceflinger", "client composition", "gpu composition", "hwc")):
        mode = "system_composition"
    elif any(token in text_value for token in ("teximage", "texture upload", "纹理上传", "cmdcopybuffer", "buffer upload")):
        mode = "resource_upload"
    elif any(token in text_value for token in ("overdraw", "savelayer", "blend", "fillrate", "过度绘制")):
        mode = "fillrate_or_blend"
    elif any(token in text_value for token in ("fragment shader", "vertex shader", "shader execution", "shader执行")):
        mode = "shader_execution"
    else:
        mode = "unknown"
    return {
        "gpu_mode": mode,
        "gpu_models": [str(value) for value in context.get("gpu_models", []) if value][:5],
        "phase_names": phase_names[:5],
        "resource_names": resources[:5],
        "process_names": processes[:5],
        "ownership_proven": mode != "unknown",
        "classification_owned_by_upstream": True,
        "benefit_must_use_root_impact_ms": True,
    }


def _matches(condition: Mapping[str, Any], facts: Mapping[str, Any]) -> bool:
    for key, expected in condition.items():
        if key.endswith("_in"):
            if facts.get(key[:-3]) not in expected:
                return False
        elif facts.get(key) != expected:
            return False
    return True


def _number(value: Any):
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def compact_expert_decision(value: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a prompt/report-safe copy without mutable internal objects."""
    return deepcopy(dict(value))


def _official_sources(topics: Sequence[str]):
    with resources.open_text(
        "perfsage.knowledge", "official_sources.json", encoding="utf-8"
    ) as handle:
        catalog = json.load(handle).get("android16", {})
    result = []
    seen = set()
    for topic in topics:
        for source in catalog.get(topic, []):
            url = source.get("url")
            if url and url not in seen:
                seen.add(url)
                result.append(dict(source))
    return result
