"""Freeze new analysis admissions; never mutate an existing task snapshot."""
from copy import deepcopy


def deterministic_configuration(configuration):
    if not isinstance(configuration,dict):raise ValueError('analysis configuration must be an object')
    value=deepcopy(configuration)
    value.setdefault('frame_fact_window_ms',500)
    # New console/window admissions use the same native SYS default as CLI.
    # Existing immutable task snapshots are never rewritten.
    value["trace_streamer"]=dict(value.get("trace_streamer") or {}, enabled=False)
    for key in ('codrax','llm','window_llm'):
        section=dict(value.get(key) or {})
        section['enabled']=False
        value[key]=section
    return value
