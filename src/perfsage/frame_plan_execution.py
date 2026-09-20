"""Durable execution of explicit frame plans; never infer success from a plan.

Handlers are injected Python callables, not assumed internal service endpoints.
They return status, evidence and (for explained results) root_causes.
"""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from copy import deepcopy
import logging

from .analysis_state import fingerprint
from .analysis_progress import AnalysisProgress

LOGGER = logging.getLogger('perfsage.pipeline')
ROUTES = {'deterministic_check', 'trace_facts', 'codrax'}


def validate_result(result):
    if not isinstance(result, dict):
        raise ValueError('frame result must be an object')
    if result.get('status') not in {'explained', 'phenomenon'}:
        raise ValueError('frame result.status must be explained or phenomenon')
    if not isinstance(result.get('evidence'), list):
        raise ValueError('frame result.evidence must be a list')
    if 'executed_route' in result and result['executed_route'] not in ROUTES:
        raise ValueError('frame result.executed_route must be a registered route')
    if result['status'] == 'explained':
        if not result['evidence'] or not isinstance(result.get('root_causes'), list) or not result['root_causes']:
            raise ValueError('explained result requires nonempty evidence and root_causes')
    elif result.get('root_causes'):
        raise ValueError('phenomenon cannot contain confirmed root_causes')
    return result


class FramePlanExecutor:
    def __init__(self, state, handlers, *, executor=None, workers=8, version='1'):
        if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
            raise ValueError('workers must be a positive integer')
        if set(handlers) - ROUTES or any(not callable(v) for v in handlers.values()):
            raise ValueError('handlers must map known routes to callables')
        self.state, self.handlers = state, dict(handlers)
        self.executor, self.workers, self.version = executor, workers, version

    def run(self, plans, rows, *, checkpoint=None):
        plans = list(plans)
        keys = [p['frame_key'] for p in plans]
        if len(keys) != len(set(keys)) or set(keys) - set(rows):
            raise ValueError('frame plans must be unique and have actual input rows')
        if any(p.get('route') not in ROUTES for p in plans):
            raise ValueError('unknown frame route')
        catalog = {r['frame_key'] for r in self.state.coverage()['frames']}
        if catalog != set(keys):
            raise ValueError('frame plan must cover the exact registered target catalog')
        if self.executor is None:
            with ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix='perfsage-frame') as pool:
                return self._run(pool, plans, rows, checkpoint)
        return self._run(self.executor, plans, rows, checkpoint)

    def _run(self, pool, plans, rows, checkpoint):
        progress=AnalysisProgress('frame_execution_progress',len(plans))
        def execute(plan):
            key, route = plan['frame_key'], plan['route']
            handler = self.handlers.get(route)
            cache_key = fingerprint(['frame_execution_v2', self.version,
                                     getattr(handler,'cache_version',None),plan, rows[key]])
            cached = self.state.get(cache_key)
            if cached is not None:
                LOGGER.info('stage=frame_execution frame_key=%s route=%s cache=hit', key, route)
                return validate_result(cached)
            if handler is None:
                return None
            LOGGER.info('stage=frame_execution frame_key=%s route=%s status=started', key, route)
            result = validate_result(handler(deepcopy(plan), deepcopy(rows[key])))
            # Persist each success before collecting siblings, so a restart reuses it.
            if result.get('advice_status') != 'failed':
                self.state.put(cache_key, result)
            return result

        remaining = iter(plans)
        active = {}
        results = {}
        def fill():
            while len(active) < self.workers:
                plan = next(remaining, None)
                if plan is None:
                    return
                active[pool.submit(execute, plan)] = plan
        fill()
        while active:
            done, _ = wait(active, timeout=15, return_when=FIRST_COMPLETED)
            if not done:
                progress.emit()
                LOGGER.info('stage=frame_execution event=heartbeat completed=%d total=%d active=%s',
                            len(results), len(plans), [p['frame_key'] for p in active.values()])
            for future in done:
                plan = active.pop(future)
                key, route = plan['frame_key'], plan['route']
                try:
                    result = future.result()
                    if result is None:
                        status, detail = 'pending', {'reason': 'handler_not_configured'}
                        LOGGER.warning('stage=frame_execution frame_key=%s route=%s status=pending reason=handler_not_configured', key, route)
                    else:
                        status, detail = result['status'], result
                        executed_route=result.get('executed_route',route)
                        if executed_route not in ROUTES:
                            raise ValueError('invalid executed_route')
                        route=executed_route
                except Exception as exc:
                    LOGGER.exception('stage=frame_execution frame_key=%s route=%s status=failed', key, route)
                    status, detail = 'failed', {'error_type': type(exc).__name__, 'message': str(exc)}
                self.state.mark_frame(key, status, route, detail)
                results[key] = dict(frame_key=key, route=route, status=status, detail=detail)
                progress.advance(failed=status=='failed',pending=status=='pending')
                LOGGER.info('stage=frame_execution frame_key=%s route=%s status=%s completed=%d total=%d',
                            key, route, status, len(results), len(plans))
                if checkpoint:
                    checkpoint(dict(frames=[results[k] for k in sorted(results)], coverage=self.state.coverage()))
            fill()
        return dict(frames=[results[k] for k in sorted(results)], coverage=self.state.coverage())
