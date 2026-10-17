



def _raw(prefix):
    return {'functions': {'10': [
        {'id': 1, 'parent_id': None, 'name': 'Choreographer#doFrame 101',
         'start_ns': 1_000_000, 'end_ns': 2_000_000},
        {'id': 2, 'parent_id': None, 'name': 'Choreographer#doFrame 102',
         'start_ns': 3_000_000, 'end_ns': 4_000_000},
    ]}, 'thread_names': {'10': prefix}}


def _observation(identity, side, metric, source, left, right):
    return {'observation_id': identity, 'side': side, 'metric_id': metric,
        'metric_kind': 'jank', 'metric_definition_id': 'jank', 'sample_id': identity,
        'source_id': source, 'thread_id': 10, 'start_ns': left, 'end_ns': right,
        'scope': {'application': 'reader', 'test_case': 'browse', 'execution_id': '1',
                  'operation_ordinal': 1}, 'count': 1, 'result': {'states_ns': {}, 'functions': []}}






















