"""Application reporting over saved observations and finalized operation results."""
import asyncio
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import logging
from time import monotonic

from perfsage import native_unit
from .contracts import stable_id
from .execution_control import check_cancelled
from .finding_evidence import cited_items, operation_counts, operation_key, with_supplemental_operations
from .operation_count_projection import application_aliases, operation_key as observation_key
from .platform_scope import application_display_name, frame_application_label
from .summary_statistics import _project

LOG = logging.getLogger(__name__)


class ApplicationCounts:
    """Bind frame producers to business operations in the current report partition."""

    def __init__(self, overview, platform):
        comparison = overview['operation_comparison']
        self.aliases = application_aliases(comparison)
        self.operations = {(row['app_name'], row['test_scene_name'], row['atom_scene_operation']): row
                           for row in comparison['rows']}
        self.platform = platform
        self.groups = {}
        self.counts = []
        self.inferred = set()
        self.resolved = set()

    def add(self, row):
        count = row.get('count', 1)
        if row.get('metric_kind') != 'jank' or not count:
            return
        scope = row.get('scope') or {}
        key = observation_key(row, self.aliases)
        name = frame_application_label(scope, (row.get('frame_card') or {}).get('app_name')
                                       or scope.get('application') or '')
        if not self.platform:
            name = application_display_name(name, scope.get('application_environment'))
        status = (scope.get('frame_application') or {}).get('status')
        if status == 'inferred':
            self.inferred.add(name)
        if status == 'resolved_process':
            self.resolved.add(name)
        group = self.groups.setdefault((name, key), len(self.groups))
        target = row['side'] == 'target'
        self.counts.append((group, len(self.counts), count if target else 0, 0 if target else count,
                            count if target else -count))

    def comparison(self, overview, paired, *, rebuild=False):
        # The enclosing frame inventory already contains one row per observation.
        values = _project(self.counts, len(self.groups))
        members = defaultdict(list)
        owners = {}
        projected = []
        for (name, key), index in self.groups.items():
            target, baseline, delta = map(int, values[index*3:index*3+3])
            projected.append((owners.setdefault(name,len(owners)), index, target, baseline, delta))
            row = self.operations.get(key)
            if not row:
                continue
            whole = target == row['target_count'] and (not paired or baseline == row['baseline_count'])
            members[name].append(dict(operation_id=operation_key(row), target_count=target,
                baseline_count=baseline, frame_count_delta=delta, whole_operation=whole))
        available = overview['operation_comparison'].get('count_comparison_available', False)
        # Earlier reports labelled native resolved_process owners as unknown.
        # Replace that chart only when the saved observations reconcile on both sides.
        if rebuild and self.resolved and available:
            totals = _project([(0,*r[1:]) for r in projected], 1)
            version = overview['version_comparison']
            if int(totals[0])==version['target_frame_count'] and (not paired or int(totals[1])==version['baseline_frame_count']):
                counts = _project(projected, len(owners))
                overview['application_distribution'] = sorted(
                    [dict(app_name=name, target_count=int(counts[i*3]), baseline_count=int(counts[i*3+1]))
                     for name,i in owners.items()], key=lambda a:(-a['target_count'], a['app_name']))
        rows = []
        for app in overview['application_distribution']:
            name = app['app_name']
            links = members[name]
            totals = _project([(0, i, link['target_count'], link['baseline_count'], link['frame_count_delta'])
                               for i, link in enumerate(links)], 1)
            complete = (int(totals[0]) == app['target_count'] and
                        (not paired or int(totals[1]) == app['baseline_count']))
            delta = int(totals[2]) if paired and available and complete else None
            rows.append(dict(app, application_id=stable_id('application', (self.platform, name)),
                inferred=name in self.inferred, operations=links, coverage_complete=complete,
                frame_count_delta=delta))
        rows.sort(key=lambda a: (a['frame_count_delta'] is None,
            -(a['frame_count_delta'] if a['frame_count_delta'] is not None else a['target_count']), a['app_name']))
        return dict(schema='application-comparison/1', rows=rows, count_comparison_available=available)


def _statistics(links, operations, paired):
    groups = {}
    counts, durations = [], []
    for i, link in enumerate(links):
        if not link['whole_operation']:
            continue
        row = operations[link['operation_id']]
        saved = ((row.get('operation_statistics') or {}).get('retained_statistics')
                 or (row.get('operation_evidence') or {}).get('preanalysis_statistics') or ())
        for root in saved:
            stats = root['statistics']
            if not root.get('root_group_ref') or stats.get('target_frames') is None:
                continue
            group = groups.setdefault(root['root_group_ref'], dict(index=len(groups),
                title=root.get('display_title') or root['title'], operations=[], baseline_complete=True,
                measured=True, baseline_measured=True))
            group['operations'].append(i)
            base = stats.get('baseline_comparison') or {}
            group['baseline_complete'] &= base.get('target_frames') is not None and base.get('root_facts_complete', True)
            group['measured'] &= stats.get('target_ns') is not None and not stats.get('unquantified_roots')
            group['baseline_measured'] &= base.get('target_ns') is not None and not base.get('unquantified_roots')
            counts.append((group['index'], i, stats['target_frames'], base.get('target_frames') or 0, 0))
            durations.append((group['index'], i, stats.get('target_ns') or 0, base.get('target_ns') or 0, 0))
    frames = _project(counts, len(groups))
    times = _project(durations, len(groups))
    roots = []
    for group in groups.values():
        offset = group['index'] * 3
        baseline = paired and group['baseline_complete']
        roots.append(dict(title=group['title'], operations=group['operations'],
            target_frames=int(frames[offset]), baseline_frames=int(frames[offset+1]) if baseline else None,
            target_ns=int(times[offset]) if group['measured'] else None,
            baseline_ns=int(times[offset+1]) if baseline and group['baseline_measured'] else None))
    return sorted(roots, key=lambda r: (-r['target_frames'], r['title']))


def _compose(settings, app, operations, paired, check):
    from .finding_evidence import version_index_entry

    if not settings:
        return dict(status='statistics')
    facts, evidence, sources = {}, {}, {}
    for i, link in enumerate(app['operations']):
        if not link['whole_operation']:
            continue
        row = operations[link['operation_id']]
        for _, item, binding in cited_items(row):
            revision = row['operation_evidence']['operation_summary']
            ref = str(len(facts)+1)
            facts[ref] = dict(case=row['test_scene_name'], operation=row['atom_scene_operation'],
                operation_index=i, counts=operation_counts(row, single=not paired),
                supplemental=bool(row.get('supplemental_analysis')), investigated=link['investigated'],
                **{k:item[k] for k in ('title','text','claim','boundary','priority') if k in item})
            # F/T labels are local to an operation. Never resolve one against a peer.
            measures = []
            for local in binding['refs']:
                source = revision['finding_ir']['bindings'][local]
                fact = source.get('fact') or revision.get('supplemental_evidence',{}).get(source.get('supplemental_ref'))
                if fact:
                    measures.append(dict(version_index_entry(fact), **{k:fact[k] for k in (
                        'points','target','baseline','pair_summary','baseline_status','domain','target_frames',
                        'baseline_frames','unmatched_frames','target_mean','baseline_mean','delta_us',
                        'allowed_claims') if k in fact}))
            evidence[ref] = dict(facts[ref], evidence=measures)
            sources[ref] = dict(operation=i, finding_id=binding['finding_id'], input_id=revision['input_id'])
    if not facts:
        return dict(status='statistics')
    context = dict(scope='application', mode='paired' if paired else 'single', application=app['app_name'],
                   inferred=app['inferred'], coverage_complete=app['coverage_complete'],
                   operation_count=len(app['operations']), summarized=sum(l['summarized'] for l in app['operations']),
                   investigated=sum(l['investigated'] for l in app['operations']), target_count=app['target_count'])
    if paired:
        context.update(baseline_count=app['baseline_count'], raw_delta=app['frame_count_delta'])
    receipt = dict(schema='application-review/1', sources=sources, turns=[], audits=[])
    start = monotonic()
    try:
        from .application_graph import investigate
        issues = asyncio.run(investigate(settings, context, facts, evidence, sources, check, receipt))
        check()
        if issues:
            return dict(status='succeeded', issues=issues, review=receipt)
        return dict(status='statistics', reason='no_verified_issue', review=receipt)
    except native_unit.NativeUnitCancelled:
        raise
    except Exception as error:
        check()
        stage = receipt['turns'][-1]['stage'] if receipt['turns'] else 'prepare'
        LOG.exception('stage=application_summary step=%s application=%s elapsed_s=%.3f',
                      stage, app['application_id'], monotonic()-start)
        return dict(status='statistics', reason=type(error).__name__, review=receipt)


def application_statistics(overview, paired):
    """Rebuild from saved operation facts without invoking any model."""
    visible = with_supplemental_operations(overview)
    operations = {operation_key(r):r for r in visible['operation_comparison']['rows']}
    frames = {operation_key(g):g.get('agent_analysis') or {}
              for g in (visible.get('trace_frame_analysis') or {}).get('groups', ())}
    rows = []
    for app in overview['application_comparison']['rows']:
        links = []
        balance = []
        identities = {}
        for link in app['operations']:
            key = link['operation_id']
            row = operations[key]
            analysis = frames.get(key) or row.get('agent_analysis') or {}
            investigated = any(f.get('status')=='succeeded' for f in analysis.get('frame_comparisons') or ())
            detail = dict(link, investigated=investigated and link['whole_operation'],
                          summarized=bool(next(cited_items(row), None)) and link['whole_operation'])
            if paired and link['whole_operation']:
                detail['coverage'] = operation_counts(row)
                account = (row.get('operation_evidence') or {}).get('frame_count_balance') or {}
                for frame in account.get('target_frames', ()):
                    status = frame['status']
                    identity = identities.setdefault(frame['observation_id'], len(identities))
                    if frame.get('excluded'):
                        status = 'excluded'
                    balance.append((0,identity,int(status=='normal'),int(status=='jank'),int(status=='unmatched')))
            links.append(detail)
        stats = dict(app, operations=links, roots=_statistics(links, operations, paired))
        if balance:
            normal, jank, unmatched = map(int, _project(balance, 1)[:3])
            stats['balance'] = dict(normal=normal,jank=jank,unmatched=unmatched,
                                    excluded=len(identities)-normal-jank-unmatched)
        rows.append(stats)
    return rows, operations


def add_application_summaries(context, result, cancelled):
    """Run after all existing operation and version work. No source or Trace tools."""
    overview = result.get('overview') or {}
    comparison = overview.get('application_comparison')
    if not comparison or not comparison['rows']:
        return result
    from .operation_agent_summary import OPERATION_PROSE_WORKERS
    from .run_pipeline import summary_worker
    from .run_control import cancellation_requested
    paired = result['report_layout']['has_baseline']
    intensity = context.manifest['config'].get('analysis_intensity', 'medium')
    settings = getattr(context, 'summary_model', None) or {}

    def check():
        check_cancelled(lambda:cancelled() or cancellation_requested(context.run))

    def summarize(entry):
        check()
        index, app = entry
        enabled = (settings.get('enabled') and settings.get('endpoints') and
                   (intensity=='high' or intensity=='medium' and index<5) and
                   app['app_name'].split(' · ')[-1] not in ('', '应用未识别', '未提供应用'))
        summary = _compose(settings if enabled else None, app, operations, paired, check)
        return dict(app, application_summary=summary)

    check()
    rows, operations = application_statistics(overview, paired)
    resources = getattr(context, 'summary_resources', None)
    summarize = summary_worker(summarize, getattr(resources, 'prose_slots', None))
    with ThreadPoolExecutor(max_workers=min(OPERATION_PROSE_WORKERS,len(rows)), thread_name_prefix='app-summary') as pool:
        updated = list(pool.map(summarize, enumerate(rows)))
    return dict(result, overview=dict(overview, application_comparison=dict(comparison, rows=updated)))
