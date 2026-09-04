from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence


def detect_solution_conflicts(solutions: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Detect only known resource trade-offs; never invent a global optimum."""
    groups: Dict[str, List[Mapping[str, Any]]] = {}
    for solution in solutions:
        scope = solution.get("scope") or {}
        key = str(scope.get("key") or "all")
        groups.setdefault(key, []).append(solution)
    result = []
    for scope_key, members in groups.items():
        tags = {tag for member in members for tag in member.get("conflict_tags", [])}
        if "cache_memory_pressure" in tags and any(
            "gc" in str(member.get("primary_root_cause_id", "")).lower()
            or "gc_long_pause" in str(member.get("solution_pattern_id", ""))
            for member in members
        ):
            result.append({"scope_key": scope_key, "tag": "cache_memory_pressure", "message": "缓存建议与GC/内存压力建议同时出现；必须定义容量、失效和内存压力降级。"})
        if "priority_seesaw" in tags:
            result.append({"scope_key": scope_key, "tag": "priority_seesaw", "message": "调度/提优建议可能把延迟转移到下游线程；不得给固定优先级数值。"})
        if "async_consistency" in tags:
            result.append({"scope_key": scope_key, "tag": "async_consistency", "message": "异步边界建议必须保留生命周期、版本与一致性约束。"})
        if "precompile_storage_cost" in tags:
            result.append({"scope_key": scope_key, "tag": "precompile_storage_cost", "message": "预编译建议必须约束镜像/缓存空间及版本失效。"})
    return result
