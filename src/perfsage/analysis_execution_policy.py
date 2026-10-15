"""Freeze new analysis admissions; never mutate an existing task snapshot."""
from copy import deepcopy


def deterministic_configuration(configuration):
    if not isinstance(configuration,dict):raise ValueError('analysis configuration must be an object')
    value=deepcopy(configuration)
    for key in ('codrax','llm','window_llm'):
        section=dict(value.get(key) or {})
        section['enabled']=False
        value[key]=section
    return value
