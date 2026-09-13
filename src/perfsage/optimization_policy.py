"""Engineering preference, subordinate to evidence and branch eligibility."""

POLICY_VERSION = "work-before-supply-v5-exact-code-identity"
GENERATION_POLICY = """
优化路径优先级（不能覆盖证据门禁）：首先消除已证实不必要的工作、重复计算、无效绘制或冗余IO；其次修复造成额外开销的缺陷；再考虑必要工作的算法、批处理、缓存或关键路径调整；最后才考虑增加供给。
裁剪功能必须指出具体对象及其不必要的证据，不能把正常业务功能默认当作可删除。证据不足时输出检查具体怀疑对象及命中后的改法，不能泛化为降低负载。
有证据支持不同路径时优先前述顺序；不得为了遵守顺序发明冗余工作或覆盖专家分支。异步、预热只是转移工作，不代表减少总工作；缓存须考虑内存和失效代价。
提高优先级是资源重分配，不等于增加供给；提高频率或大核供给应作为有证据支持的末选或临时缓解，交代功耗、温升及其他线程代价。修复bug也不能无依据承诺功耗无害。所有功耗收益未实测时只能为预期。
"""

# Explicit reviewed strategies, never classify advice from words such as
# "reduce" or "remove": removing a dependency need not eliminate work.
_STRATEGIES = {
    "eliminate_work": {
        "deduplicate_identified_shader_variant", "remove_hot_loop_allocation_churn",
        "coalesce_view_tree_invalidations", "eliminate_repeated_measure_passes",
        "reduce_display_list_rerecording", "replace_dynamic_file_polling",
    },
    "repair_defect": {
        "repair_profile_packaging_and_compilation", "fix_artifact_miss_or_rebuild",
    },
    "make_work_cheaper": {
        "prewarm_finite_scene_pipelines", "prewarm_bounded_shader_variants",
        "buffer_and_batch_diagnostic_io", "reuse_versioned_persistent_state",
        "reuse_and_incrementally_upload_gpu_resources", "reduce_shader_execution_cost",
        "defer_or_bound_competing_work", "remove_sync_io_dependency",
    },
    "supply_last": {
        "restore_running_supply_to_baseline_boundary",
        "use_deadline_driven_hint_for_periodic_work",
    },
}


def strategy_preference(strategy):
    """Unknown strategies stay neutral; classification is not proof of safety."""
    for rank, (kind, strategies) in enumerate(_STRATEGIES.items()):
        if strategy in strategies:
            return rank, kind
    return 2, "unclassified"


def policy_metadata(strategy):
    rank, kind = strategy_preference(strategy)
    return {"version": POLICY_VERSION, "path": kind, "preference": rank,
            "power_effect": "unverified", "evidence_overrides_preference": True}
