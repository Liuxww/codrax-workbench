"""Small derived batch receipts, independent of parsers and report rendering."""
from dataclasses import fields, replace
from types import SimpleNamespace

from .run_pipeline import PreparedFacts, DeepEvidence, InvestigationResults, ParsedSources


def pack(parsed, facts, evidence, investigation, result):
    fact_data = {field.name: getattr(facts, field.name) for field in fields(facts)
                 if field.name not in ('raw_by_source', 'source_by_id', 'fact_query_cache', 'observations')}
    # Only coverage needs observations after all evidence decisions are finished.
    fact_data['observations'] = [{key: row.get(key) for key in
        ('observation_id', 'metric_kind', 'source_id', 'side', 'analysis_depth', 'investigation_plan')}
        for row in facts.observations]
    fact_data['fact_query_metrics'] = facts.fact_query_cache.metrics
    evidence_data = {field.name: getattr(evidence, field.name) for field in fields(evidence)}
    evidence_data['deep_ids'] = sorted(evidence.deep_ids)
    investigation_data = {field.name: getattr(investigation, field.name) for field in fields(investigation)
                          if field.name != 'investigation_cache'}
    investigation_data['cache_metrics'] = investigation.investigation_cache.metrics
    return dict(budgets=parsed.budgets, max_threads_per_metric=parsed.max_threads_per_metric,
                facts=fact_data, evidence=evidence_data, investigation=investigation_data,
                operation_frames=result.get('operation_frame_observations'),
                history_reviews=result.get('history_reviews'),
                cross_frame_patterns=result.get('cross_frame_patterns', []))


def unpack(receipt):
    data = dict(receipt['facts'])
    data['fact_query_cache'] = SimpleNamespace(metrics=data.pop('fact_query_metrics'))
    data['raw_by_source'] = {}
    data['source_by_id'] = {row['source_id']: row for row in data['sources']}
    evidence = dict(receipt['evidence'], deep_ids=set(receipt['evidence']['deep_ids']))
    investigation = dict(receipt['investigation'])
    investigation['investigation_cache'] = SimpleNamespace(metrics=investigation.pop('cache_metrics'))
    return (ParsedSources(receipt['budgets'], receipt['max_threads_per_metric'], []),
            PreparedFacts(**data), DeepEvidence(**evidence), InvestigationResults(**investigation))


# Only declared additive counters are reduced. Medians, thresholds, budgets,
# ratios and severity scores are never added or averaged across executions.
COUNTERS = frozenset('eligible submitted succeeded supported candidate unknown failed cache_hits deferred answered admitted total_target_jank delegation_limit '
    'target_population investigation_frames deferred_frames selected_target_frames representative_frames '
    'candidate_fragments candidate_sources planned_fragments materialized_fragments summarized_only_fragments '
    'normal_fragments_not_planned omitted_planned_fragments selected_anomaly_fragments '
    'materialized_anomaly_fragments omitted_anomaly_fragments materialized_sources omitted_sources '
    'requested resolved unresolved records converted missing mapped ambiguous'.split())


def merge_diagnostics(rows):
    """Combine receipts; preserve individual candidate statistics inside lists."""
    result = {}
    for row in rows:
        for key, value in row.items():
            if isinstance(value, list):
                result.setdefault(key, []).extend(value)
            elif key in COUNTERS and isinstance(value, (int, float)) and not isinstance(value, bool):
                result[key] = result.get(key, 0) + value
            elif key == 'ineligible_reasons':
                counts = result.setdefault(key, {})
                for reason, count in value.items():
                    counts[reason] = counts.get(reason, 0) + count
            elif key == 'status' and key in result and result[key] != value:
                result[key] = 'partial'
            elif key not in result:
                result[key] = value
    if 'coverage_ratio' in result and 'target_population' in result:
        result['coverage_ratio'] = round(result.get('investigation_frames', 0) /
                                         max(1, result['target_population']), 4)
    return result


def operation_frames(receipts, limit=20000, sources=()):
    payloads = [row['operation_frames'] for row in receipts if row.get('operation_frames') is not None]
    if not payloads:
        return None
    rows = [row for payload in payloads for row in payload['rows']]
    if sources:
        order = {row['source_id']: index for index, row in enumerate(sources)}
        rows.sort(key=lambda row: order[row['source_id']])
    return dict(payloads[0], rows=rows[:limit],
                omitted=sum(row['omitted'] for row in payloads) + max(0, len(rows)-limit),
                unscoped=sum(row['unscoped'] for row in payloads))


def combine(receipts, manifest, excluded):
    """Reconstruct the global derived population, without reopening any Trace."""
    from .metrics import comparison_contract, single_dataset_contract
    from .metric_locations import MetricLocationIndex
    parts = [unpack(row) for row in receipts]
    parsed, facts, evidence, investigation = parts[0]
    all_facts = [row[1] for row in parts]
    all_evidence = [row[2] for row in parts]
    all_investigation = [row[3] for row in parts]
    sources = [source for part in all_facts for source in part.sources] + excluded
    order = {row['source_id']: index for index, row in enumerate(manifest['sources'])}
    sources.sort(key=lambda row: order[row['source_id']])
    index = MetricLocationIndex(manifest.get('metrics', []))
    localized = {id(record) for source in manifest['sources'] for record in index.records_for(source)}
    metrics = []; seen = set()
    unlocalized = [row for row in manifest.get('metrics', []) if id(row) not in localized]
    for row in [metric for part in all_facts for metric in part.metrics] + unlocalized:
        key = (row.get('side'), row.get('metric_id'))
        if key not in seen:
            seen.add(key); metrics.append(row)
    has_baseline = any(row.get('side') == 'baseline' for row in manifest['sources']) or any(
        row.get('side') == 'baseline' for row in manifest.get('metrics', []))
    contract = (comparison_contract(metrics, manifest.get('comparison_context')) if has_baseline
                else single_dataset_contract(metrics))
    findings = [row for part in all_investigation for row in part.findings]
    facts = replace(facts, sources=sources, source_by_id={row['source_id']: row for row in sources},
        metrics=metrics, contract=contract, observations=findings, has_baseline=has_baseline,
        external_frame_resolution=[row for part in all_facts for row in part.external_frame_resolution],
        fence_quality=[row for part in all_facts for row in part.fence_quality],
        fragment_plan=dict(by_source={}, inventory=merge_diagnostics([part.fragment_plan['inventory'] for part in all_facts])),
        stage_metrics=[row for part in all_facts for row in part.stage_metrics],
        fact_query_cache=SimpleNamespace(metrics=[row for part in all_facts for row in part.fact_query_cache.metrics]))
    evidence = replace(evidence, deep_ids=set().union(*(part.deep_ids for part in all_evidence)),
        **{name: merge_diagnostics([getattr(part, name) for part in all_evidence]) for name in
           ('deep_investigation_plan', 'io_conversion', 'population_discovery', 'representative_plan')})
    investigation = replace(investigation, findings=findings,
        decisions=[row for part in all_investigation for row in part.decisions],
        optimizations=[row for part in all_investigation for row in part.optimizations],
        codrax_summary=merge_diagnostics([part.codrax_summary for part in all_investigation]),
        llm_summary=merge_diagnostics([part.llm_summary for part in all_investigation]),
        investigation_cache=SimpleNamespace(metrics=[row for part in all_investigation for row in part.investigation_cache.metrics]))
    return parsed, facts, evidence, investigation
