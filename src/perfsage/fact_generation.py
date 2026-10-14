"""Reuse immutable adapter facts, never conclusions or query selection."""
from .fact_query_index import FactQueryIndex


class AdapterFacts(dict):
    """Runtime-only source proof; not part of stored or public fact fields."""
    def __init__(self,values,identity):
        super().__init__(values);self.generation_identity=identity


def reuse_generation(selected,previous):
    identity=getattr(selected,'generation_identity',None)
    if (not isinstance(selected,AdapterFacts) or not identity or not isinstance(previous,AdapterFacts)
            or previous.generation_identity!=identity):
        return FactQueryIndex()
    # Only typed records produced by the same immutable adapter generation
    # enter this port. Do not canonicalize arbitrary caller-provided facts.
    for family in ('states','functions','wakes'):
        current,old=selected.get(family),previous.get(family)
        if type(current) is not dict or type(old) is not dict:continue
        for tid,rows in current.items():
            prior=old.get(tid)
            if type(rows) is list and type(prior) is list and rows==prior:current[tid]=prior
        if tuple(current)==tuple(old) and all(current[key] is old[key] for key in current):
            selected[family]=old
    current,old=selected.get('thread_names'),previous.get('thread_names')
    if type(current) is dict and type(old) is dict and tuple(current)==tuple(old) and current==old:
        selected['thread_names']=old
    index=previous.get('_fact_query_index')
    if not isinstance(index,FactQueryIndex):return FactQueryIndex()
    references={id(value) for key,value in selected.items() if not key.startswith('_')}
    for family in ('states','functions','wakes'):
        references.update(id(rows) for rows in (selected.get(family) or {}).values())
    return index.fork_unchanged(references)
