"""Run-local operation summaries and investigations from committed case batches."""
from collections import Counter, defaultdict
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import ExitStack, contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from math import ceil, log2
from pathlib import Path
from shutil import rmtree
from tempfile import TemporaryDirectory, mkdtemp
from threading import Event, Lock
from time import monotonic
import logging

from .contracts import stable_id
from .importer import digest
from .operation_count_projection import operation_key, operation_comparison
from .run_control import cancellation_requested
from .run_pipeline import summary_directory

LOG = logging.getLogger(__name__)


def draft_limit(operations):
    """One replacement per doubling of the observed population above five."""
    return operations if operations <= 5 else 5 + ceil(log2(operations / 5))


@dataclass
class OperationDraft:
    # The planner can use the first answer while the same worker is investigating.
    first: Future = field(default_factory=Future)
    stop: Event = field(default_factory=Event)
    task: Future = field(init=False)
    scratch: Path = field(init=False)
    started: float = field(default_factory=monotonic)
    directory: Path | None = None
    investigation_id: str | None = None
    analysis: dict | None = None
    revision: dict | None = None
    report: dict = field(default_factory=dict)
    supplemental: bool = False
    retained: bool = False

    def finished(self, task):
        if not self.first.done():
            self.first.set_result(None)
        if not task.cancelled() and not self.stop.is_set() and (error := task.exception()):
            LOG.warning('stage=operation_forecast status=failed directory=%s error=%s', self.directory, error,
                        exc_info=error)

    def begin(self, context, identity):
        self.investigation_id = identity
        # Receipts contain absolute paths. Keep adopted artifacts in place,
        # outside the normal cache lookup, and discard everything else on exit.
        root = summary_directory(context) / 'operation-summaries'
        root.mkdir(parents=True, exist_ok=True)
        self.directory = Path(mkdtemp(dir=root, prefix='forecast-'))
        return self.directory

    def discard(self):
        if self.directory and not self.retained and not (self.supplemental and self.report.get('agent_analysis')):
            rmtree(self.directory)


@contextmanager
def forecast_session(context, cancelled, *, resume, capture):
    config = context.config
    model = context.summary_model or {}
    if (resume or capture or config.get('analysis_intensity', 'medium') not in ('medium', 'high')
            or config.get('analysis_intent_id') or config.get('analysis_parent')
            or config.get('workbench_agent_policy') != 'version-goal/14'
            or config.get('summary_architecture') != 'langchain-framewise-codrax/1'
            or not model.get('enabled') or not model.get('endpoints')
            or not any(s['side'] == 'baseline' for s in context.manifest['sources'])):
        yield None
        return
    from .version_summary import _version_scope
    if not _version_scope(context.manifest):
        yield None
        return
    from .operation_agent_summary import OPERATION_PROSE_WORKERS
    with ExitStack() as cleanup, ThreadPoolExecutor(
            max_workers=OPERATION_PROSE_WORKERS, thread_name_prefix='operation-forecast') as pool:
        forecast = OperationForecast(context, cancelled, pool)
        try:
            yield forecast
        finally:
            for draft in forecast.tasks.values():
                draft.stop.set()
                draft.task.cancel()
                cleanup.callback(draft.discard)
    if forecast.tasks:
        LOG.warning('stage=operation_forecast status=closed run=%s started=%d reused=%d deep_reused=%d revised_reused=%d',
                    context.run.name, len(forecast.tasks), len(forecast.reused),
                    sum(d.retained for d in forecast.tasks.values()), len(forecast.revised))


class OperationForecast:
    """Rank only closed cases. The formal selection and evidence always win."""

    def __init__(self, context, cancelled, pool):
        self.context = context
        self.cancelled = cancelled
        self.pool = pool
        self.tasks = {}
        self.reused = set()
        self.revised = set()
        self.extras = defaultdict(dict)
        self.ready_at_end = set()
        self.source_locks = defaultdict(Lock)
        self.indices = defaultdict(list)
        self.pending = defaultdict(list)
        self.leaders = defaultdict(list)
        self.operations = Counter()
        self.refs = {}
        self.failed = set()

    def start(self, batches, implementation):
        if len(batches) < 5:
            return False
        self.batches = batches
        self.implementation = implementation
        for i, batch in enumerate(batches):
            for case in batch['cases']:
                self.indices[case].append(i)
        return bool(self.indices)

    @staticmethod
    def project(analysis):
        """Keep no frame payloads or Trace buffers across the writer boundary."""
        # A completed case can identify a short comm through another capture's
        # drawing lane, even when that capture has no jank. Keep names only.
        names = {}
        for lane in analysis.get('operation_alignment', ()):
            names[lane['test_scene_name'], lane['platform'], lane['app_name'], lane['atom_scene_operation']] = None
        for profile in analysis.get('operation_frame_profiles', ()):
            names[profile['test_scene_name'], profile['report_platform'], profile['app_name'], profile['atom_scene_operation']] = None
        for count in analysis.get('operation_threshold_counts') or analysis.get('operation_radar_threshold_counts') or ():
            app, case, name = operation_key({'scope': count})
            names[case, count['report_platform'], app, name] = None
        rows = list(names)
        for row in analysis['findings']:
            if row.get('metric_kind') != 'jank' or not row.get('count', 1):
                continue
            app, case, name = operation_key(row)
            platform = (row.get('scope') or {}).get('report_platform')
            rows.append((case, platform, app, name, row['side'], row['source_id'],
                         row['observation_id'], row.get('count', 1)))
        return rows

    def completed(self, index, reference, rows):
        from .operation_agent_summary import select
        self.refs[index] = reference
        finished, total = len(self.refs), len(self.batches)
        if finished == total:
            return
        cases = self.batches[index]['cases']
        if rows is None or not reference['reusable']:
            self.failed.update(cases)
        for record in rows or ():
            if record[0] in cases:
                self.pending[record[0]].append(record)
        for case in cases:
            if not all(i in self.refs for i in self.indices[case]):
                continue
            completed = self.pending.pop(case, ())
            if case in self.failed or not completed:
                continue
            sides = {s['side'] for i in self.indices[case] for s in self.batches[i]['sources']}
            if sides != {'target', 'baseline'}:
                continue
            groups = defaultdict(list)
            applications = defaultdict(set)
            for _, platform, app, name, *frame in completed:
                platform = platform if platform in ('harmony', 'guest') else None
                if not frame:
                    applications[platform].add((app, case, name))
                    continue
                side, source, obs, count = frame
                groups[platform].append(
                    dict(side=side, source_id=source, observation_id=obs, count=count, metric_kind='jank',
                         scope=dict(app_name=app, test_scene_name=case, atom_scene_operation=name)))
            for platform, records in groups.items():
                # Reuse native deduplication and the normal admission order. No
                # version total or validity decision is inferred for this prefix.
                comparison = operation_comparison(records, 0, 0, complete=False, application_keys=applications[platform])
                if comparison['status'] != 'available':
                    continue
                # Each case closes once. Count its distinct operation rows before
                # merging previous leaders, including non-regressing operations.
                self.operations[platform] += len(comparison['rows'])
                comparison['rows'].extend(self.leaders[platform])
                self.leaders[platform] = select(dict(operation_comparison=comparison))[:5]
        if finished == total * 70 // 100:
            width = 3
        elif finished * 5 >= total * 4:
            width = 5
        else:
            return
        for platform, leaders in self.leaders.items():
            limit = draft_limit(self.operations[platform])
            # Only unstarted work returns its place. Release deep slots when
            # a completed first pass has already fallen out of the top five.
            current = {op['operation_id'] for op in leaders}
            for key, draft in list(self.tasks.items()):
                if key[0] != platform or key[1] in current:
                    continue
                if draft.task.cancel():
                    del self.tasks[key]
                elif draft.first.done() and not draft.task.done():
                    draft.stop.set()
            for op in leaders[:width]:
                key = platform, op['operation_id']
                if key in self.tasks or sum(p == platform for p, _ in self.tasks) >= limit:
                    continue
                indices = self.indices[op['test_scene_name']]
                draft = OperationDraft()
                refs = [self.refs[i] for i in indices]
                draft.task = self.pool.submit(self._draft, platform, key[1], indices, refs, draft)
                draft.task.add_done_callback(draft.finished)
                self.tasks[key] = draft
                LOG.warning('stage=operation_forecast status=submitted run=%s platform=%s op=%s '
                            'progress=%d/%d operations=%d limit=%d', self.context.run.name, platform,
                            key[1], finished, total, self.operations[platform], limit)

    def end_preanalysis(self):
        self.pending.clear()
        self.refs.clear()
        self.ready_at_end = {key for key, d in self.tasks.items() if d.first.done() and d.first.result()}
        LOG.warning('stage=operation_forecast status=preanalysis_done run=%s submitted=%d ready=%d deep_ready=%d revised_ready=%d',
                    self.context.run.name, len(self.tasks), len(self.ready_at_end),
                    sum(bool(d.analysis) for d in self.tasks.values()), sum(bool(d.revision) for d in self.tasks.values()))

    def _draft(self, platform, key, indices, refs, draft):
        from .frame_card_report import compose, PlatformFindings
        from .operation_agent_summary import _add_summaries
        from .summary_sources import SummarySourceInputs
        context = self.context
        stop = draft.stop
        def cancelled():
            return stop.is_set() or (self.cancelled and self.cancelled()) or cancellation_requested(context.run)

        sources = [s for i in indices for s in self.batches[i]['sources']]
        manifest = dict(context.manifest, sources=sources)
        result = compose(manifest, refs, context.analysis_fingerprint, self.implementation,
                         cancelled=cancelled, compute_admission=context.compute_admission)
        records = result['findings']
        try:
            if 'effective_operation_scopes' in result:
                manifest = dict(manifest, local_scopes=result['effective_operation_scopes'])
            if platform:
                meta = result.get('platform_reports', {}).get(platform)
                if not meta:
                    return
                result.update(meta, findings=PlatformFindings(records, platform))
            elif result.get('platform_reports'):
                return
            comparison = result['overview']['operation_comparison']
            rows = [r for r in comparison['rows'] if stable_id('operation',
                    (r['app_name'], r['test_scene_name'], r['atom_scene_operation'])) == key]
            if not rows or rows[0]['frame_count_delta'] <= 0:
                return
            comparison['rows'] = rows
            owner = context.source_lifecycle
            with owner.summary_view(sources, stop) if owner is not None else nullcontext() as lifecycle:
                local = replace(context, manifest=manifest, workers=1, report_platform=platform, source_lifecycle=lifecycle)
                inputs = SummarySourceInputs(context.run, manifest, lifecycle, compute_admission=context.compute_admission,
                                             source_locks=self.source_locks)
                if platform and context.config.get('frame_platform') == 'auto' and not context.config.get('frame_platform_by_side'):
                    inputs.configuration = dict(context.config, frame_platform=platform)
                with TemporaryDirectory(dir=context.run, prefix='draft-') as tmp, inputs.cached(workers=1):
                    draft.scratch = Path(tmp)
                    _add_summaries(local, result, cancelled=cancelled, source_inputs=inputs, draft=draft)
        finally:
            records.close()

    def selected(self, platform, top, selected, paths):
        predicted = {k for p, k in self.tasks if p == platform}
        ready = {k for p, k in self.ready_at_end if p == platform}
        for key in predicted - selected:
            draft = self.tasks[platform, key]
            draft.stop.set()
            draft.task.cancel()
            # Compare with the full run's staged input without reading Trace again.
            # Never wait for discarded work or start a new investigation for it.
            if key in paths and draft.first.done() and (first := draft.first.result()):
                if first[1] == digest(paths[key][0]):
                    self.extras[platform][key] = draft
        LOG.warning('stage=operation_forecast status=selection run=%s platform=%s operations=%d limit=%d '
                    'predictions=%d top5=%d hits=%d top5_ready=%d selected_hits=%d extra=%d',
                    self.context.run.name, platform, self.operations[platform], draft_limit(self.operations[platform]),
                    len(predicted), len(top), len(top & predicted), len(top & ready),
                    len(selected & predicted), len(predicted - selected))

    def attach_supplements(self, platform, result):
        from .finding_evidence import operation_key
        extra = self.extras.get(platform)
        if not extra:
            return result
        overview = result['overview']
        supplements = []
        for row in overview['operation_comparison']['rows']:
            key = operation_key(row)
            if key not in extra:
                continue
            draft = extra[key]
            # Global review may have added the operation back for formal analysis.
            if row.get('agent_analysis') or (row.get('operation_evidence') or {}).get('operation_summary'):
                continue
            draft.supplemental = True
            supplements.append(dict(operation_id=key, **draft.report))
        LOG.warning('stage=operation_forecast status=supplements run=%s platform=%s published=%d investigated=%d',
                    self.context.run.name, platform, len(supplements),
                    sum('agent_analysis' in item for item in supplements))
        if supplements:
            return dict(result, overview=dict(overview, supplemental_operations=supplements))
        return result

    def match(self, platform, key, identity, path):
        item = self.tasks[platform, key]
        started = monotonic()
        draft = item.first.result()
        matches = draft and draft[0].get('input_id') == identity and draft[1] == digest(path)
        LOG.warning('stage=operation_forecast status=%s op=%s platform=%s wait_s=%.3f',
                    'reused' if matches else 'changed' if draft else 'unavailable', key, platform, monotonic()-started)
        if matches:
            self.reused.add((platform, key))
            return draft[0]
        item.stop.set()

    def match_investigation(self, platform, key, identity):
        item = self.tasks[platform, key]
        if item.stop.is_set() or item.retained:
            return None
        started = monotonic()
        if item.investigation_id is None or item.investigation_id == identity:
            # A failure in the optional revision does not invalidate a committed investigation.
            wait([item.task])
        if item.investigation_id != identity or not item.analysis:
            item.stop.set()
            LOG.warning('stage=operation_forecast status=deep_miss op=%s platform=%s', key, platform)
            return None
        item.retained = True
        LOG.warning('stage=operation_forecast status=deep_reused op=%s platform=%s wait_s=%.3f',
                    key, platform, monotonic()-started)
        return item.analysis

    def match_revision(self, platform, key, identity):
        item = self.tasks[platform, key]
        if item.retained and item.revision and item.revision['input_id'] == identity:
            self.revised.add((platform, key))
            LOG.warning('stage=operation_forecast status=revised_reused op=%s platform=%s', key, platform)
            return item.revision
