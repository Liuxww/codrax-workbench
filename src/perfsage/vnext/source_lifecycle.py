"""Narrow, process-local acquisition port; plans contain metadata, never Trace bytes."""
from typing import ContextManager,Optional,Protocol


class SourceCapacityError(ValueError):
    """Stable resource classification independent of the workbench adapter."""
    code='capacity_exceeded'


class BatchSourceLifecycle(Protocol):
    residency_limit: Optional[int]
    def summary_view(self,sources,stop) -> ContextManager['BatchSourceLifecycle']: ...
    def validate(self, sources): ...
    def acquire(self, sources, check):
        """Return every source in input order, including explicit per-source failures.

        Cancellation, frozen-plan violations and task-wide failures still raise.
        A failed source never supplies bytes or becomes an observed/normal source.
        """
        ...
    def release(self, sources): ...


def validate_plan(sources):
    from .contracts import stable_id
    if not isinstance(sources,list) or not sources:raise ValueError('empty source plan')
    seen=set()
    for row in sources:
        if not isinstance(row,dict) or row.get('side') not in ('target','baseline'):
            raise ValueError('invalid planned source')
        if not all(isinstance(row.get(key),str) and row[key] for key in ('source_id','path')):
            raise ValueError('incomplete planned source')
        if row['source_id'] in seen:raise ValueError('duplicate planned source')
        seen.add(row['source_id'])
        if row.get('acquisition_ref') and row.get('plan_identity')!=stable_id('source-plan',{key:value for key,value in row.items() if key!='plan_identity'}):
            raise ValueError('source plan identity changed')
    return sources
