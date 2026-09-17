"""Bounded deterministic DAG execution on a caller-owned shared executor."""
from concurrent.futures import wait, FIRST_COMPLETED
from dataclasses import dataclass
import logging
from types import MappingProxyType
import time

LOGGER = logging.getLogger('perfsage.pipeline')


@dataclass(frozen=True)
class DependencyTask:
    task_id: str
    execute: object
    dependencies: tuple = ()


def run_dependencies(tasks, executor, *, max_in_flight=8, scope=None):
    tasks=list(tasks)
    nodes={t.task_id:t for t in tasks}
    if max_in_flight < 1 or len(nodes)!=len(tasks):
        raise ValueError('invalid concurrency or duplicate task IDs')
    if any(set(t.dependencies)-set(nodes) for t in tasks):
        raise ValueError('unknown dependency')
    # Reject cycles before executing any task.
    resolved=set()
    while len(resolved)<len(nodes):
        ready={k for k,t in nodes.items() if k not in resolved and set(t.dependencies)<=resolved}
        if not ready:
            raise ValueError('cyclic dependency graph')
        resolved.update(ready)
    pending=set(nodes)
    running={}
    outcomes={}
    heartbeat=time.monotonic()

    def emit(task_id,status,**details):
        LOGGER.info('stage=dependency_graph scope=%s task=%s status=%s details=%s',scope,task_id,status,details)

    while pending or running:
        for key in sorted(list(pending)):
            task=nodes[key]
            if not set(task.dependencies)<=set(outcomes):
                continue
            failed=[d for d in task.dependencies if outcomes[d]['status']!='completed']
            if failed:
                outcomes[key]=dict(status='blocked',dependencies=failed)
                pending.remove(key)
                emit(key,'blocked',dependencies=failed)
                continue
            if len(running)>=max_in_flight:
                continue
            inputs=MappingProxyType({d:outcomes[d]['result'] for d in task.dependencies})
            future=executor.submit(task.execute,inputs)
            running[future]=key
            pending.remove(key)
            emit(key,'submitted')
        if not running:
            continue
        done,_=wait(running,timeout=0.2,return_when=FIRST_COMPLETED)
        for future in done:
            key=running.pop(future)
            try:
                outcomes[key]=dict(status='completed',result=future.result())
                emit(key,'completed')
            except Exception as exc:
                outcomes[key]=dict(status='failed',error_type=type(exc).__name__,message=str(exc))
                LOGGER.exception('stage=dependency_graph scope=%s task=%s failed',scope,key)
        if time.monotonic()-heartbeat>=15:
            emit(None,'heartbeat',completed=len(outcomes),pending=len(pending),running=list(running.values()))
            heartbeat=time.monotonic()
    return {t.task_id:outcomes[t.task_id] for t in tasks}
