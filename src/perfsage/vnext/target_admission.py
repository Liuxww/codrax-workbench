"""Shared input or saved-result helpers; native units own analysis decisions."""

VERSION = 'target-demand/2'


def operation_key(scope):
    fields = ('test_case_name', 'test_case_execution_id', 'operation_index', 'operation_name')
    if any(scope.get(key) in (None, '') for key in fields):
        return None
    return tuple(str(scope[key]) for key in fields)
