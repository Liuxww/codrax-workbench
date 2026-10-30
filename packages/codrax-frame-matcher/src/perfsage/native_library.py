"""Shared location for the optional vNext native library."""
import os
from pathlib import Path
import sys


def library_filename():
    if sys.platform == 'win32':
        return 'perfsage_vnext.dll'
    if sys.platform == 'darwin':
        return 'libperfsage_vnext.dylib'
    return 'libperfsage_vnext.so'


def default_output_path():
    """Build into the checkout, or alongside an installed package."""
    package = Path(__file__).resolve().parent
    repository = package.parents[1]
    if (repository / 'native' / 'interval_ops.cpp').is_file():
        return repository / 'build' / library_filename()
    return package / library_filename()


def discover_native_library():
    if os.environ.get('PERFSAGE_DISABLE_NATIVE', '').strip().lower() in ('1', 'true', 'yes'):
        return None
    explicit = os.environ.get('PERFSAGE_NATIVE_LIBRARY') or os.environ.get('PERFSAGE_INTERVAL_LIBRARY')
    if explicit:
        return Path(explicit).resolve()
    package = Path(__file__).resolve().parent
    repository = package.parents[1]
    names = (library_filename(), 'perfsage_vnext.so', 'perfsage_vnext.dylib')
    for directory in (repository / 'build', package):
        for name in names:
            candidate = directory / name
            if candidate.is_file():
                return candidate
    return None
