"""Durable links for cited summary facts, scoped to the containing run and platform."""
from .contracts import stable_id


def operation_key(row):
    name = row.get('atom_scene_operation')
    return stable_id('operation', (row.get('app_name'), row.get('test_scene_name'), name.rstrip() if name else name))


def with_supplemental_operations(overview):
    """Expose extra work to report readers only, without changing version synthesis inputs."""
    if not overview.get('supplemental_operations'):
        return overview
    visible = dict(overview)
    extra = {item['operation_id']: item for item in visible.pop('supplemental_operations')}
    comparison = overview['operation_comparison']
    rows = []
    for row in comparison['rows']:
        item = extra.get(operation_key(row))
        if item and not row.get('agent_analysis') and not (row.get('operation_evidence') or {}).get('operation_summary'):
            row = dict(row, supplemental_analysis=True, operation_evidence=item['operation_evidence'])
            if 'operation_statistics' in item:
                row['operation_statistics'] = item['operation_statistics']
            if analysis := item.get('agent_analysis'):
                row['agent_analysis'] = {k:v for k,v in analysis.items() if k in (
                    'status','synthesis_status','summary_architecture','frame_comparisons','frame_decisions',
                    'comparison_coverage','conclusion','summary','html')}
        rows.append(row)
    visible['operation_comparison'] = dict(comparison, rows=rows)
    return visible


def operation_counts(row, *, single=False):
    """Shared by the live decision tools and the authorized saved-report readers."""
    counts = dict(raw_target=row.get('target_count'))
    if single:
        return counts
    coverage = ((row.get('operation_statistics') or {}).get('comparison_coverage')
                or (row.get('agent_analysis') or {}).get('comparison_coverage') or {})
    common = coverage.get('common_executions')
    delta = coverage.get('comparable_frame_count_delta')
    return dict(counts, raw_baseline=row.get('baseline_count'), common_executions=common,
                comparable_delta=delta if type(delta) is int and common != 0 else None,
                excluded_frames=coverage.get('excluded_test_execution_frames'))


def count_summary(row, counts):
    """Report only saved differences. Never derive ownership or duration from row labels."""
    parts=[]
    if counts['raw_target'] is not None and counts['raw_baseline'] is not None:
        raw=f"原始丢帧记录基线 {counts['raw_baseline']} 帧，目标 {counts['raw_target']} 帧"
        if row.get('frame_count_delta') is not None:
            raw+=f"，原始差值 {row['frame_count_delta']:+d} 帧"
        parts.append(raw+'。')
    common=counts['common_executions']
    if counts['excluded_frames']:
        parts.append(f"按执行范围排除 {counts['excluded_frames']} 帧。")
    if counts['comparable_delta'] is not None:
        if common:
            parts.append(f'共同执行 {common} 次，')
        delta=counts['comparable_delta']
        direction='减少' if delta<0 else '增加' if delta>0 else '持平'
        parts.append(f"同次操作丢帧差值 {delta:+d} 帧，丢帧数{direction}。")
    else:
        parts.append('双方没有相同的执行 ID。' if common==0 else '缺少同次操作的计数。')
    return ''.join(parts)


def cited_items(row):
    """Expose only operation items bound to the same input revision and scope."""
    revision = (row.get('operation_evidence') or {}).get('operation_summary') or {}
    ir = revision.get('finding_ir') or {}
    if not ir or revision.get('validation_warning') or ir['input_id'] != revision.get('input_id'):
        return
    key = operation_key(row)
    for i, (item, link) in enumerate(zip(revision['items'], ir['items'])):
        if (link.get('finding_id') and item['refs'] == link['refs'] and link['refs']
                and all(ir['bindings'][ref]['operation_id'] == key for ref in link['refs'])):
            yield i, item, link


def version_overview_gap(facts, refs, operations):
    """Check scope against inspected facts, not against the full planning index."""
    available={f['operation'] for f in facts.values()}
    cited={facts[r]['operation'] for r in refs}
    if len(available)>1 and len(cited)<2:
        return 'version overview must cite evidence from at least two operations'
    if operations:
        cases={label:(op.get('app'),op['case']) for label in available
               if (op:=operations.get(label)) and op.get('case')}
        if len(set(cases.values()))>1 and len({cases[k] for k in cited if k in cases})<2:
            return 'version overview must cite evidence from at least two cases'


def version_index_entry(fact):
    """Size and send the same searchable index. Details are delivered on request."""
    return {k:fact[k] for k in (
        'operation','kind','name','title','point','metric','scope','caliber','topic','milestone_scope',
        'affected','difference','recorded_impact_delta','side','priority','platform','layer','faster_total',
        'root_cause','function','function_group_ids','vsync_id','vsync','target_vsync','matched_baseline_vsync',
        'source','explanation','components','priority_basis')
        if k in fact}


def evidence_id(operation_id, fact):
    # Local aliases and the display label are not provenance. Values and scope are.
    return stable_id('evidence', (operation_id, {k:v for k,v in fact.items()
                                                if k not in ('allowed_claims', 'operation')}))


def bind_findings(summary, facts, input_id, *, operation_id=None, sources=None):
    """Keep only cited facts. Version sources refer to the exact saved operation revision."""
    bindings = {}
    findings = []
    for entry in (summary['overview'], *summary['items']):
        refs = list(entry.get('refs', ()))
        for ref in refs:
            if ref in bindings:
                continue
            fact = facts[ref]
            if sources is not None:
                bindings[ref] = sources[ref]
                continue
            binding = dict(evidence_id=evidence_id(operation_id, fact), operation_id=operation_id)
            if ref.startswith('T'):
                binding['supplemental_ref'] = ref
            else:
                binding['fact'] = fact
            bindings[ref] = binding
        identities = [bindings[r]['evidence_id'] for r in refs]
        item = dict(refs=refs)
        if entry.get('attribution'):
            item['attribution']=entry['attribution']
        if identities:
            item['finding_id'] = stable_id('finding', (operation_id, identities[0], sorted(identities[1:]),
                                                       entry.get('scope'), entry.get('claim')))
        if sources is not None:
            item['text'] = entry['text']
        findings.append(item)
    return dict(schema='summary-findings/1', input_id=input_id, bindings=bindings,
                overview=findings[0], items=findings[1:])


def version_source(row, fact):
    """Only link back to an operation item if the saved evidence actually matches."""
    operation_id = operation_key(row)
    revision = (row.get('operation_evidence') or {}).get('operation_summary') or {}
    identity = evidence_id(operation_id, fact)
    source = dict(operation_id=operation_id, input_id=revision.get('input_id'), evidence_id=identity)
    ir = revision.get('finding_ir')
    if ir and ir['input_id'] == source['input_id']:
        refs = [ref for ref,binding in ir['bindings'].items() if binding['evidence_id']==identity]
        if refs:
            source['operation_refs'] = refs
            source['finding_ids'] = [item['finding_id'] for item in ir['items']
                                     if any(ref in refs for ref in item['refs'])]
            return source
    # Legacy reports and facts newly read during synthesis have no earlier local alias.
    source['fact'] = fact
    return source


def resolve_source(row, source):
    """Resolve a version citation without re-enumerating or reopening Trace data."""
    if operation_key(row) != source['operation_id']:
        return None
    revision = (row.get('operation_evidence') or {}).get('operation_summary') or {}
    if revision.get('input_id') != source['input_id']:
        return None
    if 'fact' in source:
        return source['fact']
    ir = revision.get('finding_ir')
    if not ir or ir['input_id'] != source['input_id']:
        return None
    binding = ir['bindings'].get(source['operation_refs'][0])
    if not binding or binding['evidence_id'] != source['evidence_id']:
        return None
    if 'supplemental_ref' in binding:
        return revision.get('supplemental_evidence', {}).get(binding['supplemental_ref'])
    return binding['fact']
