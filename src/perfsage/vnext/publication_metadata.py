"""Collection advice and workflow caveats; never evidence or root decisions."""


def source_collection_advice(sources):
    from perfsage.platform_knowledge import OPENHARMONY_DFX_TAGS, required_trace_tags
    result=[]
    for source in sources:
        source=dict(source)
        if source.get('fact_format',source.get('format'))=='openharmony_sys':
            source['dfx_evidence_requirements']={family:required_trace_tags('openharmony',family)
                for family in OPENHARMONY_DFX_TAGS}
        result.append(source)
    return result


def analysis_limitations(config, jank_config, fence_quality, fragment_inventory,
                         observations, io_conversion):
    """Preserve the public caveat order, reading only saved workflow results.

    These are collection/adapter limitations, not per-mechanism exclusions.
    Actual checked evidence and coverage remain owned by the native verdicts.
    """
    limitations=['text_ftrace_subset','frame_identity_partial','binder_pairing_partial',
                 'lock_owner_not_supported','io_typed_block_events_only']
    return limitations+_workflow_limitations(config,jank_config,fence_quality,
        fragment_inventory,observations,io_conversion)


def _workflow_limitations(config, jank_config, fence_quality, fragment_inventory,
                           observations, io_conversion):
    limitations=[]
    if not io_conversion.get('enabled'):
        limitations.append('io_file_identity_conversion_not_configured')
    elif io_conversion.get('status')!='succeeded':
        limitations.append('io_file_identity_conversion_'+str(io_conversion.get('status') or 'partial'))
    adapter_enabled=bool(config.get('present_fence',{}).get('adapter',{}).get('event_names'))
    if not adapter_enabled and jank_config['mode']!='present_fence':
        limitations.append('present_fence_direct_trace_detection_not_configured')
    elif any(row.get('status')!='observed' for row in fence_quality):
        limitations.append('present_fence_trace_adapter_partial')
    if fragment_inventory.get('status')=='budget_exhausted':
        limitations.append('unlabelled_fragment_materialization_budget_exhausted')
    rows=observations if callable(observations) else lambda:iter(observations)
    if any(row.get('thread_selection',{}).get('truncated') for row in rows()):
        limitations.append('metric_thread_investigation_budget_truncated')
    if any(row.get('result',{}).get('wakeup_source_graph',{}).get('status')=='budget_exhausted' for row in rows()):
        limitations.append('wakeup_graph_budget_exhausted_frontier_saved')
    return limitations


def native_limitations(result, config, *, findings=None):
    """Expose actual native coverage and shared workflow caveats.

    Legacy text-parser/unsupported-lock constants cannot describe the native
    parser. Missing inventory remains unavailable, never an all-clear signal.
    """
    from itertools import chain
    if findings is None:findings=result['findings']
    limitations=list(result.get('limitations') or [])
    inventory=result.get('fragment_inventory') or {}
    inventories={row.get('identity',{}).get('source_id'):row for row in inventory.get('sources',[])}
    incomplete=False;unavailable=False
    for source in result['sources']:
        coverage=source.get('fact_family_coverage') or inventories.get(source.get('source_id'),{}).get('fact_family_coverage') or {}
        families=coverage.get('families') or {}
        if not families:unavailable=True
        elif any(row.get('complete') is not True for row in families.values()):incomplete=True
    if unavailable:limitations.append('native_fact_family_coverage_unavailable')
    if incomplete:limitations.append('native_fact_family_coverage_partial')
    limitations.extend(_workflow_limitations(config,config.get('jank_detection') or {'mode':'unknown'},
        result.get('present_fence_quality') or [],inventory,
        lambda:chain(findings,result.get('validation_findings') or []),result.get('io_conversion') or {}))
    return list(dict.fromkeys(limitations))
