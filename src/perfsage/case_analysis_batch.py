"""Opt-in, bounded case concurrency with durable stage artifacts.

This is a case scheduler, not the future general-purpose parallel task DAG.
Each case owns its analyzer; only provider resource limits are shared.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import logging
import json
from pathlib import Path
from queue import Queue, Empty
from threading import BoundedSemaphore, Lock
import time
import traceback

from .analysis_state import AnalysisState, encode, fingerprint
from .report_recovery import atomic_text
from .unified_case_analysis import UnifiedCaseAnalyzer
from .case_batch_report import publish_batch_report
from .frame_plan_execution import FramePlanExecutor
from .frame_observation import FrameObservationReview
from .frame_routing import RoutingFrameHandler
from .frame_feedback import apply_frame_feedback
from .frame_advice import FrameAdviceHandler
from .task_watchdog import TaskWatchdog

LOGGER = logging.getLogger('perfsage.pipeline')


@dataclass(frozen=True)
class CaseJob:
    case_id: str
    load_context: object  # zero-argument lazy loader; returns the existing one-case context


class LimitedProvider:
    def __init__(self, provider, semaphore):
        self.provider, self.semaphore = provider, semaphore

    def capabilities(self):
        with self.semaphore:
            return self.provider.capabilities()

    def query_batch(self, queries):
        with self.semaphore:
            return list(self.provider.query_batch(queries))

    def extract_thread(self, **request):
        with self.semaphore:
            method=getattr(self.provider,'extract_thread',None)
            if method is None:
                raise NotImplementedError('thread interval extraction unavailable')
            return method(**request)

    def extract_threads(self, requests):
        from .analysis_fact_access import extract_thread_requests
        with self.semaphore:
            return extract_thread_requests(self.provider,requests)


class _SerializedAdvice:
    def __init__(self,handler,workflow_factory,version,state,analysis_version):
        self.handler=handler
        self.lock=Lock()
        self.workflow=None
        # Serialize only workflow.run, not fact/Codrax execution.
        owner=self
        class Workflow:
            def run(self,*args,**kwargs):
                with owner.lock:
                    if owner.workflow is None:
                        owner.workflow=workflow_factory()
                    return owner.workflow.run(*args,**kwargs)
        self.bridge=FrameAdviceHandler(handler,Workflow(),version=version,state=state,analysis_version=analysis_version)
        self.cache_version=self.bridge.cache_version

    def __call__(self,plan,row):
        return self.bridge(plan,row)


class CaseAnalysisBatch:
    def __init__(self, state_path, output_dir, dataset, trace_provider=None, *,
                 saved_fact_provider=None, workers=8, trace_workers=8, saved_workers=8,
                 analyzer_options=None, scan_workers=8, frame_handlers=None, frame_workers=8,
                 frame_handler_version='1', review_frames=False, codrax_handler=None, codrax_policy=None,
                 advice_workflow_factory=None, advice_version=None):
        for value in (workers, trace_workers, saved_workers, scan_workers, frame_workers):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError('worker limits must be positive integers')
        if not str(dataset).strip():
            raise ValueError('dataset identity is required')
        self.state_path, self.dataset = Path(state_path), str(dataset)
        # Dataset-isolated files: a different comparison never overwrites this index.
        self.output_dir = Path(output_dir) / fingerprint(self.dataset)[:24]
        self.workers = workers
        self.scan_workers = scan_workers
        self.frame_handlers = None if frame_handlers is None else dict(frame_handlers)
        self.frame_workers, self.frame_handler_version = frame_workers, frame_handler_version
        self.review_frames = review_frames
        if advice_workflow_factory is not None and (not callable(advice_workflow_factory) or not advice_version):
            raise ValueError('advice requires a workflow factory and explicit advice_version')
        if advice_workflow_factory is not None and frame_handlers is None and not review_frames and codrax_handler is None:
            raise ValueError('advice requires an enabled frame analysis stage')
        self.advice_workflow_factory,self.advice_version=advice_workflow_factory,advice_version
        if (codrax_handler is None)!=(codrax_policy is None):
            raise ValueError('codrax_handler and codrax_policy must be configured together')
        self.codrax_handler,self.codrax_policy=codrax_handler,codrax_policy
        self.options = dict(analyzer_options or {})
        trace_gate = BoundedSemaphore(min(trace_workers, saved_workers)
                                     if trace_provider is saved_fact_provider else trace_workers)
        saved_gate = trace_gate if trace_provider is saved_fact_provider else BoundedSemaphore(saved_workers)
        self.trace = LimitedProvider(trace_provider, trace_gate) if trace_provider is not None else None
        self.saved = LimitedProvider(saved_fact_provider, saved_gate) if saved_fact_provider is not None else None
        self._run_lock = Lock()

    def run(self, jobs):
        """Accept lightweight jobs; do not load full frame tables until a slot is free."""
        if not self._run_lock.acquire(blocking=False):
            raise RuntimeError('this batch instance is already running')
        try:
            return self._run(list(jobs))
        finally:
            self._run_lock.release()

    def _run(self, jobs):
        ids = [j.case_id for j in jobs]
        if any(not isinstance(k, str) or not k.strip() for k in ids) or len(ids) != len(set(ids)):
            raise ValueError('case IDs must be nonempty and unique')
        if any(not callable(j.load_context) for j in jobs):
            raise ValueError('each case requires a callable load_context')
        queue = Queue()
        entries = {key: dict(case_id=key, status='pending', stages={}) for key in ids}
        index_path = self.output_dir / 'index.json'
        if index_path.exists():
            previous = json.loads(index_path.read_text(encoding='utf-8'))
            for old in previous.get('cases', []):
                if old['case_id'] in entries:
                    # Old artifacts remain accessible, but are not evidence of this run's completion.
                    entries[old['case_id']]['previous_stages'] = old.get('stages') or old.get('previous_stages', {})

        def publish():
            payload = dict(schema_version='case_analysis_batch/0.1', dataset=self.dataset,
                cases=[entries[k] for k in ids], total_cases=len(ids),
                completed_cases=sum(e['status']=='completed' for e in entries.values()),
                failed_cases=sum(e['status']=='failed' for e in entries.values()))
            atomic_text(index_path, encode(payload))
            # Publishing is read-only with respect to analysis; a UI failure must not lose facts.
            try:
                publish_batch_report(payload, self.output_dir)
            except Exception:
                LOGGER.exception('stage=case_batch report_publish_failed path=%s', self.output_dir)
            return payload

        def execute(job):
            with TaskWatchdog(job.case_id) as watchdog:
                execute_monitored(job, watchdog)

        def execute_monitored(job, watchdog):
            case_dir = self.output_dir / fingerprint(job.case_id)[:24]
            def checkpoint(stage, payload):
                path = case_dir / (stage+'.json')
                atomic_text(path, encode(payload))
                queue.put((job.case_id, 'stage', dict(stage=stage, path=str(path))))
                watchdog.update('after_'+stage, checkpoint=stage)
            try:
                queue.put((job.case_id, 'running', {}))
                LOGGER.info('stage=case_batch case_id=%s status=loading', job.case_id)
                context = job.load_context()
                watchdog.update('initialize_state_and_register_frames')
                state = AnalysisState(self.state_path, fingerprint([self.dataset, job.case_id]))
                from .diagnosis_orchestrator import _frame_key
                def records(value):
                    return value.to_dict('records') if hasattr(value, 'to_dict') else value
                source_rows = records(context['target']['frames'])
                jank_rows = records(context['target'].get('jank_frames', []))
                row_index = {_frame_key(r):dict(r) for r in source_rows}
                for row in jank_rows:
                    key = _frame_key(row)
                    if key not in row_index:
                        raise ValueError('target jank frame missing from full frame table: '+key)
                    row_index[key].update({k:v for k,v in row.items() if v is not None})
                # Register from source data, never from the generated plan: otherwise
                # an accidentally omitted plan would also disappear from coverage.
                state.register_frames([dict(frame_key=_frame_key(row), scope={
                    k:row_index[_frame_key(row)].get(k) for k in
                    ('app_name','test_scene_name','test_scene_trial_id','operation_ordinal')})
                    for row in jank_rows])
                analyzer = UnifiedCaseAnalyzer(state, self.trace, saved_fact_provider=self.saved,
                                               scan_executor=scan_pool, **self.options)
                watchdog.update('cross_frame_analysis_matching_and_evidence')
                result = analyzer.run(context, checkpoint=checkpoint)
                # The independent frame branch supplies pairs to the existing
                # handlers; operation findings never manufacture these pairs.
                from .operation_reference import frame_match_fields
                baseline_rows={_frame_key(row):row for row in records(context.get('baseline',{}).get('frames',[]))}
                for match in result.get('frame_matching',{}).get('rows',[]):
                    row_index[match['target_frame_key']].update(
                        frame_match_fields(match,baseline_rows.get(match.get('baseline_frame_key'))))
                plan_keys = [p['frame_key'] for p in result['frame_plan']]
                if len(plan_keys)!=len(set(plan_keys)) or set(plan_keys)!={_frame_key(r) for r in jank_rows}:
                    raise ValueError('generated frame plan does not cover exact source target jank catalog')
                for plan in result['frame_plan']:
                    state.mark_frame(plan['frame_key'],'pending',plan['route'],{'reason':plan['reason']})
                result['coverage'] = state.coverage()
                checkpoint('analysis', result)
                LOGGER.info('stage=case_analysis case_id=%s status=completed trace_queries=%s planned_frames=%d',
                            job.case_id, result.get('trace_query_count', 0), len(result['frame_plan']))
                if self.frame_handlers is not None or self.review_frames or self.codrax_handler is not None:
                    watchdog.update('frame_review')
                    LOGGER.info('stage=frame_analysis case_id=%s status=started frames=%d',
                                job.case_id, len(result['frame_plan']))
                    handlers = dict(self.frame_handlers or {})
                    if self.review_frames or self.codrax_handler is not None:
                        review = FrameObservationReview(result)
                        if self.codrax_handler is not None:
                            review=RoutingFrameHandler(review,self.codrax_handler,self.codrax_policy)
                        for route in ('deterministic_check','trace_facts'):
                            handlers.setdefault(route, review)
                    # Findings are part of the execution input, so changed evidence invalidates reuse.
                    execution_version = fingerprint([self.frame_handler_version, result['problems'], result['frame_plan']])
                    if self.advice_workflow_factory is not None:
                        # A workflow per handler avoids sharing mutable workflow
                        # state; its calls are serialized by the wrapper below.
                        handlers={route:_SerializedAdvice(handler,self.advice_workflow_factory,self.advice_version,state,execution_version)
                                  for route,handler in handlers.items()}
                    frame_runner = FramePlanExecutor(state, handlers, executor=frame_pool,
                        workers=self.frame_workers, version=execution_version)
                    last_feedback=0.0
                    target_rows={p['frame_key']:row_index[p['frame_key']] for p in result['frame_plan']}
                    def frame_checkpoint(payload):
                        nonlocal last_feedback
                        checkpoint('frames',payload)
                        if time.monotonic()-last_feedback>=1:
                            checkpoint('feedback',apply_frame_feedback(result,payload,target_rows))
                            last_feedback=time.monotonic()
                    frame_output=frame_runner.run(result['frame_plan'], row_index,checkpoint=frame_checkpoint)
                    # Empty jank sets have no per-frame callback but still need
                    # an explicit, auditable completed frame-stage artifact.
                    checkpoint('frames',frame_output)
                    checkpoint('feedback',apply_frame_feedback(result,frame_output,target_rows))
                    LOGGER.info('stage=frame_analysis case_id=%s status=completed', job.case_id)
                else:
                    LOGGER.info('stage=frame_analysis case_id=%s status=skipped reason=not_requested', job.case_id)
                queue.put((job.case_id, 'completed', {}))
            except Exception as exc:
                LOGGER.exception('stage=case_batch case_id=%s status=failed', job.case_id)
                diagnostic = dict(case_id=job.case_id, error_type=type(exc).__name__,
                                  message=str(exc), traceback=traceback.format_exc())
                try:
                    atomic_text(case_dir/'failure.json', encode(diagnostic))
                except Exception:
                    LOGGER.exception('stage=case_batch case_id=%s diagnostic_write_failed', job.case_id)
                queue.put((job.case_id, 'failed', dict(error_type=type(exc).__name__, message=str(exc))))

        publish()
        # The collector is the only writer of the batch index. Cases write only their own files.
        with ThreadPoolExecutor(max_workers=self.scan_workers, thread_name_prefix='perfsage-scan') as scan_pool, \
                ThreadPoolExecutor(max_workers=self.frame_workers, thread_name_prefix='perfsage-frame') as frame_pool, \
                ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix='perfsage-case') as pool:
            futures = [pool.submit(execute, job) for job in jobs]
            finished, last_heartbeat = 0, time.monotonic()
            last_report = 0.0
            while finished < len(jobs):
                try:
                    case_id, event, detail = queue.get(timeout=0.2)
                except Empty:
                    if time.monotonic()-last_heartbeat >= 15:
                        LOGGER.info('stage=case_batch event=heartbeat finished=%d total=%d active=%s',
                            finished, len(jobs), [k for k,e in entries.items() if e['status']=='running'])
                        last_heartbeat = time.monotonic()
                    continue
                entry = entries[case_id]
                if event == 'stage':
                    entry['stages'][detail['stage']] = detail['path']
                    LOGGER.info('stage=case_batch case_id=%s event=stage_saved checkpoint=%s path=%s',
                                case_id, detail['stage'], detail['path'])
                else:
                    entry.update(status=event, **detail)
                    if event in {'completed','failed'}:
                        finished += 1
                # Each frame is already durable. Coalesce HTML rebuilds rather than
                # serializing the whole report for every frame in a large batch.
                if event != 'stage' or detail.get('stage') not in {'frames','feedback'} or time.monotonic()-last_report >= 1:
                    publish()
                    last_report = time.monotonic()
            for future in futures:
                future.result()
        from .output_branding import report_path
        return dict(publish(), index_path=str(index_path), report_path=str(report_path(self.output_dir)))
