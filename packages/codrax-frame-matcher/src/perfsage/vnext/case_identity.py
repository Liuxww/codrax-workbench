"""Directory business identity, independent of Trace clocks and parsing."""
from pathlib import Path, PurePosixPath


def from_trace_path(path, *, allow_parent=False):
    # Provider/shared locators can use either separator on any host. They
    # describe identity, not a local file to open or resolve.
    normalized=PurePosixPath(str(path).replace('\\','/'))
    for directory in normalized.parents:
        if directory.name.lower()!='hitrace':continue
        case_directory=directory.parent
        name,separator,execution=case_directory.name.rpartition('_')
        if separator and name and execution:
            return dict(test_case_name=name,test_case_execution_id=execution,
                        case_directory=str(Path(str(case_directory))))
        return None
    if allow_parent:
        directory=normalized.parent
        name,separator,execution=directory.name.rpartition('_')
        if separator and name and execution:
            return dict(test_case_name=name,test_case_execution_id=execution,
                        case_directory=str(Path(str(directory))))
    return None


def from_source(source):
    """Prefer the Trace directory identity over catalog or input-root metadata."""
    identity=from_trace_path(source.get('path',''),allow_parent=bool(source.get('business_identity_required')))
    if identity:return identity
    if source.get('case_directory'):
        directory=Path(source['case_directory'])
        name,separator,execution=directory.name.rpartition('_')
        if separator and name and execution:
            return dict(test_case_name=name,test_case_execution_id=execution,
                        case_directory=str(directory))
    return None
