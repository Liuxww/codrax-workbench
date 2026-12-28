"""Shared input or saved-result helpers; native units own analysis decisions."""

VERSION = 'target-demand/2'


def operation_key(scope):
    fields = ('test_case_name', 'test_case_execution_id', 'operation_index', 'operation_name')
    if any(scope.get(key) in (None, '') for key in fields):
        return None
    name = str(scope['operation_name']).rstrip()
    if not name:
        return None
    return str(scope['test_case_name']), str(scope['test_case_execution_id']), str(scope['operation_index']), name
