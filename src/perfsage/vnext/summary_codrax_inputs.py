"""Readable navigation over unchanged saved facts; no difference attribution."""
from collections import defaultdict
import json
import os
from pathlib import Path

from perfsage.report_recovery import atomic_json
from .artifact_io import write_text_chunks
from .contracts import stable_id


TRACE_METADATA_SCHEMA = 'codrax-trace-source-metadata/1'
TRACE_PLATFORMS = {'donghu':'harmony_hitrace', 'harmony':'harmony_hitrace',
                   'android':'android_atrace', 'generic':'generic_ftrace'}


def trace_context(source, configuration):
    """Translate declared source/environment metadata, never inspect Trace names."""
    from .platform_scope import source_platform
    selected = source_platform(configuration, source)
    context = dict(frame_platform=selected, source_format=source.get('format'))
    platform, flavor = source.get('trace_platform'), source.get('trace_flavor')
    platform = None if platform == 'auto' else platform
    flavor = None if flavor == 'auto' else flavor
    if platform or flavor:
        if platform and platform not in TRACE_PLATFORMS:
            raise ValueError('unsupported declared Trace platform: ' + str(platform))
        if flavor and flavor not in set(TRACE_PLATFORMS.values()):
            raise ValueError('unsupported declared Trace flavor: ' + str(flavor))
        if platform and flavor and TRACE_PLATFORMS[platform] != flavor:
            raise ValueError('declared Trace platform and flavor conflict')
        return dict(context, **({'platform':platform} if platform else {}),
                    trace_flavor=flavor or TRACE_PLATFORMS[platform], authority='source_metadata')
    if selected == 'aosp' and source.get('analysis_platform') == 'aosp' and configuration.get('frame_platform') == 'guest':
        return dict(context, platform='android', trace_flavor=TRACE_PLATFORMS['android'],
                    authority='native_application_platform_detection')
    if selected == 'auto':
        detection = source.get('application_platform_detection') or {}
        if detection.get('android_runtime_observed') and detection.get('android_application_environment') == 'guest':
            return dict(context, platform='donghu', trace_flavor=TRACE_PLATFORMS['donghu'],
                        authority='native_application_platform_detection')
    if source.get('format') in ('openharmony_sys', 'openharmony_sys_export'):
        platform, authority = ('donghu' if selected == 'guest' else 'harmony'), 'source_format'
    elif selected in ('guest', 'harmony'):
        platform, authority = ('donghu' if selected == 'guest' else 'harmony'), 'explicit_analysis_environment'
    else:
        # AOSP application frames may run on a Harmony host; neither their
        # names nor a plain-text container declares scheduler semantics.
        return context
    return dict(context, platform=platform, trace_flavor=TRACE_PLATFORMS[platform], authority=authority)


def write_trace_metadata(directory, traces):
    """Bind known semantics only to physically delivered files, independently."""
    declarations = {}
    for trace in traces:
        context = trace.get('trace_context') or {}
        semantics = {k:context[k] for k in ('platform', 'trace_flavor') if context.get(k)}
        if not semantics:
            continue
        paths = [trace.get('full_text_path')]
        paths.extend(w['text']['path'] for w in trace.get('operation_windows') or [])
        for value in paths:
            if not value:
                continue
            path = str(Path(value).resolve())
            identity = os.path.normcase(path)
            previous = declarations.get(identity)
            if previous and any(k in previous and previous[k] != v for k,v in semantics.items()):
                raise ValueError('conflicting Trace metadata for physical source: ' + path)
            declarations[identity] = dict(previous or dict(path=path), **semantics)
    if not declarations:
        return None
    path = Path(directory)/'trace-source-metadata.json'
    atomic_json(path, dict(schema=TRACE_METADATA_SCHEMA,
        sources=[declarations[k] for k in sorted(declarations)]), ensure_ascii=False, indent=2)
    return str(path)


def _root_comparisons(operations, rows, index, check, evidence, coverage, evidence_path):
    """Organize saved native projections and references, never infer a cause."""
    from .summary_statistics import SavedStatistics, cause_ref, root_group_ref
    facts = {entry['source_id']:entry['facts_path'] for entry in index}
    sources = {entry['source_id']:entry for entry in index}
    observations = {row['observation_id']:(row, None) for row in rows if row.get('observation_id')}
    for row in rows:
        baseline = row.get('baseline') or {}
        identity = baseline.get('observation_id')
        if identity and identity not in observations:
            observations[identity] = (dict(baseline, side='baseline', metric_kind='jank_reference',
                conclusions=baseline.get('analysis_results') or []), row)
    for operation in operations:
        statistics = SavedStatistics(check)
        if operation.get('has_baseline', True):
            statistics.set_baseline_scope(operation)
        for row in rows:
            check()
            if row.get('operation_id') == operation['operation_id']:
                statistics.add(row)
        coverage[operation['operation_id']] = statistics.baseline_coverage()
        for group, refs in statistics.groups.items():
            check()
            projected = statistics.display_groups(list(refs))[0]
            values = projected['statistics']
            def side(value):
                return dict(affected_frames=value['target_frames'], known_impact_ns=value['target_ns'],
                    **({key:value[key] for key in ('unquantified_roots',) if key in value}))
            first = len(evidence) + 1
            evidence.append(dict(record_kind='root_variants', operation_id=operation['operation_id'],
                root_group_ref=group,
                saved_root_variants=[{key:statistics.roots[ref].get(key)
                    for key in ('ref','name','function','caliber','status','qualifier')} for ref in refs],
                target_variant_statistics=[dict(name=v['name'], function=v['function'], **side(v))
                    for v in values.get('roots',[])]))
            frames = {member['index'] for ref in refs
                for member in statistics.roots[ref]['members'].values()}
            for ref, frame in statistics.observations.items():
                if frame not in frames:
                    continue
                check()
                row, parent = observations.get(ref, ({}, None))
                scope = statistics.known[ref]
                source = sources.get(scope.get('source_id')) or {}
                assertions = [cause_ref(c) for c in row.get('conclusions',[]) if root_group_ref(c)==group]
                role = ('paired_baseline_reference' if row.get('metric_kind')=='jank_reference'
                    else 'baseline_analysis' if scope.get('side')=='baseline' else 'target_analysis')
                evidence.append(dict(record_kind='root_evidence', operation_id=operation['operation_id'],
                    root_group_ref=group, observation_id=ref, **scope, evidence_role=role,
                    relation='asserts_root_group' if assertions else 'same_frame_other_analysis',
                    asserted_cause_refs=assertions, execution_label=source.get('execution_label'),
                    facts_path=facts.get(parent.get('source_id') if parent else scope.get('source_id')),
                    **(dict(embedded_baseline_of=parent['observation_id']) if parent else {})))
            yield dict(record_kind='root_comparison', operation_id=operation['operation_id'],
                root_group_ref=group, target=side(values), baseline=side(values['baseline_comparison']),
                frame_delta=values['baseline_comparison']['frame_delta'], title=projected['title'],
                evidence=dict(path=str(evidence_path), first_line=first, last_line=len(evidence)))


def write_inputs(directory, operations, sources, traces, rows, coverages, question, check):
    by_source = defaultdict(list)
    for row in rows:
        check()
        by_source[row.get('source_id')].append(row)
    source_map = {s['source_id']: s for s in sources}
    trace_map = {t['source_id']: t for t in traces}
    execution_labels = {identity:'执行 '+str(i) for i,identity in enumerate(sorted({s['test_case_execution_id']
        for s in sources if s.get('test_case_execution_id')}),1)}
    index = []
    for source_id in dict.fromkeys([*source_map, *by_source]):
        check()
        source = source_map.get(source_id) or {}
        facts = by_source.get(source_id) or []
        path = directory/'source-facts'/(stable_id('source', source_id)+'.jsonl')
        header = dict(record_kind='header', source_id=source_id,
            side=source.get('side'), test_case=source.get('test_case_name'),
            execution_id=source.get('test_case_execution_id'),
            execution_label=execution_labels.get(source.get('test_case_execution_id')),
            original_trace_sha256=source.get('sha256'),
            record_count_semantics='Saved records, not independent frames or captures; paired baseline references may repeat.')
        write_text_chunks(path, lambda facts=facts, header=header:
            (json.dumps(row, ensure_ascii=False)+'\n' for row in [header, *facts]))
        index.append(dict(source_id=source_id, side=source.get('side'),
            test_case=source.get('test_case_name'), execution_id=source.get('test_case_execution_id'),
            execution_label=execution_labels.get(source.get('test_case_execution_id')),
            original_trace_sha256=source.get('sha256'),
            facts_path=str(path), saved_record_count=len(facts),
            operation_ids=list(dict.fromkeys(r.get('operation_id') for r in facts)),
            trace=trace_map.get(source_id)))
    index_path = directory/'facts-index.jsonl'
    write_text_chunks(index_path, lambda:
        (json.dumps(dict(record_kind='source_facts', **row), ensure_ascii=False)+'\n' for row in index))
    # Native execution projections provide counts. This file only pairs their
    # declared identities with file locations, including zero-jank sources.
    pairs = []
    for operation in operations:
        coverage = coverages[operation['operation_id']]
        for execution in coverage['executions']:
            check()
            members = [row for row in index if row['test_case']==execution['test_case']
                and row['execution_id']==execution['execution_id'] and row['execution_id'] is not None]
            pairs.append(dict(operation_id=operation['operation_id'], **execution,
                execution_label=execution_labels.get(execution['execution_id']),
                sources=[{key:row[key] for key in ('source_id','side','facts_path','trace')} for row in members]))
    pairs_path = directory/'execution-pairs.jsonl'
    write_text_chunks(pairs_path, lambda:
        (json.dumps(row, ensure_ascii=False)+'\n' for row in pairs))
    root_path = directory/'root-comparisons.jsonl'
    root_evidence_path = directory/'root-evidence.jsonl'
    evidence, root_coverage = [], {}
    write_text_chunks(root_path, lambda:
        (json.dumps(row, ensure_ascii=False)+'\n' for row in
            _root_comparisons(operations, rows, index, check, evidence, root_coverage, root_evidence_path)))
    write_text_chunks(root_evidence_path, lambda:
        (json.dumps(row, ensure_ascii=False)+'\n' for row in evidence))
    counts = {side:len([s for s in sources if s.get('side')==side]) for side in ('target','baseline')}
    metadata_path = write_trace_metadata(directory, traces)
    briefing = dict(schema='summary-investigation-inputs/3-evidence-roles', question=question,
        investigation_guidance=dict(start='Read root-comparisons.jsonl first: compare each saved root group within the authorized corresponding operations, then independently choose the material differences and evidence gaps.',
            trace_followup='Autonomously query Trace for a specific evidence gap that may change the assessment; rechecking every existing root is unnecessary.',
            organization='One investigation per operation covers all roots. Root groups organize the answer; they do not prescribe causal decisions or forbid investigating shared chains and newly discovered issues.',
            equal_counts='Equal total frame counts do not establish equal root composition, impact, frame work or inter-frame timing. Compare these before concluding no observable difference.',
            reuse='Reuse read execution facts, query results and previous operation originals across stages.',
            finish='When evidence supports an answer, deliver it with remaining unknowns. Investigation choices and clue adoption remain yours.'),
        source_counts=counts, source_count_semantics='Registered Trace sources by side, not saved frame records or application views.',
        trace_platform_semantics='Trace platform/flavor declares the source scheduler environment; frame_platform only identifies application-frame selection. Apply metadata per physical path, including bounded/full source variants; undeclared sources remain independent.',
        root_statistics_semantics='Root comparisons preserve the native report projection, including frame deduplication across analysis and paired-reference records. They are saved analysis statistics, not a host conclusion about runtime changes. Overlapping groups must not be added.',
        evidence_roles=dict(target_analysis='Saved target analysis record.',
            baseline_analysis='Saved independent baseline analysis record.',
            paired_baseline_reference='Saved baseline reference attached to frame comparison; may describe the same physical frame differently from independent baseline analysis. Retain both; do not infer runtime change from a label difference alone.'),
        evidence_relations=dict(asserts_root_group='This observation contains a cause in this root group.',
            same_frame_other_analysis='Another saved analysis of the same frame; it does not assert this root group.'),
        operation_baseline_root_fact_coverage=root_coverage,
        coverage_semantics='Operation-level availability of baseline root facts, not the affected-frame count of any one root group.',
        file_identity_semantics='original_trace_sha256 identifies the registered original file; operation_windows.text.delivered_sha256 identifies the actual delivered clip bytes when available. Neither unequal original hashes nor equal clip hashes alone establish capture provenance or a performance difference.',
        version_labels=dict(target='target', baseline='baseline',
            note='These are registered comparison sides. Trace filename version strings are not authoritative version labels.'),
        operations=[{key:op.get(key) for key in ('operation_id','app_name','test_scene_name',
            'atom_scene_operation','has_baseline','target_count','baseline_count','frame_count_delta')} for op in operations],
        native_execution_statistics={key:{k:v for k,v in value.items() if k!='executions'} for key,value in coverages.items()},
        read_next=dict(root_comparisons=str(root_path),root_evidence=str(root_evidence_path),execution_pairs=str(pairs_path),source_facts_index=str(index_path),
            trace_and_optional_points=str(directory/'navigation.jsonl'),all_saved_facts=str(directory/'facts.jsonl')),
        investigation_note='Counts and optional point observations are reference data. Independently decide the differences, causes, representative executions and whether to use any clue. No host causal conclusion is supplied.')
    path = directory/'briefing.json'
    atomic_json(path, briefing, ensure_ascii=False, indent=2)
    from .summary_frame_comparisons import write_catalog
    frame_inputs = {}
    try:
        frame_inputs['frame_comparison_input_path'] = str(write_catalog(directory, operations, sources, rows, index, check))
    except (ValueError, OSError) as error:
        # Optional frame-view transport must not suppress the operation summary.
        frame_inputs['frame_comparison_diagnostics'] = [dict(step='frame_comparison_input', error=str(error))]
    return dict(briefing_path=str(path), facts_index_path=str(index_path), execution_pairs_path=str(pairs_path),
        root_comparisons_path=str(root_path),root_evidence_path=str(root_evidence_path),
        **(dict(trace_source_metadata_path=metadata_path) if metadata_path else {}),
        **frame_inputs)
