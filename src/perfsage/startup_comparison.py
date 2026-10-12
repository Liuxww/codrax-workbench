"""Pair startup identities and query whole intervals before causal decisions.

No function similarity or published conclusion participates in pairing. Repeated
ambiguous samples retain cohort statistics, not a fabricated individual reference.
"""
import math
from pathlib import Path
from .startup_checkpoint import check_cancelled, startup_identity
from .startup_presentation import resolve_startup_presentation
from .startup_analysis import classify_startup_markers
from .startup_fact_view import StartupFactView
from .trace_markers import is_non_stack_marker
from .analysis.paired_facts import _attach_pair_comparison
from .analysis.paired import investigate_pair
from .analysis.pipeline import analysis_policy


def _identity(row):
    return tuple(str(row.get(k) or '') for k in (
        'application_name', 'test_case_name', 'execution_id', 'case_execution_id', 'test_case_execution_id', 'operation_name',
        'operation_ordinal', 'sample_id', 'startup_type'))


def _endpoint(target, baseline):
    if ((target.get('milestone_evidence') or {}).get('start') !=
            (baseline.get('milestone_evidence') or {}).get('start')):
        return None
    for key, label in (('complete_us', 'complete'), ('first_frame_us', 'first_frame')):
        if all(r.get(key) is not None for r in (target, baseline)):
            evidence=(target.get('milestone_evidence') or {}).get(label)
            if evidence in ('not_observed','startup_observation_end','external_Excel_interval_end',
                            'application_QueuedBuffer_not_present_fence','application_RS_transaction_not_present_fence'):
                continue
            if (evidence ==
                    (baseline.get('milestone_evidence') or {}).get(label)):
                return key
    return None


def investigate_startup_pairs(records, facts_by_path, *, cancelled=lambda: False, query=None):
    """Return bounded decisions keyed by original checkpoint identity.

One query per paired side is charged to its existing explanation-query budget.
Results never retain the queried functions or a copy of the Trace.
"""
    check_cancelled(cancelled)
    if not any(row.get('side')=='baseline' for row in records):
        return {}
    if query is None:
        from .trace_pipeline_vnext import query_snapshot
        query = query_snapshot
    groups = {}; decisions = {}; views={}
    for original in records:
        check_cancelled(cancelled)
        facts = facts_by_path.get(str(Path(original['trace_path']).resolve()))
        if facts is None:
            continue
        row = resolve_startup_presentation(original, facts)
        # Classification may use the observed capture bound when a milestone
        # is missing, but _endpoint still rejects it as a comparison boundary.
        upper=row.get('first_frame_us') or row.get('complete_us') or facts.get('end_us')
        if upper is None:
            decisions[startup_identity(original)]=dict(status='unpaired',
                reason='incompatible_startup_boundaries',causes=[])
            continue
        view=views.get(id(facts))
        if view is None:view=views[id(facts)]=StartupFactView(facts)
        local=view.for_startup(row)
        markers={s['name'] for s in local.get('slices') or [] if s['thread_id']==row['thread_id']
            and not s.get('incomplete') and not is_non_stack_marker(s)
            and row['start_us']<=s['start_us']<upper}
        row['startup_type']=classify_startup_markers(markers,row.get('platform'))
        if not row.get('application_name'):
            names = facts.get('thread_names') or {}
            row['application_name'] = names.get(row['thread_id'], names.get(str(row['thread_id']), ''))
        groups.setdefault(_identity(row), {}).setdefault(row['side'], []).append((original, row, facts))
    for sides in groups.values():
        targets, baselines = sides.get('target', []), sides.get('baseline', [])
        for original, row, facts in targets:
            check_cancelled(cancelled)
            if not baselines:
                continue
            decision = dict(status='unpaired', reason='ambiguous_startup_identity', causes=[])
            decisions[startup_identity(original)] = decision
            if len(targets) != 1 or len(baselines) != 1:
                continue
            if not row.get('application_name'):
                decision['reason']='missing_application_identity'
                continue
            base_original, baseline, base_facts = baselines[0]
            endpoint = _endpoint(row, baseline)
            if endpoint is None:
                decision['reason'] = 'incompatible_startup_boundaries'
                continue
            if not facts.get('_trace_snapshot') or not base_facts.get('_trace_snapshot'):
                decision['reason'] = 'raw_startup_facts_unavailable'
                continue
            configs = [f.get('_startup_wait_config') or {} for f in (facts, base_facts)]
            if any(int(c.get('startup_analysis', {}).get('max_explanation_queries', 8)) < 1 for c in configs):
                decision['reason'] = 'startup_comparison_query_budget'
                continue
            findings = []
            try:
                for source, resolved, source_facts, cfg in (
                        (original, row, facts, configs[0]),
                        (base_original, baseline, base_facts, configs[1])):
                    check_cancelled(cancelled)
                    source['_startup_pair_queries'] = 1
                    lo, hi = resolved['start_us'], resolved[endpoint]
                    result = query(source_facts['_trace_snapshot'], [dict(
                        thread_id=resolved['thread_id'], start_time_us=math.floor(lo), end_time_us=math.ceil(hi),
                        analysis_depth='deep', investigation_profile='all', include_trace_window=False,
                        include_scheduler_transitions=True)], cfg.get('backend', 'numpy'))[0]
                    findings.append(dict(observation_id=source['trace_id']+':'+source['startup_id'],
                        thread_id=resolved['thread_id'], start_ns=int(lo*1000), end_ns=int(hi*1000),
                        scope=dict(platform=resolved.get('platform')), result=result))
                target_fact, base_fact = findings
                _attach_pair_comparison(target_fact, base_fact)
                decision.update(status='paired', reason='same_startup_identity', endpoint=endpoint,
                    baseline_trace_id=baseline['trace_id'], baseline_startup_id=baseline['startup_id'],
                    investigation=investigate_pair(target_fact, base_fact,
                        constraints=configs[0].get('constraints') or {}, policy=analysis_policy(configs[0], 'startup_wait')))
                decision['causes'] = decision['investigation']['causes']
                # Stage labels are projections of an intact causal interval.
                boundaries = [('response', row.get('start_us'), row.get('response_us')),
                              ('present', row.get('response_us'), row.get('first_frame_us')),
                              ('content', row.get('first_frame_us'), row.get('complete_us'))]
                for cause in decision['causes']:
                    cause['stages'] = [name for name, lo, hi in boundaries if lo is not None and hi is not None
                        and any(m['start_ns'] < hi*1000 and m['end_ns'] > lo*1000
                                for m in cause.get('trace_markers') or [])]
                    if not cause['stages']:
                        cause['stages']=['startup_work']
            except (ValueError, KeyError, TypeError, OverflowError, IndexError, OSError, RuntimeError) as exc:
                decision.update(reason='startup_comparison_query_failed', diagnostic=str(exc))
    return decisions
