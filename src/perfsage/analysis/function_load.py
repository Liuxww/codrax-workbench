"""Pure exclusive function accounting, independent of query and root decisions."""


class _RunningCoverage:
    """Cumulative measure of the Running union; no child-by-state product."""
    def __init__(self, bounds, merge_intervals):
        from bisect import bisect_right
        self._bisect=bisect_right
        _,merged=merge_intervals(bounds)
        self.starts=[left for left,right in merged]
        self.ends=[right for left,right in merged]
        self.prefix=[0]
        for left,right in merged:self.prefix.append(self.prefix[-1]+right-left)

    def before(self, stamp):
        position=self._bisect(self.starts,stamp)-1
        if position<0:return 0
        return self.prefix[position]+min(stamp,self.ends[position])-self.starts[position]

    def covered(self, intervals):
        return sum(self.before(right)-self.before(left) for left,right in intervals)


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


def measure_exclusive_call(row, children, running_bounds, merge_intervals, *, running_coverage=None):
    """Subtract direct-child unions, retaining the existing missing-scheduler fallback."""
    start = int(row.get('start_ns', 0))
    end = int(row.get('end_ns', 0))
    direct = children.get(canonical_node_key(row.get('id')), [])
    child_bounds = [(max(start, int(child.get('start_ns', start))),
                     min(end, int(child.get('end_ns', end)))) for child in direct]
    child_wall, merged_children = merge_intervals(child_bounds)
    if running_bounds:
        if running_coverage is None and merged_children:
            running_coverage=_RunningCoverage(running_bounds,merge_intervals)
        child_running=running_coverage.covered(merged_children) if merged_children else 0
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


def aggregate_exclusive_load(functions, running_intervals, merge_intervals, *, is_work=lambda row: True,
                             use_encoded=False):
    """Deduplicate call counts by identity and retain existing per-row duration accounting."""
    if use_encoded and getattr(functions,'_native_scope',None) is not None:
        from .core import analyze_function_scope
        result=analyze_function_scope(functions,running_intervals or [],{},0,
            dict(function_load_min_duration_ms=0,function_load_min_running_ratio=0))
        if result is not None:
            return [{k:v for k,v in row.items() if k not in ('running_delta_ns','call_delta')}
                    for row in result.leaves]
    threads = {row.get('thread_id') for row in functions}
    if len(threads) > 1:
        grouped = {}
        by_thread = {}
        for row in functions: by_thread.setdefault(row.get('thread_id'), []).append(row)
        for tid, rows in by_thread.items():
            running = [row for row in running_intervals or [] if row.get('thread_id') == tid]
            for load in aggregate_exclusive_load(rows, running, merge_intervals, is_work=is_work):
                item = grouped.setdefault(load['name'], dict(load, source_ids=[], calls=0,
                    running_ns=0, wall_ns=0, inclusive_running_ns=0, inclusive_wall_ns=0, leaf_calls=0))
                for key in ('calls','running_ns','wall_ns','inclusive_running_ns','inclusive_wall_ns','leaf_calls'):
                    item[key] += load[key]
                item['source_ids'].extend(load['source_ids'])
        return sorted(grouped.values(), key=lambda row: (-row['running_ns'], -row['wall_ns'], row['name']))
    children = index_call_children(functions, is_work)
    running_bounds = [(row['start_ns'], row['end_ns']) for row in (running_intervals or [])]
    eligible=[row for row in functions if is_work(row) and row.get('complete')
              and row.get('scheduler_coverage_complete',row.get('complete'))]
    from .function_load_kernel import exclusive_values, fused_aggregate_values
    fused=fused_aggregate_values(eligible,children,running_bounds,canonical_node_key)
    if fused is not None:
        return _project_group_result(*fused)
    numeric=exclusive_values(eligible,children,running_bounds,canonical_node_key)
    if numeric is not None:
        projected = _project_native_loads(eligible, children, numeric)
        if projected is not None:
            return projected
    running_coverage=_RunningCoverage(running_bounds,merge_intervals) if running_bounds and numeric is None else None
    grouped = {}
    for position,row in enumerate(eligible):
        if numeric is None:
            load = measure_exclusive_call(row, children, running_bounds, merge_intervals,
                                          running_coverage=running_coverage)
        else:
            wall=max(0,int(row.get('end_ns',0))-int(row.get('start_ns',0)))
            load=dict(name=row.get('name') or '未知叶子函数',running_ns=int(numeric[position,0]),
                      wall_ns=int(numeric[position,1]),inclusive_running_ns=int((row.get('states_ns') or {}).get('running',0) or 0),
                      inclusive_wall_ns=wall,leaf=not children.get(canonical_node_key(row.get('id')),[]))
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


def _project_native_loads(rows, children, numeric):
    """Encode identities once; native module owns count/duration aggregation."""
    from .decision_kernel import project_loads, supports
    if not supports('perfsage_project_loads'):
        return None
    names = {}
    identities = {}
    source_ids = []
    values = []
    for i, row in enumerate(rows):
        name = row.get('name') or '未知叶子函数'
        if name not in names:
            names[name] = len(names)
            source_ids.append([])
        group = names[name]
        identity = row.get('call_identity', row.get('id'))
        if identity is None:
            identity = ('anonymous', name, int(row.get('start_ns', 0)), int(row.get('end_ns', 0)))
        identity = canonical_node_key(identity)
        code = identities.setdefault(identity, len(identities))
        values.append((group, code, int(numeric[i, 0]), int(numeric[i, 1]),
            int((row.get('states_ns') or {}).get('running', 0) or 0),
            max(0, int(row.get('end_ns', 0))-int(row.get('start_ns', 0))),
            int(not children.get(canonical_node_key(row.get('id')), []))))
        if row.get('id') is not None:
            source_ids[group].append(row['id'])
    output = project_loads(values, len(names))
    if output is None:
        return None
    return _project_group_result(names,source_ids,output)


def _project_group_result(names,source_ids,output):
    """One presentation adapter for fused and unfused native accounting."""
    result = []
    for name, group in names.items():
        calls, running, wall, inclusive_running, inclusive_wall, leaf = map(int, output[group*6:group*6+6])
        result.append(dict(name=name, calls=calls, running_ns=running, wall_ns=wall,
            inclusive_running_ns=inclusive_running, inclusive_wall_ns=inclusive_wall,
            leaf_calls=leaf, complete=True, source_ids=source_ids[group]))
    from .decision_kernel import rank_integer_rows
    name_ranks = {name:i for i,name in enumerate(sorted(names))}
    order = rank_integer_rows([(-row['running_ns'], -row['wall_ns'], name_ranks[row['name']]) for row in result])
    if order is not None:
        return [result[int(i)] for i in order]
    return sorted(result, key=lambda row: (-row['running_ns'], -row['wall_ns'], row['name']))
