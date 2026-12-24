"""Freeze new analysis admissions; never mutate an existing task snapshot."""
from copy import deepcopy
from .analysis_intensity import validate_intensity


def deterministic_configuration(configuration,*,kind='trace',analysis_intensity=None):
    if not isinstance(configuration,dict):raise ValueError('analysis configuration must be an object')
    value=deepcopy(configuration)
    level=validate_intensity(configuration.get('analysis_intensity','medium') if analysis_intensity is None else analysis_intensity)
    value['analysis_intensity']=level
    value.setdefault('frame_fact_window_ms',200)
    # New console/window admissions use the same native SYS default as CLI.
    # Existing immutable task snapshots are never rewritten.
    value["trace_streamer"]=dict(value.get("trace_streamer") or {}, enabled=False)
    for key in ('codrax','llm','window_llm'):
        section=dict(value.get(key) or {})
        section['enabled']=key=='codrax' and kind=='startup' and level in ('medium','high')
        value[key]=section
    if kind=='trace':value['summary_architecture']='langchain-framewise-codrax/1'
    return value


def uses_framewise_codrax(request):
    config=request.get('configuration') or {}
    return (config.get('summary_architecture')=='langchain-framewise-codrax/1'
            and config.get('analysis_intensity')!='low')


def execution_policy(kind,analysis_intensity='medium'):
    level=validate_intensity(analysis_intensity)
    if kind=='startup' and level=='high':return 'startup-codrax-agent/2'
    if kind=='startup' and level=='medium':return 'unresolved-startup-codrax-agent/1'
    if kind=='trace' and level=='high':return 'all-regressed-operations-codrax/1'
    if kind=='trace' and level=='medium':return 'selected-operations-codrax/1'
    return 'deterministic-native/1'
