"""Freeze new analysis admissions; never mutate an existing task snapshot."""
from copy import deepcopy
from .analysis_intensity import validate_intensity


def deterministic_configuration(configuration,*,kind='trace',analysis_intensity=None):
    if not isinstance(configuration,dict):raise ValueError('analysis configuration must be an object')
    value=deepcopy(configuration)
    level=validate_intensity(configuration.get('analysis_intensity','medium') if analysis_intensity is None else analysis_intensity)
    if analysis_intensity is not None:value['analysis_intensity']=level
    value.setdefault('frame_fact_window_ms',500)
    # New console/window admissions use the same native SYS default as CLI.
    # Existing immutable task snapshots are never rewritten.
    value["trace_streamer"]=dict(value.get("trace_streamer") or {}, enabled=False)
    for key in ('codrax','llm','window_llm'):
        section=dict(value.get(key) or {})
        section['enabled']=key=='codrax' and (kind=='startup' or (kind=='trace' and level in ('medium','high')))
        value[key]=section
    return value


def execution_policy(kind,analysis_intensity='medium'):
    if kind=='startup':return 'startup-codrax-agent/1'
    if kind=='trace' and validate_intensity(analysis_intensity)=='high':return 'frame-codrax-agent/1'
    if kind=='trace' and analysis_intensity=='medium':return 'unresolved-frame-codrax-agent/1'
    return 'deterministic-native/1'
