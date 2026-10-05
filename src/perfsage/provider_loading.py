"""Provider import adapter shared by local entry and process initialization.

Import roots and the file module registration intentionally survive creation:
providers can lazily import sibling modules from query methods. Changing that
lifetime would break the existing provider contract. Callers own process/session
lifetime; this module stores no provider instances or service registry.
"""
import importlib
import importlib.util
from pathlib import Path
import sys


def register_provider_root(root):
    """Preserve precedence and lifetime of the configured provider import root."""
    sys.path.insert(0, str(Path(root).resolve()))


def import_provider_module(name, root=None):
    if root:
        register_provider_root(root)
    return importlib.import_module(name)


def load_provider_file(path, error):
    """Load the existing fixed module identity, including registration before execution."""
    path = Path(path).resolve()
    spec = importlib.util.spec_from_file_location('_perfsage_user_provider', path)
    if spec is None or spec.loader is None:
        error('cannot load provider file: ' + str(path))
    module = importlib.util.module_from_spec(spec)
    register_provider_root(path.parent)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def create_provider(module, error):
    factory = getattr(module, 'create_provider', None)
    if not callable(factory):
        error('provider must export create_provider()')
    return factory()
