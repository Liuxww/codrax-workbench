"""Export a reviewable D4 reconciliation package without raw Trace payloads."""
from pathlib import Path
import json
import re

from .contracts import stable_id


SCHEMA = 'perfsage-vnext-reconciliation/1'
FEEDBACK_SCHEMA = 'perfsage-vnext-reconciliation-feedback/1'
WINDOWS_PATH=re.compile(r'(?i)(?<![A-Za-z0-9_])[A-Z]:[\\/][^\s"\']+')


def _read(path):
    from .result_store import read_result
    return read_result(path)


def _write(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    temporary.replace(path)
    return path


def _sanitize_export(value,source_paths):
    """Remove local paths from every nested review-package field."""
    if isinstance(value,dict):
        return {key:_sanitize_export(item,source_paths) for key,item in value.items()
                if key not in ('local_path','source_path')}
    if isinstance(value,list):return [_sanitize_export(item,source_paths) for item in value]
    if not isinstance(value,str):return value
    text=value
    # Longest first prevents a directory prefix from masking a full source.
    for path,source_id in sorted(source_paths.items(),key=lambda item:-len(item[0])):
        text=text.replace(path,'source:'+source_id)
        text=text.replace(path.replace('\\','/'),'source:'+source_id)
    return WINDOWS_PATH.sub('[redacted-local-path]',text)


def _source_rows(manifest, analysis):
    analyzed={row.get('source_id'):row for row in analysis.get('sources',[])}
    rows=[]
    for source in manifest.get('sources',[]):
        current=analyzed.get(source.get('source_id'),{})
        rows.append(dict(source_id=source.get('source_id'),side=source.get('side'),
            format=current.get('format') or source.get('format'),status=current.get('status','not_analyzed'),
            container_member=current.get('archive_member'),
            byte_size=source.get('size_bytes',source.get('byte_size')),content_sha256=source.get('sha256'),
            capabilities=current.get('fact_capabilities') or current.get('capabilities') or {},
            quality_gaps=current.get('quality_gaps') or current.get('adapter_caveats') or [],
            error=current.get('error')))
    return rows


def _metric_rows(analysis, manifest):
    associations={row.get('metric_id',row.get('record_id')):row for row in analysis.get('metric_associations',[])}
    source_by_trace={}
    for source in manifest.get('sources',[]):
        path=Path(source.get('path',''))
        for key in (source.get('source_id'),path.name,path.stem):
            if key:source_by_trace[str(key)]=source.get('source_id')
    rows=[]
    for metric in analysis.get('metrics',[]):
        association=associations.get(metric.get('metric_id',metric.get('record_id')),{})
        trace_ids=[location.get('trace_id') for location in association.get('locations',[]) if location.get('status')=='matched']
        rows.append(dict(record_id=metric.get('record_id'),side=metric.get('side'),
            metric_kind=metric.get('metric_kind'),metric_definition_id=metric.get('metric_definition_id'),
            definition_revision=metric.get('definition_revision'),count=metric.get('count'),
            measurement=metric.get('measurement'),scope=metric.get('scope') or {},
            locations=metric.get('locations') or [],association_status=association.get('status','unmatched'),
            association_reason=association.get('reason'),
            matched_source_ids=sorted({source_by_trace[t] for t in trace_ids if t in source_by_trace})))
    return rows


def _fact_rows(analysis):
    from ..analysis.model_candidates import separate_llm_candidates
    rows=[]
    for finding in analysis.get('findings',[]):
        finding=separate_llm_candidates(finding)
        result=finding.get('result') or {};hypotheses=finding.get('hypotheses') or [{}];hypothesis=hypotheses[0]
        rows.append(dict(observation_id=finding.get('observation_id'),source_id=finding.get('source_id'),
            trace_id=finding.get('trace_id'),side=finding.get('side'),metric_id=finding.get('metric_id'),
            metric_kind=finding.get('metric_kind'),thread_id=finding.get('thread_id'),
            start_ns=finding.get('start_ns'),end_ns=finding.get('end_ns'),scope=finding.get('scope') or {},
            selected=bool((finding.get('selection') or {}).get('selected')),
            analysis_depth=finding.get('analysis_depth'),fact_status=result.get('status'),
            completed_coverage=result.get('completed_coverage'),quality_gaps=result.get('quality_gaps') or [],
            hypothesis=dict(mechanism=hypothesis.get('mechanism'),status=hypothesis.get('status'),
                            reason=hypothesis.get('reason'),function=hypothesis.get('function'),
                            source=hypothesis.get('source'),
                            causal_qualifier=hypothesis.get('causal_qualifier'),
                            impact_caliber=hypothesis.get('impact_caliber')),
            hypotheses=[dict(mechanism=row.get('mechanism'),status=row.get('status'),
                             reason=row.get('reason'),cause=row.get('cause'),function=row.get('function'),
                             source=row.get('source'),rank=row.get('rank'),
                             causal_qualifier=row.get('causal_qualifier'),
                             impact_caliber=row.get('impact_caliber'),impact_ms=row.get('impact_ms'))
                        for row in hypotheses],
            evidence_refs=finding.get('evidence_refs') or [],comparison=finding.get('comparison') or {}))
        if finding.get('llm_candidates'):rows[-1]['llm_candidates']=finding['llm_candidates']
    return rows


def _group_rows(analysis):
    return [dict(group_id=g.get('group_id',g.get('id')),mechanism=g.get('mechanism'),cause=g.get('cause'),
        status=g.get('status'),member_count=g.get('member_count'),affected_count=g.get('affected_count'),
        observation_ids=g.get('observation_ids') or [],selected_features=g.get('selected_features') or g.get('signature'),
        excluded=g.get('excluded') or [],counterexamples=g.get('counterexamples') or [],
        evidence_level=g.get('evidence_level'),feature_selection=g.get('feature_selection') or [],
        distance_rule=g.get('distance_rule'),distance_threshold=g.get('distance_threshold'),
        outlier=bool(g.get('outlier'))) for g in analysis.get('groups',[])]


def _unknown_rows(sources, metrics, facts, analysis):
    rows=[]
    for source in sources:
        if source['status']!='observed' or source['quality_gaps']:
            rows.append(dict(kind='source',id=source['source_id'],status=source['status'],
                             reasons=source['quality_gaps'] or [source.get('error') or 'not_observed']))
    for metric in metrics:
        if metric['association_status']!='matched':
            rows.append(dict(kind='metric',id=metric['record_id'],status=metric['association_status'],
                             reasons=[metric.get('association_reason') or 'unmatched']))
    for fact in facts:
        hypothesis=fact['hypothesis']
        if hypothesis.get('status')!='supported' or fact['quality_gaps']:
            rows.append(dict(kind='observation',id=fact['observation_id'],
                status=hypothesis.get('status') or fact.get('fact_status') or 'unknown',
                reasons=fact['quality_gaps'] or [hypothesis.get('reason') or 'not_explained']))
    for limitation in analysis.get('limitations',[]):
        rows.append(dict(kind='batch_limitation',id=limitation,status='unverified',reasons=[limitation]))
    return rows


def _feedback_category(row):
    tokens=' '.join(str(value).lower() for value in ([row.get('expected'),row.get('actual')]+list(row.get('quality_flags') or [])))
    if any(token in tokens for token in ('missing_field','invalid_unit','identity_mismatch','metric_definition','contract')):
        return 'contract_problem'
    if any(token in tokens for token in ('unsupported_format','parse_error','event_mapping','clock','adapter')):
        return 'adapter_problem'
    if any(token in tokens for token in ('timeout','memory','slow','latency','performance')):
        return 'performance_problem'
    return 'algorithm_problem'


def classify_feedback(payload, valid_source_ids, valid_observation_ids):
    if payload is None:return []
    if not isinstance(payload,dict) or payload.get('schema') not in (None,FEEDBACK_SCHEMA):
        raise ValueError('feedback: expected object with schema '+FEEDBACK_SCHEMA)
    records=payload.get('records')
    if not isinstance(records,list):raise ValueError('feedback.records: expected array')
    output=[]
    for index,row in enumerate(records):
        if not isinstance(row,dict):raise ValueError('feedback.records[%d]: expected object' % index)
        source_id=row.get('source_id');observation_id=row.get('observation_id')
        if source_id is not None and source_id not in valid_source_ids:
            raise ValueError('feedback.records[%d].source_id: unknown source' % index)
        if observation_id is not None and observation_id not in valid_observation_ids:
            raise ValueError('feedback.records[%d].observation_id: unknown observation' % index)
        if not source_id and not observation_id:
            raise ValueError('feedback.records[%d]: source_id or observation_id required' % index)
        item=dict(row);item['feedback_id']=str(row.get('feedback_id') or stable_id('feedback',[source_id,observation_id,index,row]))
        item['classification']=_feedback_category(row);output.append(item)
    return output


def _feedback_reproductions(feedback_rows,facts):
    """Build bounded, path-free inputs for reproducing each reported mismatch."""
    by_observation={row.get('observation_id'):row for row in facts}
    output=[]
    for row in feedback_rows:
        fact=by_observation.get(row.get('observation_id')) or {}
        interval=None
        if fact:
            interval=dict(source_id=fact.get('source_id'),trace_id=fact.get('trace_id'),
                          thread_id=fact.get('thread_id'),start_ns=fact.get('start_ns'),
                          end_ns=fact.get('end_ns'),metric_id=fact.get('metric_id'))
        payload=dict(feedback_id=row['feedback_id'],classification=row['classification'],
            source_id=row.get('source_id') or fact.get('source_id'),
            observation_id=row.get('observation_id'),interval=interval,
            expected=row.get('expected'),actual=row.get('actual'),
            quality_flags=list(row.get('quality_flags') or []))
        payload['reproduction_id']=stable_id('reproduction',payload)
        output.append(payload)
    return output


def build_reconciliation(run_dir, output=None, feedback=None):
    run=Path(run_dir).resolve();manifest_path=run/'import.json';analysis_path=run/'analysis.json'
    if not manifest_path.is_file():raise FileNotFoundError('run import manifest not found: '+str(manifest_path))
    if not analysis_path.is_file():raise FileNotFoundError('run analysis result not found: '+str(analysis_path))
    from .result_store import ResultReader
    manifest=_read(manifest_path);reader=ResultReader(analysis_path)
    analysis=reader.read_metadata();analysis['findings']=reader.iter_findings()
    sources=_source_rows(manifest,analysis);metrics=_metric_rows(analysis,manifest);facts=_fact_rows(analysis)
    feedback_payload=_read(feedback) if feedback else None
    feedback_rows=classify_feedback(feedback_payload,{r['source_id'] for r in sources},{r['observation_id'] for r in facts})
    reproductions=_feedback_reproductions(feedback_rows,facts)
    package=dict(schema=SCHEMA,run_id=analysis.get('run_id') or manifest.get('run_id'),
        engine=analysis.get('engine'),analysis_status=analysis.get('status'),
        acceptance_status=analysis.get('acceptance_status'),comparison_contract=analysis.get('comparison_contract') or {},
        sources=sources,external_inputs=metrics,fact_intervals=facts,ledgers=analysis.get('ledgers') or {},
        mechanism_groups=_group_rows(analysis),investigation_decisions=analysis.get('decisions') or [],
        unknown_ranges=_unknown_rows(sources,metrics,facts,analysis),stage_metrics=analysis.get('stage_metrics') or [],
        elapsed_ms=analysis.get('elapsed_ms'),coverage=analysis.get('coverage') or {},
        fragment_inventory=analysis.get('fragment_inventory') or {},
        grouping_coverage=analysis.get('grouping_coverage') or {},limitations=analysis.get('limitations') or [],
        io_conversion=analysis.get('io_conversion') or {},codrax=analysis.get('codrax') or {},
        feedback=feedback_rows,feedback_reproductions=reproductions,
        privacy_boundary='contains derived facts and stable source identities; excludes raw Trace payloads, source paths and credentials')
    source_paths={str(Path(row['path']).resolve()):row['source_id'] for row in manifest.get('sources',[])
                  if row.get('path') and row.get('source_id')}
    package=_sanitize_export(package,source_paths)
    destination=Path(output).resolve() if output else run/'reconciliation.json';_write(destination,package)
    return dict(output=str(destination),schema=SCHEMA,run_id=package['run_id'],sources=len(sources),
        external_inputs=len(metrics),fact_intervals=len(facts),mechanism_groups=len(package['mechanism_groups']),
        unknown_ranges=len(package['unknown_ranges']),feedback_records=len(feedback_rows),
        feedback_reproductions=len(reproductions))
