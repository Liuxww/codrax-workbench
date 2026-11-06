"""Freeze new analysis admissions; never mutate an existing task snapshot."""
from copy import deepcopy
from .analysis_intensity import validate_intensity


def deterministic_configuration(configuration,*,kind='trace',analysis_intensity=None):
    if not isinstance(configuration,dict):raise ValueError('analysis configuration must be an object')
    value=deepcopy(configuration)
    level=validate_intensity(configuration.get('analysis_intensity','low') if analysis_intensity is None else analysis_intensity)
    value['analysis_intensity']=level
    value.setdefault('frame_fact_window_ms',200)
    # New console/window admissions use the same native SYS default as CLI.
    # Existing immutable task snapshots are never rewritten.
    value["trace_streamer"]=dict(value.get("trace_streamer") or {}, enabled=False)
    for key in ('codrax','llm','window_llm'):
        section=dict(value.get(key) or {})
        section['enabled']=key=='codrax' and kind in ('startup','trace') and level in ('medium','high')
        value[key]=section
    return value


def execution_policy(kind,analysis_intensity='low'):
    level=validate_intensity(analysis_intensity)
    if kind=='startup' and level=='high':return 'startup-codrax-agent/2'
    if kind=='startup' and level=='medium':return 'unresolved-startup-codrax-agent/1'
    if kind=='trace' and level=='high':return 'frame-codrax-agent/1'
    if kind=='trace' and level=='medium':return 'unresolved-frame-codrax-agent/1'
    return 'deterministic-native/1'
