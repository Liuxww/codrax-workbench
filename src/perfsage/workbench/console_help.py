"""Locate fixed public reference documents in source and installed releases."""
from pathlib import Path
import sys

from .contracts import WorkbenchError


REFERENCES = frozenset(('workbench-reservations.md', 'workbench-statistics.md',
                       'workbench-result-archives.md', 'codrax-console-user-guide.md', 'workbench-common-commands.md'))


def reference_document(name):
    if name not in REFERENCES:
        raise WorkbenchError('not_found', 404)
    source = Path(__file__).resolve().parents[3] / 'docs'
    installed = Path(sys.prefix) / 'share' / 'perfsage' / 'docs'
    for directory in (source, installed):
        path = directory / name
        if path.is_file():
            return path
    raise WorkbenchError('not_found', 404)
