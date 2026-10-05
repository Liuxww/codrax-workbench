"""Population-first discovery for deciding which shallow clues deserve deep facts.

This module deliberately does not publish root causes.  It looks across the
complete selected target population, ranks repeated/large deviations, and
produces an auditable investigation ledger.  Concrete conclusions are still
created only by the state-first investigation code after deep facts exist.
"""
from collections import defaultdict
from statistics import median

from .anomaly import normalize_name
from .contracts import stable_id
from .cohort_identity import cohort_scope,business_labels
from ..trace_markers import is_non_stack_marker


VERSION='population-discovery/1'
_STATES=('running','runnable','sleep','d','io')
_VOLATILE={'do_frame_vsync_id','vsync_id','frame_vsync_id','frame_number',
           'declared_jank_frames','severity_window_ns','detector_window_start_ns',
           'detector_window_end_ns','do_frame_start_ns','do_frame_end_ns','detector',
           'threshold_ms','refresh_hz','missed_refresh_opportunities','equivalent_refresh_periods',
           'analysis_window_basis','startup_phase'}


def _scope(row):
    return cohort_scope(row)


def _duration(row):
    return max(0,int(row.get('end_ns') or 0)-int(row.get('start_ns') or 0))


def _states(row):
    values=(row.get('result') or {}).get('states_ns') or {}
    return {name:max(0,int(values.get(name) or 0)) for name in _STATES}


def _branch(row):
    values=_states(row)
    return max(values,key=lambda name:(values[name],-_STATES.index(name))) if any(values.values()) else 'unknown'


def _leaf(row):
    functions=[item for item in (row.get('result') or {}).get('functions') or []
               if not is_non_stack_marker(item)]
    parents={item.get('parent_id') for item in functions if item.get('parent_id') is not None}
    leaves=[item for item in functions if item.get('id') not in parents]
    if not leaves:return ''
    def weight(item):
        states=item.get('states_ns') or {}
        return (int(states.get('running') or 0),
                max(0,int(item.get('end_ns') or 0)-int(item.get('start_ns') or 0)))
    return normalize_name(max(leaves,key=weight).get('name') or '')


def _robust_limit(values):
    if not values:return 0
    center=median(values);mad=median([abs(value-center) for value in values])
    return center+max(3*1.4826*mad,center*.25,1_000_000)


def _comparison_delta(row):
    comparison=row.get('comparison') or {}
    if comparison.get('status')!='paired':return None
    value=comparison.get('duration_delta_ns')
    return None if value is None else int(value)


def discover(observations):
    """Rank shallow population clues and return bounded deep-investigation IDs.

    Explicit external jank labels are authoritative and therefore retain full
    frame coverage.  For unlabelled directories, repeated clues are expanded;
    isolated clues are expanded only when they are robustly severe.  Deferred
    rows remain in the output ledger and can be revisited by later rounds.
    """
    targets=list({row['observation_id']:row for row in observations if row.get('side')=='target'
             and (row.get('selection') or {}).get('selected')}.values())
    durations=[_duration(row) for row in targets]
    severe_limit=_robust_limit(durations)
    groups=defaultdict(list)
    for row in targets:
        groups[(_scope(row),_branch(row),_leaf(row))].append(row)
    candidates=[];investigate=set();deferred=set()
    for (scope,branch,leaf),rows in sorted(groups.items(),key=lambda item:str(item[0])):
        rows=sorted(rows,key=lambda row:(row.get('source_id',''),int(row.get('start_ns') or 0),
                                        str(row.get('observation_id'))))
        identities=[str(row['observation_id']) for row in rows]
        repeated=len(rows)>=2
        severe=max((_duration(row) for row in rows),default=0)>severe_limit
        explicit=any((row.get('selection') or {}).get('kind')=='external_metric' for row in rows)
        deltas=[value for value in (_comparison_delta(row) for row in rows) if value is not None]
        worsened=bool(deltas and median(deltas)>0)
        eligible=explicit or repeated or severe or worsened
        reasons=[]
        if explicit:reasons.append('explicit_target_jank')
        if repeated:reasons.append('repeated_population_clue')
        if severe:reasons.append('robust_severity_outlier')
        if worsened:reasons.append('trusted_baseline_worsening')
        if not reasons:reasons.append('isolated_low_priority_clue')
        if eligible:investigate.update(identities)
        else:deferred.update(identities)
        prevalence=len(rows)/max(1,len(targets))
        severity=max((_duration(row) for row in rows),default=0)/max(1,severe_limit)
        delta_ratio=(max(0,median(deltas))/max(1,median([_duration(row) for row in rows]))
                     if deltas else 0)
        score=round(min(1,prevalence)*.45+min(2,severity)/2*.35+min(1,delta_ratio)*.20,4)
        candidates.append(dict(
            id=stable_id('population-candidate',[VERSION,scope,branch,leaf,identities]),
            analysis_purpose='cross_frame_anomaly_discovery',
            scope=dict(scope),clue={'branch':branch,'leaf_function':leaf or None},
            business_labels=business_labels(rows),candidate_key=stable_id('behavior-candidate',[VERSION,scope,branch,leaf]),
            member_observation_ids=identities,affected_frames=len(rows),
            prevalence=round(prevalence,4),median_duration_ns=int(median([_duration(row) for row in rows])),
            median_paired_delta_ns=(int(median(deltas)) if deltas else None),
            score=score,status='investigate' if eligible else 'deferred',reasons=reasons))
    candidates.sort(key=lambda row:(row['status']!='investigate',-row['affected_frames'],-row['score'],row['id']))
    for row in observations:
        identity=str(row.get('observation_id'))
        if identity in investigate:
            row['population_discovery']={'status':'investigate','schema':VERSION}
        elif identity in deferred:
            row['population_discovery']={'status':'deferred','schema':VERSION}
    return dict(schema=VERSION,target_population=len(targets),candidates=candidates,
                investigate_observation_ids=sorted(investigate),
                deferred_observation_ids=sorted(deferred),
                investigation_frames=len(investigate),deferred_frames=len(deferred),
                coverage_ratio=round(len(investigate)/max(1,len(targets)),4),
                severity_limit_ns=int(severe_limit))
