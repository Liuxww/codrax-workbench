"""Small derived batch receipts, independent of parsers and report rendering."""
from dataclasses import dataclass, fields, replace
from pathlib import Path
from types import SimpleNamespace

from .run_pipeline import PreparedFacts, DeepEvidence, InvestigationResults, ParsedSources


def checkpoint_header(checkpoint):
    summary=checkpoint['receipt']['investigation'].get('codrax_summary') or {}
    delegation={key:summary.get(key,0) for key in
                ('total_target_jank','admitted','submitted','cache_hits')}
    if 'admitted' not in summary:delegation.pop('admitted')
    header={key:checkpoint.get(key) for key in ('schema','fingerprint','batch_id','reusable')}
    header['delegation']=delegation
    from .case_population import measure,validate
    population=checkpoint.get('model_population')
    population=validate(population) if population is not None else measure(checkpoint['receipt'].get('facts'))
    if population is not None:header['model_population']=population
    if checkpoint.get('candidate_facts') is not None:header['candidate_facts']=checkpoint['candidate_facts']
    return header


def write_checkpoint(path,checkpoint):
    """One indexed durable receipt, with independently selectable budget header."""
    from .result_store import write_result
    header=checkpoint_header(checkpoint)
    saved=dict(checkpoint,delegation=header['delegation'])
    if 'model_population' in header:saved['model_population']=header['model_population']
    return write_result(path,saved)


def read_checkpoint_header(path,*,include_metadata=True):
    from .result_store import ResultReader
    reader=ResultReader(path)
    if reader.has_field('delegation'):
        keys=('schema','fingerprint','batch_id','reusable','delegation')
        if include_metadata and reader.has_field('model_population'):keys+=('model_population',)
        if include_metadata and reader.has_field('candidate_facts'):keys+=('candidate_facts',)
        return reader.read(keys)
    # Historic receipt codec remains a data read, not a second writer/engine.
    return checkpoint_header(reader.read())


@dataclass(frozen=True)
class ReceiptReference:
    """Completed derived shard; no raw Trace, query cache or open DB handle."""
    path: Path
    fingerprint: str
    batch_id: str
    delegation: dict
    model_population: dict=None

    @classmethod
    def from_checkpoint(cls,path,checkpoint):
        return cls.from_header(path,checkpoint_header(checkpoint))

    @classmethod
    def from_header(cls,path,header):
        from .case_population import validate
        population=header.get('model_population')
        return cls(Path(path),header['fingerprint'],header['batch_id'],dict(header['delegation']),
            validate(population) if population is not None else None)

    def load(self):
        from .result_store import read_result
        checkpoint=read_result(self.path)
        if (checkpoint.get('fingerprint')!=self.fingerprint or
                checkpoint.get('batch_id')!=self.batch_id):
            raise ValueError('case receipt identity changed before reduction')
        from .checkpoint_evidence import decode
        return decode(checkpoint)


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


def _extend_diagnostics(result, rows):
    """Append into an owned accumulator, without copying prior list entries."""
    additive={}
    for row in rows:
        for key, value in row.items():
            if isinstance(value, list):
                result.setdefault(key, []).extend(value)
            elif key in COUNTERS and isinstance(value, (int, float)) and not isinstance(value, bool):
                values=additive.setdefault((key,None),[result.setdefault(key,0)])
                values.append(value)
            elif key == 'ineligible_reasons':
                counts = result.setdefault(key, {})
                for reason, count in value.items():
                    values=additive.setdefault((key,reason),[counts.setdefault(reason,0)])
                    values.append(count)
            elif key == 'status' and key in result and result[key] != value:
                result[key] = 'partial'
            elif key not in result:
                result[key] = value
    if additive:
        from ..analysis.diagnostic_counters import reduce
        reduced=reduce(list(additive.values()))
        for (key,reason),value in zip(additive,reduced):
            if key=='ineligible_reasons':result[key][reason]=value
            else:result[key]=value
    return result


def merge_diagnostics(rows):
    """Combine receipts; preserve individual candidate statistics inside lists."""
    result = _extend_diagnostics({}, rows)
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
    from ..analysis.diagnostic_counters import reduce,positive_difference
    omitted,unscoped=reduce([[row['omitted'] for row in payloads]+[positive_difference(len(rows),limit)],
                             [row['unscoped'] for row in payloads]])
    return dict(payloads[0],rows=rows[:limit],omitted=omitted,unscoped=unscoped)


def combine(receipts, manifest, excluded, *, finding_projector=None):
    """Reconstruct the global derived population, without reopening any Trace."""
    from .metrics import comparison_contract, single_dataset_contract
    from .metric_locations import MetricLocationIndex
    # Consume one durable shard at a time. Retain only fields used by the
    # final population; do not hold all unpacked receipts beside that result.
    fact_lists={name:[] for name in ('sources','metrics','external_frame_resolution',
        'fence_quality','stage_metrics')}
    investigation_lists={name:[] for name in ('findings','decisions','optimizations')}
    fact_cache=[];investigation_cache=[];deep_ids=set();inventory={}
    evidence_names=('deep_investigation_plan','io_conversion','population_discovery','representative_plan')
    diagnostics={name:{} for name in evidence_names}
    codrax_summary={};llm_summary={};first=None;frame_contracts=[]
    for receipt in receipts:
        part=unpack(receipt)
        _,part_facts,part_evidence,part_investigation=part
        frame_contracts.append({key:part_facts.contract[key] for key in ('frame_matching','frame_matches') if key in part_facts.contract})
        for name,rows in fact_lists.items():rows.extend(getattr(part_facts,name))
        for name,rows in investigation_lists.items():
            items=getattr(part_investigation,name)
            if name=='findings' and finding_projector is not None:
                rows.extend(finding_projector(row) for row in items)
            else:rows.extend(items)
        if first is None:
            # Do not retain the first shard's complete findings behind the views.
            first=(part[0],part_facts,part_evidence,replace(part_investigation,findings=[]))
        fact_cache.extend(part_facts.fact_query_cache.metrics)
        investigation_cache.extend(part_investigation.investigation_cache.metrics)
        deep_ids.update(part_evidence.deep_ids)
        _extend_diagnostics(inventory,[part_facts.fragment_plan['inventory']])
        for name in evidence_names:
            _extend_diagnostics(diagnostics[name],[getattr(part_evidence,name)])
        _extend_diagnostics(codrax_summary,[part_investigation.codrax_summary])
        _extend_diagnostics(llm_summary,[part_investigation.llm_summary])
    if first is None:raise ValueError('no case receipts to combine')
    parsed,facts,evidence,investigation=first
    sources = fact_lists['sources'] + excluded
    order = {row['source_id']: index for index, row in enumerate(manifest['sources'])}
    sources.sort(key=lambda row: order[row['source_id']])
    index = MetricLocationIndex(manifest.get('metrics', []))
    localized = {id(record) for source in manifest['sources'] for record in index.records_for(source)}
    metrics = []; seen = set()
    unlocalized = [row for row in manifest.get('metrics', []) if id(row) not in localized]
    from itertools import chain
    for row in chain(fact_lists['metrics'],unlocalized):
        key = (row.get('side'), row.get('metric_id'))
        if key not in seen:
            seen.add(key); metrics.append(row)
    has_baseline = any(row.get('side') == 'baseline' for row in manifest['sources']) or any(
        row.get('side') == 'baseline' for row in manifest.get('metrics', []))
    contract = (comparison_contract(metrics, manifest.get('comparison_context')) if has_baseline
                else single_dataset_contract(metrics))
    from .frame_comparison_scope import merge_frame_contracts
    contract.update(merge_frame_contracts(frame_contracts))
    findings = investigation_lists['findings']
    facts = replace(facts, sources=sources, source_by_id={row['source_id']: row for row in sources},
        metrics=metrics, contract=contract, observations=findings, has_baseline=has_baseline,
        external_frame_resolution=fact_lists['external_frame_resolution'],
        fence_quality=fact_lists['fence_quality'],
        fragment_plan=dict(by_source={}, inventory=merge_diagnostics([inventory])),
        stage_metrics=fact_lists['stage_metrics'],
        fact_query_cache=SimpleNamespace(metrics=fact_cache))
    evidence = replace(evidence, deep_ids=deep_ids,
        **{name:merge_diagnostics([rows]) for name,rows in diagnostics.items()})
    investigation = replace(investigation, findings=findings,
        decisions=investigation_lists['decisions'],
        optimizations=investigation_lists['optimizations'],
        codrax_summary=merge_diagnostics([codrax_summary]),llm_summary=merge_diagnostics([llm_summary]),
        investigation_cache=SimpleNamespace(metrics=investigation_cache))
    return parsed, facts, evidence, investigation
