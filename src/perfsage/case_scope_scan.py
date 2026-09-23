"""Lightweight trial/operation scans. No provider calls or causal claims."""
from collections import defaultdict
from dataclasses import asdict
import logging
from statistics import median

from .analysis_state import fingerprint
from .diagnosis_orchestrator import _frame_key
from .analysis_intervals import locate_frames
from .analysis_directions import scan_directions, evidence_routes
from .dependency_scheduler import DependencyTask, run_dependencies
from .interval_findings import interval_findings

LOGGER = logging.getLogger('perfsage.pipeline')


def scan_reusable(scan):
    """Retry transient computation failures, while retaining stable fallbacks."""
    return scan is not None and not any(
        s.get('distribution_comparison', {}).get('status') == 'error'
        for s in scan.get('scopes', []))


def scope_key(row):
    return tuple(str(row.get(k, '')) for k in
                 ('app_name', 'test_scene_name', 'test_scene_trial_id', 'operation_ordinal'))


def population_key(row):
    """Same execution and canonical operation, independent of side-local ordinals."""
    from .operation_normalization import canonical_operation_name
    name=canonical_operation_name(row.get('atom_scene_operation'))
    return scope_key(row)[:3]+(('name',name) if name else ('ordinal',scope_key(row)[3]),)


def scope_indexes(data, tables=('frames', 'jank', 'events', 'operations')):
    """Associate logical operations within a case/execution, not by Trace time.

    Canonical names survive side-local ordinal shifts and source fragments.
    Never cross application, case or execution boundaries.
    Rows retain their original identity for provider requests and frame matching.
    """
    indexes = {}
    for side in ('target', 'baseline'):
        for table in tables:
            groups = defaultdict(list)
            for row in data.get(side+'_'+table, []):
                groups[scope_key(row)].append(row)
            indexes[side+'_'+table] = groups
    references={table:defaultdict(list) for table in tables}
    baseline_identity={scope_key(r):population_key(r) for r in data.get('baseline_frames',[])}
    for table in tables:
        for row in data.get('baseline_'+table,[]):
            identity=population_key(row) if row.get('atom_scene_operation') else baseline_identity.get(scope_key(row),population_key(row))
            references[table][identity].append(row)
    targets=dict(indexes.get('target_operations',{}))
    targets.update(indexes['target_frames'])
    for key, rows in targets.items():
        identities={population_key(r) for r in rows}
        for table in tables:
            indexes['baseline_'+table][key]=[r for identity in identities for r in references[table].get(identity,[])]
    return indexes


def frame_presence_findings(data):
    """Describe one-sided absence only inside a target operation's scope."""
    from .problem_impact import estimate_impact
    indexes=scope_indexes(data)
    findings=[]
    for key in sorted(set(indexes['target_frames']) | set(indexes['target_operations'])):
        t=indexes['target_frames'].get(key,[])
        b=indexes['baseline_frames'].get(key,[])
        if bool(t)==bool(b):
            continue
        anchor=(t or indexes['target_operations'][key])[0]
        scope=dict(zip(('app_name','test_scene_name','test_scene_trial_id','operation_ordinal'),key))
        scope['atom_scene_operation']=population_key(anchor)[-1][1]
        counts={'target':len(t),'baseline':len(b)}
        missing='baseline' if not b else 'target'
        findings.append(dict(problem_id=fingerprint(['operation_frame_presence_v1',population_key(anchor),missing]),
            scope=scope,result_type='phenomenon',observation_kind=missing+'_no_frames',
            title=scope['atom_scene_operation']+('：目标有绘帧，基线无绘帧记录' if not b else '：目标无绘帧记录，基线有绘帧'),
            frame_presence_evidence=dict(counts,missing_side=missing,causal_claim=False),
            impact=estimate_impact([_frame_key(r) for r in t if _frame_key(r) in data['target_jank_keys']],[],'difference'),evidence=[],root_causes=[],
            action='核对该操作是否执行到位及帧采集是否完整；执行和采集正常时，排查应用未绘帧的原因。',
            operation_comparison=dict(basis='whole_operation',paired_frames=False,causal_claim=False,
                metrics=[dict(label='绘帧数量',unit='帧',target_values=[len(t)],baseline_values=[len(b)])])))
    return findings


def scoped_scan(reader, data, direction_policy=None, *, executor=None):
    indexes = scope_indexes(data)
    if executor is not None:
        tasks=[]
        def scan_one(selected, key):
            state=getattr(reader,'state',None)
            target_keys={_frame_key(r) for r in selected['target_frames']}
            from .distribution_analysis import backend_identity, ALGORITHM_VERSION
            statistical_identity=backend_identity() if selected.get('operation_first') and reader.analysis_mode=='difference' else None
            cache_key=fingerprint(['independent_scope_scan_population_v7_state_first',ALGORITHM_VERSION,statistical_identity,key,reader.analysis_mode,
                asdict(direction_policy) if direction_policy is not None else None,
                {name:selected[name] for name in indexes},
                {k:m for k,m in selected['matches'].items() if k in target_keys}])
            cached=state.get(cache_key) if state is not None else None
            if scan_reusable(cached):
                LOGGER.info('stage=scope_scan status=cache_hit scope=%s',key)
                return cached
            result=scoped_scan(reader,selected,direction_policy)
            if state is not None and scan_reusable(result):
                state.put(cache_key,result)
            return result
        for key in sorted(indexes['target_frames']):
            selected=dict(data)
            for name,groups in indexes.items():
                selected[name]=groups.get(key,[])
            task_id=fingerprint(['scan_scope',key])
            tasks.append(DependencyTask(task_id,
                lambda inputs, selected=selected, key=key: scan_one(selected,key)))
        scan_ids=tuple(t.task_id for t in tasks)
        def combine(inputs):
            summaries=[s for key in scan_ids for s in inputs[key]['scopes']]
            hypotheses=[h for key in scan_ids for h in inputs[key]['hypotheses']]
            return {'scopes':summaries,'hypotheses':sorted(hypotheses,
                key=lambda h:(-len(h['impact_candidate_frame_keys']),h['hypothesis_id']))}
        tasks.append(DependencyTask('combine_scopes',combine,scan_ids))
        results=run_dependencies(tasks,executor,scope=data.get('scope'))
        if results['combine_scopes']['status']!='completed':
            failures={k:{f:v for f,v in r.items() if f!='result'} for k,r in results.items() if r['status']!='completed'}
            raise RuntimeError('scope scan incomplete: '+str(failures))
        return results['combine_scopes']['result']
    summaries, hypotheses = [], []
    for key, rows in sorted(indexes['target_frames'].items()):
        local = dict(data)
        for side in ('target', 'baseline'):
            for table in ('frames', 'jank', 'events', 'operations'):
                local[side + '_' + table] = indexes[side + '_' + table].get(key, [])
            local[side + '_by_key'] = {_frame_key(r): r for r in local[side + '_frames']}
            local[side + '_jank_keys'] = {_frame_key(r) for r in local[side + '_jank']}
        local['matches'] = {k: m for k, m in data['matches'].items()
                            if k in local['target_by_key'] and m['baseline_frame_key'] in local['baseline_by_key']}
        scope = dict(zip(('app_name', 'test_scene_name', 'test_scene_trial_id', 'operation_ordinal'), key))
        summary = {'scope': scope}
        target_locations = {}
        for side in ('target', 'baseline'):
            ordered = sorted(local[side + '_frames'], key=lambda r: r['kernel_time'])
            locations, diagnostics = locate_frames(ordered, local[side + '_events'])
            if side == 'target':
                target_locations = locations
            intervals = [(b['kernel_time']-a['kernel_time'])/1000 for a, b in zip(ordered, ordered[1:])]
            summary[side] = dict(frame_count=len(ordered), jank_count=len(local[side + '_jank']),
                submitted_frames=sum(r.get('is_display') is True for r in ordered),
                submission_unknown_frames=sum(r.get('is_display') not in (True, False) for r in ordered),
                median_interval_ms=median(intervals) if intervals else None,
                max_interval_ms=max(intervals) if intervals else None)
            summary[side]['interval_diagnostics'] = diagnostics
            summary[side]['frame_locations'] = locations
            if data.get('operation_first'):
                from .operation_investigation import summary as population_summary
                summary[side].update(population_summary(ordered,local[side+'_jank']))
        if data.get('operation_first'):
            baseline_available=bool(local['baseline_frames'])
            summary['comparison']={'basis':'same_operation_execution_population',
                'baseline_available':baseline_available,'causal_claim':False,
                'differences':{metric:summary['target'][metric]-summary['baseline'][metric]
                    if baseline_available and summary['target'].get(metric) is not None
                    and summary['baseline'].get(metric) is not None else None
                    for metric in ('frame_count','jank_count','jank_rate','submitted_frames',
                                   'median_duration_ms','p95_duration_ms','p95_interval_ms','observed_span_ms')}}
        if not local['target_jank_keys']:
            summary.update(interval_findings=[], directions=[], investigation_status='statistics_only_no_target_jank')
            summaries.append(summary)
            continue
        summary['investigation_status'] = 'target_jank_priority'
        if data.get('operation_first') and reader.analysis_mode=='difference':
            from .distribution_analysis import duration_finding
            distribution, finding = duration_finding(local,scope,direction_policy)
            summary['distribution_comparison'] = distribution
            summary['distribution_findings'] = [finding] if finding else []
        if data.get('operation_first'):
            from .operation_investigation import directions as operation_directions, seeds as operation_seeds
            directions = operation_directions(local,reader.analysis_mode,direction_policy)
        else:
            directions = scan_directions(local, reader.analysis_mode, direction_policy)
        summary['interval_findings']=interval_findings(local,scope,reader.analysis_mode)
        summary['directions'] = directions
        observations = [] if data.get('operation_first') else reader._observe(local)
        seeds = operation_seeds(local,scope,directions) if data.get('operation_first') else reader._build_hypotheses(observations, local)
        # Interval observations must drive investigation, not only be appended
        # after all investigations have finished. Query both available trees;
        # these locate changes, not proof that the event caused them.
        for finding in ([] if data.get('operation_first') else summary['interval_findings']):
            for fact_type in ('frame_call_tree','frame_wakeup_tree'):
                seeds.append(dict(hypothesis_id=fingerprint([finding['problem_id'],fact_type]),
                    kind='interval_investigation',statement=finding['title'],
                    impact_candidate_frame_keys=finding['impact']['affected_frame_keys'],
                    evidence_plan={'fact_type':fact_type}))
        for d in ([] if data.get('operation_first') else directions):
            if not d['measurements']:
                continue
            seeds.append(dict(hypothesis_id=fingerprint([d['metric'], scope]), kind='measured_direction',
                statement=('%s%s%s' % ('主线程' if d['thread_role']=='main' else '渲染线程', d['label'],
                    ('下降' if d['direction']=='running_supply' else '增加') if reader.analysis_mode=='difference' else '存在帧内开销')),
                impact_candidate_frame_keys=[m['frame_key'] for m in d['measurements']],
                metadata={'metric': d['metric']}, evidence_plan={'fact_type':d['fact_type']},
                direction_evidence=d))
        for h in seeds:
            h['impact_candidate_frame_keys'] = [k for k in h['impact_candidate_frame_keys']
                                               if k in local['target_jank_keys']]
            if not h['impact_candidate_frame_keys']:
                continue
            h['hypothesis_id'] = fingerprint([scope, h['hypothesis_id']])
            h['scope'] = scope
            # Narrow to the observed frame set; no whole-case automatic expansion.
            h['query_frame_keys'] = [k for k in h['impact_candidate_frame_keys']
                                    if k in local['target_jank_keys']]
            if reader.analysis_mode == 'difference' and not data.get('operation_first'):
                h['query_frame_keys'] = [k for k in h['query_frame_keys'] if k in local['matches']]
            # Missing a baseline or merely seeing a label does not justify deep querying.
            if h['kind'] in {'unmatched_jank', 'existing_cause', 'display_loss', 'lifecycle_shape_change'}:
                h['evidence_plan']['fact_type'] = None
            # Split only the location of a finding, never pretend ordinal equality proves a match.
            groups = defaultdict(list)
            for frame in h['impact_candidate_frame_keys']:
                groups[fingerprint(target_locations.get(frame, {}))].append(frame)
            for keys in groups.values():
                location = target_locations.get(keys[0], {})
                narrowed = dict(h, hypothesis_id=fingerprint([h['hypothesis_id'], location]),
                    location=location, impact_candidate_frame_keys=keys,
                    query_frame_keys=[k for k in h['query_frame_keys'] if k in set(keys)])
                # Directions are selected from measured data, not OSS label/category.
                routes = evidence_routes(directions, narrowed['query_frame_keys'])
                if h['kind'] in {'measured_direction','interval_investigation','target_jank_probe'}:
                    kind = h['evidence_plan']['fact_type']
                    routes = {kind: narrowed['query_frame_keys']} if kind and narrowed['query_frame_keys'] else {}
                    if h.get('direction_evidence'):
                        narrowed['direction_evidence'] = dict(h['direction_evidence'],
                            measurements=[m for m in h['direction_evidence']['measurements'] if m['frame_key'] in keys])
                if h['kind'] in {'unmatched_jank', 'existing_cause', 'display_loss', 'lifecycle_shape_change'}:
                    routes = {}
                if not routes:
                    narrowed['evidence_plan'] = dict(h['evidence_plan'], fact_type=None)
                    hypotheses.append(narrowed)
                else:
                    for kind, members in routes.items():
                        hypotheses.append(dict(narrowed,
                            hypothesis_id=fingerprint([narrowed['hypothesis_id'], kind]),
                            evidence_plan=dict(h['evidence_plan'], fact_type=kind),
                            query_frame_keys=members))
        summaries.append(summary)
    return {'scopes': summaries, 'hypotheses': sorted(hypotheses,
            key=lambda h: (-len(h['impact_candidate_frame_keys']), h['hypothesis_id']))}
