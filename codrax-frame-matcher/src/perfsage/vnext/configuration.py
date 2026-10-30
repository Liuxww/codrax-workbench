"""Configuration facade shared by CLI, Trace, window and startup adapters."""
import json
from pathlib import Path


def configuration_sources(path=None, module_path=None):
    module = Path(module_path or __file__).resolve()
    return {
        'default_config': module.with_name('default_config.json'),
        'user_config': module.parents[3] / 'config' / 'vnext' / 'default.json',
        'override_config': Path(path).resolve() if path else None,
    }


def _merge(destination, overrides):
    if not isinstance(overrides, dict):
        raise ValueError('configuration must be a JSON object')
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(destination.get(key), dict):
            _merge(destination[key], value)
        else:
            destination[key] = value


def load_configuration(path=None, *, module_path=None):
    """Return a fresh value; explicit arrays replace defaults, objects merge."""
    sources = configuration_sources(path, module_path)
    configuration = {}
    loaded = set()
    for name, source in sources.items():
        if source is None or source in loaded:
            continue
        if name != 'override_config' and not source.is_file():
            continue
        with source.open(encoding='utf-8-sig') as stream:
            _merge(configuration, json.load(stream))
        loaded.add(source)
    return configuration
