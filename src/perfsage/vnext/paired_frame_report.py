"""Present measured pair differences without changing root-cause decisions."""
from ..trace_marker_projection import marker_events


def _frame_scope_key(finding):
    fields=('source_id','thread_id','start_ns','end_ns')
    key=tuple(finding.get(field) for field in fields)
    return key if all(value is not None for value in key) else None


def baseline_jank_index(findings):
    """Index saved detections by exact scope; ambiguous identities stay unbound."""
    index={}
    for row in findings:
        if row.get('side')!='baseline' or row.get('metric_kind')!='jank' or row.get('count',1)<=0:
            continue
        key=_frame_scope_key(row)
        if key is not None:index[key]=row if key not in index else None
    return index


def saved_baseline_jank(reference,index):
    """Resolve an already matched jank reference, without choosing another frame."""
    if reference is None:return None
    return index.get(_frame_scope_key(reference)) or reference


def frame_comparison(comparison):
    """Project a single native correspondence, never choose a cohort member."""
    view=dict(comparison or {})
    match=view.get('frame_match') or {}
    identity=match.get('baseline_observation_id')
    if identity and match.get('status') in ('baseline_jank','baseline_normal'):
        declared=view.get('baseline_observation_id')
        members=view.get('baseline_observation_ids')
        if (declared is not None and declared!=identity) or (members is not None and members!=[identity]):
            raise ValueError('conflicting native frame correspondence identity')
        view.update(baseline_observation_id=identity,frame_match_status=match['status'],
            frame_match_score=match.get('score'),frame_match_reasons=match.get('reasons') or [],
            frame_match_reason_summary=match.get('reason_summary'),
            frame_matching_route=match.get('matching_route'),
            frame_correspondence_use=match.get('correspondence_use'),
            frame_reference_scope=match.get('reference_scope'))
    return view


def conclusion_mode(differences):
    """Measured changes alone cannot explain a regression causally."""
    return ('difference' if any(row.get('status') == 'supported'
                               and row.get('causal_claim') is True
                               for row in differences) else 'target')


def _native_difference_row(cause, reverse):
    """Use the single-frame template, then format saved comparison measurements."""
    from .legacy_report_adapter import _hypothesis_detail
    from ..analysis.results import _hypothesis_title
    own, peer = ('基线','目标') if reverse else ('目标','基线')
    detail = _hypothesis_detail(cause, impact_override_ns=cause.get('impact_duration_ns'))
    priority = cause.get('priority_detail') or {}
    if priority.get('priority_changed'):
        detail += f'；{peer}优先级 %s，{own}优先级 %s' % (
            priority.get('baseline_selected_priority'), priority.get('selected_priority'))
        if 'baseline_priority_rank' in priority and priority['baseline_semantics']!=priority['semantics']:
            detail += (f"。按安卓调度口径，{peer}为 {priority['baseline_priority_rank']}，"
                       f"{own}为 {priority['selected_priority_rank']}，{own}优先级较低")
    for thread in priority.get('competitors') or []:
        if 'running_delta_ns' in thread:
            detail += f'；竞争线程 %s：{own} %.3f ms，{peer} %.3f ms，增量 %+.3f ms' % (
                thread.get('thread_name') or thread.get('thread_id'), thread['running_ns']/1e6,
                thread['baseline_running_ns']/1e6, thread['running_delta_ns']/1e6)
    supply = cause.get('supply_counterfactual') or {}
    if 'threshold_ns' in supply and 'counterfactual_estimate_ns' in supply:
        detail += '；满供给整帧估计 %.3f ms，丢帧阈值 %.3f ms' % (
            supply['counterfactual_estimate_ns']/1e6, supply['threshold_ns']/1e6)
    detail += f'；{own}贡献 %.3f ms，{peer}贡献 %.3f ms，差值 %+.3f ms' % (
        cause['target_contribution_ns']/1e6, cause['baseline_contribution_ns']/1e6,
        cause['contribution_delta_ns']/1e6)
    if cause.get('baseline_absence_policy') == 'bilateral_measurement_required':
        detail += '（同阶段双侧实测）。'
        function = cause.get('function_detail') or {}
        if 'baseline_calls' in function:
            detail += f'同名函数在{own} %d 次，{peer} %d 次。' % (function['calls'], function['baseline_calls'])
    else:
        detail += f'（{peer}缺失观测按 0）。'
    return dict(cause, root_cause=_hypothesis_title(cause), evidence=detail)


def project_causes(target, charts, causes=None):
    """Project the upstream joint investigation; never decide causes in HTML."""
    investigation = (target.get('comparison') or {}).get('investigation') or {}
    if causes is None:
        causes = investigation.get('causes')
    if not causes:
        return []
    if investigation.get('schema') == 'native-frame-difference/1':
        reverse = target['comparison'].get('direction') == 'baseline_to_target'
        causes = [_native_difference_row(cause, reverse) for cause in causes]
    from ..analysis.report_kernel import merge_conclusions
    causes=[dict(cause,rank=index+1) for index,cause in enumerate(merge_conclusions(causes,target))]
    for cause in causes:
        for side, field in (('target', 'trace_markers'), ('baseline', 'baseline_trace_markers')):
            window = (charts or {}).get(side)
            if not window:
                continue
            origin = window.get('start_ns', target['start_ns'])
            for mark in marker_events(window, cause.get(field) or [], origin_ns=origin,
                                      label=cause['root_cause'], rank=cause['rank']):
                marks = window.setdefault('evidence_events', [])
                if mark not in marks:
                    marks.append(mark)
    return causes


# Saved native M03 fields are presentation inputs, never root-cause decisions.
def _measurement_number(value, *, signed=False, integer=False):
    from math import isfinite
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if -(1 << 63) <= value < (1 << 63) and (signed or value >= 0) else None
    if integer or not isinstance(value, float):
        return None
    return value if isfinite(value) and -(1 << 63) <= value < (1 << 63) and (signed or value >= 0) else None


def _measurement_fields(row, fields, *, signed=False):
    row = row if isinstance(row, dict) else {}
    return {field: _measurement_number(row.get(field), signed=signed, integer='per_call' not in field)
            for field in fields}


def _measurement_states(value, *, signed=False):
    return _measurement_fields(value, ('running', 'runnable', 'sleep', 'd', 'io'), signed=signed)


def project_work_comparison(value):
    """Present a saved native pair without deriving a difference or a cause."""
    if value is None:
        return None
    if not isinstance(value, dict) or value.get('schema') != 'work-measurement-comparison/1':
        return dict(status='unavailable', reason='unsupported_work_measurement_schema', work_differences=[])
    if value.get('causal_claim') is not False:
        return dict(status='unavailable', reason='invalid_work_measurement_causal_claim', work_differences=[])
    if (not isinstance(value.get('work_differences', []), list) or
            any(not isinstance(row, dict) for row in value.get('work_differences', []))):
        return dict(status='unavailable', reason='invalid_work_difference_rows', work_differences=[])
    comparability = value.get('comparability')
    if (comparability is not None and not isinstance(comparability, dict)) or (
            isinstance(comparability, dict) and not isinstance(comparability.get('reasons', []), list)):
        return dict(status='unavailable', reason='invalid_measurement_comparability', work_differences=[])
    comparable = isinstance(comparability, dict) and comparability.get('status') == 'comparable'
    rows = []
    for item in value.get('work_differences') or []:
        if not isinstance(item, dict):
            continue
        row = {key: item.get(key) for key in ('name', 'thread_role', 'status',
               'count_delta_status', 'cpu_per_call_delta_status')}
        row.update(_measurement_fields(item, ('target_calls', 'baseline_calls',
                    'target_cpu_per_call_ns', 'baseline_cpu_per_call_ns')))
        # A measured count delta remains valid when CPU cost/load is incomparable.
        row.update(_measurement_fields(item, ('call_delta',), signed=True))
        row.update(_measurement_fields(item, ('cpu_per_call_delta_ns',), signed=True)
                   if comparable and item.get('cpu_per_call_delta_status') == 'observed' else
                   dict(cpu_per_call_delta_ns=None))
        rows.append(row)
    return dict(schema=value['schema'], status=value.get('status', 'not_recorded'),
                reason=value.get('reason'), comparison_ref=value.get('comparison_ref'),
                observation_refs=value.get('observation_refs'), source_refs=value.get('source_refs'),
                unit_ref=value.get('unit_ref'), target_reference_status=value.get('target_reference_status'),
                binding=value.get('binding'), measurement_refs=value.get('measurement_refs'),
                matching=value.get('matching'), comparability=comparability,
                state_delta_ns=_measurement_states(value.get('state_delta_ns'), signed=True)
                    if comparable else None,
                work_differences=rows, causal_claim=False)


def project_comparison_measurements(result):
    """Read all-frame measurements, including runs with no anomaly cards.

    Detail rows are optional. Their absence does not erase population counters.
    Global unit assets remain references; no Trace or asset path is opened here.
    """
    contract = result.get('comparison_contract')
    if contract is not None and not isinstance(contract, dict):
        return dict(status='unavailable', reason='invalid_comparison_contract', population={}, measurements=[], unit_refs=[])
    value = (contract or {}).get('comparison_measurements')
    if value is None:
        return None
    if not isinstance(value, dict) or value.get('schema') != 'comparison-measurements/1':
        return dict(status='unavailable', reason='unsupported_comparison_measurements_schema',
                    population={}, measurements=[], unit_refs=[])
    if value.get('causal_claim') is not False:
        return dict(status='unavailable', reason='invalid_comparison_measurements_causal_claim',
                    population={}, measurements=[], unit_refs=[])
    if any(not isinstance(value.get(key, []), list) or
           any(not isinstance(row, dict) for row in value.get(key, []))
           for key in ('measurements', 'unit_refs', 'pair_comparisons')):
        return dict(status='unavailable', reason='invalid_measurement_rows', population={}, measurements=[], unit_refs=[])
    fields = ('eligible_frames', 'observed_frames', 'partial_frames', 'unmeasured_frames',
              'normal_frames', 'anomaly_frames', 'detection_unknown_frames',
              'available_sources', 'unavailable_sources')
    population = value.get('population') or {}
    if not isinstance(population, dict):
        return dict(status='unavailable', reason='invalid_measurement_population', population={}, measurements=[], unit_refs=[])
    global_scope = value.get('scope') == 'unit_asset_references'
    if global_scope and value.get('population_aggregation') != 'verified_disjoint_source_inventory':
        population = {}
    sides = {side: _measurement_fields(population.get(side), fields) for side in ('target', 'baseline')}
    for side in ('target', 'baseline'):
        native_side = population.get(side)
        sides[side]['coverage_status'] = native_side.get('coverage_status') if isinstance(native_side, dict) else None
    sides.update(_measurement_fields(population, ('unavailable_sources', 'unknown_side_frames')))
    measurements = []
    for item in value.get('measurements') or []:
        if not isinstance(item, dict):
            continue
        row = {key: item.get(key) for key in ('measurement_id', 'frame_ref', 'observation_id',
                                             'status', 'basis', 'reason')}
        row.update(_measurement_fields(item, ('wall_ns', 'unknown_ns', 'work_omitted')))
        row['states_ns'] = _measurement_states(item.get('states_ns'))
        row['work'] = []
        if (not isinstance(item.get('work', []), list) or
                any(not isinstance(work, dict) for work in item.get('work', []))):
            row.update(status='unavailable', reason='invalid_work_rows')
            measurements.append(row)
            continue
        for work in item.get('work') or []:
            if not isinstance(work, dict):
                continue
            display = {key: work.get(key) for key in ('name', 'thread_role', 'count_status',
                       'unit_cost_status', 'distribution_status', 'count_truncated')}
            display.update(_measurement_fields(work, ('observed_calls', 'complete_calls', 'call_count_lower_bound',
                'inclusive_wall_ns', 'inclusive_running_ns', 'exclusive_running_ns',
                'exclusive_running_per_call_ns')))
            row['work'].append(display)
        measurements.append(row)
    references = []
    for item in value.get('unit_refs') or []:
        if not isinstance(item, dict):
            continue
        ref = item.get('asset_ref') or {}
        from re import fullmatch
        locator_valid=(isinstance(ref,dict) and (
            (ref.get('schema')=='native-analysis-unit-reference/1' and
             isinstance(ref.get('sha256'),str) and fullmatch('[0-9a-f]{64}',ref['sha256'])) or
            (ref.get('schema')=='completed-frame-result-reference/1' and
             all(isinstance(ref.get(key),str) and fullmatch('[0-9a-f]{64}',ref[key])
                 for key in ('request_identity','header_sha256')))))
        valid = (locator_valid
                 and isinstance(ref.get('path'), str) and bool(ref['path'])
                 and isinstance(item.get('unit_ref'), str) and bool(item['unit_ref'])
                 and ref.get('unit_identity') == item['unit_ref']
                 and item.get('section') == '/analysis/comparison_contract/comparison_measurements')
        summary = item.get('unit_summary')
        summary = summary if isinstance(summary, dict) else {}
        summary_view = dict(status=summary.get('status'), **_measurement_fields(summary, ('unavailable_sources',)))
        for side in ('target', 'baseline'):
            native_side = summary.get(side)
            summary_view[side] = _measurement_fields(native_side, fields)
            summary_view[side]['coverage_status'] = native_side.get('coverage_status') if isinstance(native_side, dict) else None
        references.append(dict(unit_ref=item.get('unit_ref'), unit_summary=summary_view, status=item.get('status')
                               if valid else 'unavailable', asset_ref=ref if valid else None,
                               section=item.get('section'), reason=None if valid else 'invalid_saved_unit_reference'))
    raw_completeness = value.get('completeness')
    raw_completeness = raw_completeness if isinstance(raw_completeness, dict) else {}
    completeness = _measurement_fields(raw_completeness, ('measurement_rows_omitted',
        'source_rows_omitted', 'work_rows_omitted', 'eligible_pair_comparisons',
        'omitted_pair_comparisons', 'pair_reference_ambiguities'))
    for key in ('optional_rows_complete', 'unit_refs_complete', 'population_complete'):
        completeness[key] = raw_completeness.get(key) if isinstance(raw_completeness.get(key), bool) else None
    return dict(schema=value['schema'], status=value.get('status', 'not_recorded'),
                binding=value.get('binding'), population=sides, measurements=measurements,
                scope=value.get('scope'), population_aggregation=value.get('population_aggregation'),
                pair_comparisons=[project_work_comparison(row) for row in value.get('pair_comparisons', [])],
                completeness=completeness,
                query_budget=value.get('query_budget') if isinstance(value.get('query_budget'), dict) else {},
                unit_refs=references, causal_claim=False)



def index_work_comparisons(measurements):
    """Index saved identifiers only; this does not compute a correspondence."""
    if measurements is None:
        return None
    by_ref, by_observation = {}, {}
    for row in measurements.get('pair_comparisons') or []:
        ref = row.get('comparison_ref')
        observations, sources = row.get('observation_refs'), row.get('source_refs')
        if isinstance(ref, str) and ref:
            by_ref.setdefault(ref, []).append(row)
        if isinstance(observations, dict) and isinstance(sources, dict):
            source, observation = sources.get('target'), observations.get('target')
            if isinstance(source, str) and source and isinstance(observation, str) and observation:
                by_observation.setdefault((source, observation), []).append(row)
    return dict(by_ref=by_ref, by_observation=by_observation,
                global_scope=measurements.get('scope') == 'unit_asset_references')


def saved_frame_work_comparison(finding, comparison, lookup, *, baseline=None):
    """Resolve an existing native pair by its exact frozen source/observation IDs."""
    reference = comparison.get('work_measurement_comparison')
    if lookup is None:
        return project_work_comparison(reference) if reference is not None else None
    unavailable = lambda reason: dict(status='unavailable', reason=reason, work_differences=[])
    source, observation = finding.get('source_id'), finding.get('observation_id')
    if not isinstance(source, str) or not source or not isinstance(observation, str) or not observation:
        return unavailable('frame_measurement_identity_missing')
    ref = reference.get('comparison_ref') if isinstance(reference, dict) else None
    candidates = lookup['by_ref'].get(ref, []) if isinstance(ref, str) and ref else lookup['by_observation'].get((source, observation), [])
    if len(candidates) != 1:
        return unavailable('ambiguous_saved_pair_reference' if candidates else 'saved_pair_summary_omitted_or_unavailable')
    row = candidates[0]
    if row.get('target_reference_status') == 'ambiguous_across_units':
        return unavailable('ambiguous_saved_pair_reference')
    if lookup['global_scope'] and row.get('target_reference_status') != 'unique':
        return unavailable('saved_pair_reference_status_missing')
    if not isinstance(row.get('comparison_ref'), str) or not row['comparison_ref']:
        return unavailable('saved_comparison_reference_missing')
    sources, observations = row.get('source_refs'), row.get('observation_refs')
    if not isinstance(sources, dict) or not isinstance(observations, dict) or sources.get('target') != source or observations.get('target') != observation:
        return unavailable('saved_pair_target_identity_mismatch')
    if not isinstance(sources.get('baseline'), str) or not sources['baseline'] or not isinstance(observations.get('baseline'), str) or not observations['baseline']:
        return unavailable('saved_pair_baseline_identity_missing')
    if isinstance(baseline, dict) and baseline.get('source_id') is not None and sources['baseline'] != baseline['source_id']:
        return unavailable('saved_pair_baseline_source_mismatch')
    expected_baseline = comparison.get('baseline_observation_id')
    if expected_baseline is not None and observations.get('baseline') != expected_baseline:
        return unavailable('saved_pair_baseline_identity_mismatch')
    return row
