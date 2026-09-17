"""Deterministic task routing with optional, finite candidate selection only."""
from dataclasses import dataclass
import json
import logging
import time
from copy import deepcopy

from .analysis_state import fingerprint, encode

LOGGER = logging.getLogger('perfsage.pipeline')


@dataclass(frozen=True)
class AnalysisNode:
    name: str
    description: str
    execute: object
    version: str = '1'
    available: object = lambda context: True
    # Whole-scope verification is a bounded scan, not a new hypothesis exploration.
    verification: bool = False
    successors: tuple = ()


class AnalysisTaskGraph:
    def __init__(self, nodes, state, selector=None, max_exploration_steps=16, *, routes=None):
        self.nodes = {n.name: n for n in nodes}
        if len(self.nodes) != len(nodes):
            raise ValueError('duplicate node ID')
        for node in nodes:
            if set(node.successors) - set(self.nodes):
                raise ValueError('unknown successor for ' + node.name)
        self.state, self.selector = state, selector
        # Explicit strategy edges; legacy callers retain their old protocol.
        self.routes = routes
        if routes is not None and not callable(routes):
            for source, destinations in routes.items():
                if source not in self.nodes or set(destinations) - set(self.nodes):
                    raise ValueError('unknown strategy edge')
        self.limit = max(1, int(max_exploration_steps))

    def run(self, problem, start, context, *, lineage=None):
        """Nodes return {context, next? | candidates?}; no routing supplied by the LLM."""
        lineage = lineage or problem
        events, seen = [], set()
        node_id, exploration, transitions = start, 0, 0
        dependency = fingerprint(context)

        def emit(status, **details):
            event = dict(stage='analysis_task_graph', problem=problem, node=node_id, status=status,
                         scope=context.get('scope', {}), **details)
            events.append(event)
            LOGGER.info(json.dumps(event, ensure_ascii=False))

        def stop(reason):
            emit('stopped', reason=reason)
            return dict(context=context, stop_reason=reason, events=events)

        while node_id:
            transitions += 1
            if transitions > self.limit + len(self.nodes) + 2:
                return stop('transition_limit')
            node = self.nodes.get(node_id)
            if node is None or not node.available(context):
                return stop('step_unavailable')
            visit = (node_id, fingerprint(context))
            if visit in seen:
                return stop('no_progress')
            seen.add(visit)
            if not node.verification:
                exploration += 1
                if exploration > self.limit:
                    return stop('exploration_limit')
            cache_key = fingerprint([problem, node_id, node.version, dependency, context])
            result = self.state.get(cache_key)
            started = time.monotonic()
            if result is None:
                emit('started', purpose=node.description)
                try:
                    result = node.execute(context)
                    if not isinstance(result, dict) or not isinstance(result.get('context'), dict):
                        raise ValueError('node must return a context mapping')
                    if self.routes is not None and ('next' in result or 'candidates' in result):
                        raise ValueError('strategy-managed steps cannot specify routing')
                    if result.get('next') and result.get('candidates'):
                        raise ValueError('node cannot return next and candidates together')
                    destinations = ([result['next']] if result.get('next') else result.get('candidates', []))
                    if set(destinations) - set(node.successors):
                        raise ValueError('step is outside the registered graph')
                    # Live and resumed results must have identical JSON value types.
                    result = json.loads(encode(result))
                    if result.get('cacheable', True):
                        self.state.put(cache_key, result)
                except Exception as exc:
                    LOGGER.exception('analysis_task_graph problem=%s node=%s failed', problem, node_id)
                    return stop('node_failed:' + type(exc).__name__)
                emit('completed', elapsed_ms=round((time.monotonic() - started) * 1000, 2))
            else:
                emit('cache_hit')
            context = result['context']
            dependency = fingerprint([cache_key, result])
            if self.routes is not None:
                if callable(self.routes):
                    # Strategy owns routing. Steps still return data, never decisions.
                    try:
                        routing = self.routes(node_id, deepcopy(context))
                    except Exception:
                        LOGGER.exception('analysis_task_graph strategy failed problem=%s', problem)
                        return stop('strategy_failed')
                    if not isinstance(routing, dict):
                        return stop('invalid_strategy_route')
                    if set(routing) - {'next', 'candidates'}:
                        return stop('invalid_strategy_route')
                    if ('next' in routing and not isinstance(routing['next'], str)) or (
                        'candidates' in routing and (not isinstance(routing['candidates'], (tuple,list)) or
                        any(not isinstance(k,str) for k in routing['candidates']))):
                        return stop('invalid_strategy_route')
                    destinations = ([routing['next']] if routing.get('next') else routing.get('candidates', []))
                    if (routing.get('next') and routing.get('candidates')) or set(destinations) - set(self.nodes):
                        return stop('invalid_strategy_route')
                    result = dict(result, **routing)
                else:
                    destinations = self.routes.get(node_id, ())
                if not callable(self.routes) and len(destinations) > 1:
                    raise ValueError('static strategy requires a single successor; parallel joins not implemented')
                if not callable(self.routes):
                    node_id = next(iter(destinations), None)
                    if node_id:
                        emit('route', next_step=node_id, reason='strategy_edge')
                        continue
                    return stop('completed')
            if result.get('next'):
                emit('route', next_step=result['next'], reason='deterministic')
                node_id = result['next']
                continue
            candidates = sorted({k for k in result.get('candidates', []) if self.nodes[k].available(context)})
            if not candidates:
                return stop('completed' if not result.get('candidates') else 'no_executable_candidate')
            if len(candidates) == 1:
                node_id = candidates[0]
                emit('route', next_step=node_id, reason='only_executable_candidate')
                continue
            evidence = fingerprint(context.get('evidence', {}))
            previous = self.state.decisions(lineage)
            selected = previous.get(evidence)
            if evidence in previous:
                if selected not in candidates:
                    return stop('decision_unavailable')
                emit('decision_cache_hit', selected=selected)
            else:
                if self.selector is None:
                    return stop('decision_not_configured')
                if not self.state.reserve_decision(lineage, evidence):
                    return stop('decision_limit')
                try:
                    selected = self.selector(context.get('evidence', {}),
                        [{'id': k, 'description': self.nodes[k].description} for k in candidates])
                except Exception:
                    LOGGER.exception('analysis_task_graph decision failed problem=%s', problem)
                    return stop('decision_failed')
                if selected is None:
                    return stop('decision_declined' if self.routes is not None else 'invalid_candidate')
                if not isinstance(selected, str) or selected not in candidates:
                    return stop('invalid_candidate')
                self.state.save_decision(lineage, evidence, selected)
                emit('decision', selected=selected)
            node_id = selected
        return stop('completed')
