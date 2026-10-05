"""Pure exclusive function accounting, independent of query and root decisions."""


def canonical_node_key(value):
    # Marker identities are tuples in the in-memory parser but become
    # arrays after the durable JSON cache round trip.  Both forms name the
    # same node and must remain usable as dictionary keys on resumed runs.
    if isinstance(value, list):
        return tuple(canonical_node_key(item) for item in value)
    if isinstance(value, dict):
        return tuple(sorted((key, canonical_node_key(item)) for key, item in value.items()))
    return value


def index_call_children(functions, is_work=lambda row: True):
    """Index eligible children, retaining incomplete calls and bypassing excluded wrappers."""
    children = {}
    markers = {canonical_node_key(row.get('id')): row for row in functions
               if row.get('id') is not None and not is_work(row)}
    for row in functions:
        if not is_work(row):
            continue
        parent = canonical_node_key(row.get('parent_id'))
        seen = set()
        while parent in markers and parent not in seen:
            seen.add(parent)
            parent = canonical_node_key(markers[parent].get('parent_id'))
        children.setdefault(parent, []).append(row)
    return children


def measure_exclusive_call(row, children, running_bounds, merge_intervals):
    """Subtract direct-child unions, retaining the existing missing-scheduler fallback."""
    start = int(row.get('start_ns', 0))
    end = int(row.get('end_ns', 0))
    direct = children.get(canonical_node_key(row.get('id')), [])
    child_bounds = [(max(start, int(child.get('start_ns', start))),
                     min(end, int(child.get('end_ns', end)))) for child in direct]
    child_wall, merged_children = merge_intervals(child_bounds)
    if running_bounds:
        covered = []
        for child_start, child_end in merged_children:
            for run_start, run_end in running_bounds:
                left = max(child_start, run_start)
                right = min(child_end, run_end)
                if right > left:
                    covered.append((left, right))
        child_running, _ = merge_intervals(covered)
    else:
        child_running = min(int((row.get('states_ns') or {}).get('running', 0) or 0),
                            sum(int((child.get('states_ns') or {}).get('running', 0) or 0)
                                for child in direct))
    inclusive_running = int((row.get('states_ns') or {}).get('running', 0) or 0)
    exclusive_running = max(0, inclusive_running-child_running)
    wall = max(0, end-start)
    exclusive_wall = max(0, wall-child_wall)
    name = row.get('name') or '未知叶子函数'
    return dict(name=name, running_ns=exclusive_running, wall_ns=exclusive_wall,
                inclusive_running_ns=inclusive_running, inclusive_wall_ns=wall, leaf=not direct)


def aggregate_exclusive_load(functions, running_intervals, merge_intervals, *, is_work=lambda row: True):
    """Deduplicate call counts by identity and retain existing per-row duration accounting."""
    children = index_call_children(functions, is_work)
    running_bounds = [(row['start_ns'], row['end_ns']) for row in (running_intervals or [])]
    grouped = {}
    for row in functions:
        if not is_work(row):
            continue
        if not row.get('complete') or not row.get('scheduler_coverage_complete', row.get('complete')):
            continue
        load = measure_exclusive_call(row, children, running_bounds, merge_intervals)
        name = load['name']
        item = grouped.setdefault(name, dict(name=name, calls=0, running_ns=0, wall_ns=0,
                                             inclusive_running_ns=0, inclusive_wall_ns=0,
                                             leaf_calls=0, complete=True, source_ids=[], _call_ids=set()))
        call_identity = row.get('call_identity', row.get('id'))
        if call_identity is None:
            call_identity = ('anonymous', name, int(row.get('start_ns', 0)),
                             int(row.get('end_ns', 0)))
        call_identity = canonical_node_key(call_identity)
        if call_identity not in item['_call_ids']:
            item['_call_ids'].add(call_identity)
            item['calls'] += 1
        item['running_ns'] += load['running_ns']
        item['wall_ns'] += load['wall_ns']
        item['inclusive_running_ns'] += load['inclusive_running_ns']
        item['inclusive_wall_ns'] += load['inclusive_wall_ns']
        if load['leaf']:
            item['leaf_calls'] += 1
        if row.get('id') is not None:
            item['source_ids'].append(row['id'])
    for item in grouped.values():
        item.pop('_call_ids', None)
    return sorted(grouped.values(), key=lambda row: (-row['running_ns'], -row['wall_ns'], row['name']))
