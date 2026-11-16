"""Task-owned analysis policy; presentation never exposes delegation quotas."""

LEVELS = ('low', 'medium', 'high')
_RATIOS = {'low': 0.0, 'medium': 1.0, 'high': 1.0}


def validate_intensity(value='medium'):
    if not isinstance(value, str) or value not in LEVELS:
        raise ValueError('analysis_intensity: expected low, medium or high')
    return value


def apply_intensity(configuration, level=None):
    level = validate_intensity(configuration.get('analysis_intensity', 'medium') if level is None else level)
    config = dict(configuration)
    codrax = dict(config.get('codrax') or {})
    codrax['max_delegation_ratio'] = _RATIOS[level]
    if level in ('medium','high'):codrax['analysis_intensity']=level
    else:codrax.pop('analysis_intensity',None)
    if level == 'low':
        codrax['enabled'] = False
        for key in ('llm','window_llm'):
            config[key]=dict(config.get(key) or {},enabled=False)
    config.update(analysis_intensity=level, codrax=codrax)
    return config
