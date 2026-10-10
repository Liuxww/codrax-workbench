"""Directory business identity, independent of Trace clocks and parsing."""
from pathlib import Path


def from_trace_path(path):
    for directory in Path(path).parents:
        if directory.name.lower()!='hitrace':continue
        case_directory=directory.parent
        name,separator,execution=case_directory.name.rpartition('_')
        if separator and name and execution:
            return dict(test_case_name=name,test_case_execution_id=execution,
                        case_directory=str(case_directory))
        return None
    return None


def from_source(source):
    """Prefer the Trace directory identity over catalog or input-root metadata."""
    identity=from_trace_path(source.get('path',''))
    if identity:return identity
    if source.get('case_directory'):
        directory=Path(source['case_directory'])
        name,separator,execution=directory.name.rpartition('_')
        if separator and name and execution:
            return dict(test_case_name=name,test_case_execution_id=execution,
                        case_directory=str(directory))
    return None
