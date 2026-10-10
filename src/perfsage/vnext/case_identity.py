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
