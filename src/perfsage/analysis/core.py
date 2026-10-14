"""Application/kernel boundary: normalize one evidence scope, invoke, present.

The packet borrows no HTTP/session/report state. C++ owns ancestry, exclusive
measurement, grouping, ranking and contribution decisions. Strings/source IDs
stay in the application and are restored only after the complete result returns.
"""
import ctypes
import math
from dataclasses import dataclass
from functools import lru_cache

from .decision_models import FunctionLoadCandidates
from .function_load import canonical_node_key

_IP = ctypes.POINTER(ctypes.c_int64)
_DP = ctypes.POINTER(ctypes.c_double)


class _Scope(ctypes.Structure):
    _fields_ = [('abi_version', ctypes.c_uint64), ('calls', _IP),
        ('call_count', ctypes.c_size_t), ('scheduler', _IP),
        ('scheduler_count', ctypes.c_size_t), ('name_ranks', _IP),
        ('deltas', _DP), ('name_count', ctypes.c_size_t),
        ('paired', ctypes.c_int64), ('duration', ctypes.c_int64),
        ('minimum_ms', ctypes.c_double), ('minimum_ratio', ctypes.c_double),
        ('call_threads', _IP), ('scheduler_threads', _IP),('measured_loads',_IP)]


class _Result(ctypes.Structure):
    _fields_ = [('groups', _IP), ('order', _IP), ('selection', _IP)]


class _RunningScope(ctypes.Structure):
    _fields_ = [('abi_version', ctypes.c_uint64), ('functions', ctypes.POINTER(_Scope)),
        ('runs', _IP), ('run_cpus', _IP), ('run_count', ctypes.c_size_t),
        ('frequencies', _IP), ('frequency_cpus', _IP), ('frequency_values', _DP),
        ('frequency_count', ctypes.c_size_t), ('reference_frequency', ctypes.c_double),
        ('interrupts', _IP), ('interrupt_count', ctypes.c_size_t),
        ('interrupt_deltas', _IP), ('interrupt_delta_count', ctypes.c_size_t),
        ('observed_duration', ctypes.c_int64), ('observed_running', ctypes.c_int64),
        ('threshold_known', ctypes.c_int64), ('threshold_ms', ctypes.c_double),
        ('blocker_scope', ctypes.c_int64), ('blocker_ratio', ctypes.c_double)]


class _RunningResult(ctypes.Structure):
    _fields_ = [('functions', ctypes.POINTER(_Result)), ('integers', _IP), ('ratios', _DP)]


@dataclass(frozen=True)
class RunningScopeResult:
    branch: int
    supply: dict
    loads: object
    interrupt: object


@dataclass(frozen=True)
class FunctionScopePacket:
    calls: object
    scheduler: object
    ranks: object
    deltas: object
    names: tuple
    source_ids: tuple
    call_deltas: tuple
    paired: bool
    duration: int
    minimum_ms: float
    minimum_ratio: float
    owner: object = None
    call_threads: object = None
    scheduler_threads: object = None
    measured_loads: object = None


def prepare_function_scope(functions, running, comparison, duration, policy):
    """Encode identity/strings and normalize fields; do not select any root."""
    from perfsage.trace_markers import is_non_stack_marker
    from .call_attribution import is_binder_transaction
    from perfsage.interval_ops import LIMIT
    import numpy as np
    if not isinstance(functions, (list, tuple)) or not isinstance(running, (list, tuple)):
        return None
    encoded = getattr(functions, '_native_scope', None)
    from .columns import InvocationFunctions
    if isinstance(functions,InvocationFunctions) and not functions.accepts_running(running):encoded=None
    threads = {row.get('thread_id') for row in functions} if encoded is None else ()
    multi = len(threads)>1
    if multi:
        from .decision_kernel import supports
        if not supports('perfsage_multithread_function_abi'):
            return None
    if not isinstance(duration, int) or not 0 <= duration <= 2**53-1:
        return None
    minimum_ms = float(policy.get('function_load_min_duration_ms', 1.0))
    minimum_ratio = float(policy.get('function_load_min_running_ratio', .10))
    if not all(math.isfinite(v) and abs(v) <= 2**53 for v in (minimum_ms, minimum_ratio)):
        return None
    if encoded is not None:
        owner, calls, scheduler, names, ranks, sources = encoded
        if len(calls) == len(functions):
            binder_codes=[i for i,name in enumerate(names) if is_binder_transaction(name)]
            measured_loads=getattr(encoded,'function_loads',None)
            if binder_codes:
                from .decision_kernel import supports
                if not supports('perfsage_function_wrapper_abi'):return None
                # Encode wrapper facts; C++ owns bypass and remeasurement.
                calls=calls.copy()
                wrappers=np.isin(calls[:,6],binder_codes) & (calls[:,7]!=0)
                calls[wrappers,7]=2
                calls.flags.writeable=False
            delta_rows = {row.get('function'): row for row in comparison.get('function_deltas', [])}
            deltas = []
            for name in names:
                row = delta_rows.get(name) or {}
                amount = int(row.get('exclusive_running_delta_ns', row.get('running_delta_ns', 0)) or 0)
                count = row.get('call_delta', 0) or 0
                if abs(amount)>2**53 or not isinstance(count,(int,float)) or not math.isfinite(count) or abs(count)>2**53:
                    return None
                deltas.append((amount, count))
            array = np.asarray(deltas,dtype=np.float64).reshape(-1,2)
            array.flags.writeable=False
            return FunctionScopePacket(calls,scheduler,ranks,array,names,sources,
                tuple(row[1] for row in deltas),comparison.get('status') in ('paired','cohort'),
                duration,minimum_ms,minimum_ratio,owner,
                getattr(encoded,'call_threads',None),getattr(encoded,'scheduler_threads',None),
                measured_loads)
    names, nodes, identities, records, sources = {}, {None: 0}, {}, [], []
    thread_codes, call_threads, thread_sources = {}, [], {}
    def node(value, tid):
        value = canonical_node_key(value)
        if value is not None and multi: value=(tid,value)
        return nodes.setdefault(value, len(nodes))
    for row in functions:
        # Missing child endpoints have parent-relative defaults in the oracle.
        # Such legacy records are not silently reinterpreted as absolute zero.
        if 'start_ns' not in row or 'end_ns' not in row:
            return None
        a, b = int(row['start_ns']), int(row['end_ns'])
        measured = int((row.get('states_ns') or {}).get('running', 0) or 0)
        if any(v < 0 or v > LIMIT for v in (a, b, measured)):
            return None
        name = row.get('name') or '未知叶子函数'
        if not isinstance(name, str):
            return None
        if name not in names:
            names[name] = len(names)
            sources.append([])
        group = names[name]
        tid = row.get('thread_id')
        thread = thread_codes.setdefault(tid,len(thread_codes))
        call_threads.append(thread)
        identity = row.get('call_identity', row.get('id'))
        if identity is None:
            identity = ('anonymous', name, a, b)
        identity = canonical_node_key(identity)
        if multi: identity=(tid,identity)
        call = identities.setdefault(identity, len(identities))
        work = 0 if is_non_stack_marker(row) else 2 if is_binder_transaction(name) else 1
        if work==2:
            from .decision_kernel import supports
            if not supports('perfsage_function_wrapper_abi'):return None
        eligible = bool(work and row.get('complete') and
                        row.get('scheduler_coverage_complete', row.get('complete')))
        records.append((a, b, measured, node(row.get('id'),tid), node(row.get('parent_id'),tid),
                        call, group, int(work), int(eligible)))
        if eligible and row.get('id') is not None:
            sources[group].append(row['id'])
            if multi:
                thread_sources.setdefault((tid,group),[]).append(row['id'])
    retained = [row for row in running if not multi or row.get('thread_id') in thread_codes]
    bounds = [(int(row['start_ns']), int(row['end_ns'])) for row in retained]
    if any(v < 0 or v > LIMIT for pair in bounds for v in pair):
        return None
    lexical = {name: i for i, name in enumerate(sorted(names))}
    delta_rows = {row.get('function'): row for row in comparison.get('function_deltas', [])}
    deltas = []
    for name in names:
        delta = delta_rows.get(name) or {}
        amount = int(delta.get('exclusive_running_delta_ns', delta.get('running_delta_ns', 0)) or 0)
        calls = delta.get('call_delta', 0) or 0
        if not isinstance(calls, (int, float)) or abs(amount) > 2**53 or not math.isfinite(calls) or abs(calls) > 2**53:
            return None
        deltas.append((amount, calls))
    arrays = (np.asarray(records, dtype=np.int64).reshape(-1, 9), np.asarray(bounds, dtype=np.int64).reshape(-1, 2),
              np.asarray([lexical[name] for name in names], dtype=np.int64),
              np.asarray(deltas, dtype=np.float64).reshape(-1, 2))
    for array in arrays:
        array.flags.writeable = False
    codes = (np.asarray(call_threads,dtype=np.int64),
             np.asarray([thread_codes[row.get('thread_id')] for row in retained],dtype=np.int64)) if multi else (None,None)
    for code in codes:
        if code is not None: code.flags.writeable=False
    if multi:
        sources = [sum((thread_sources.get((tid,group),[]) for tid in thread_codes),[])
                   for group in range(len(names))]
    packet=FunctionScopePacket(*arrays, tuple(names), tuple(sources), tuple(row[1] for row in deltas),
        comparison.get('status') in ('paired', 'cohort'), duration, minimum_ms, minimum_ratio,
        call_threads=codes[0],scheduler_threads=codes[1])
    if isinstance(functions,InvocationFunctions):
        from .columns import ScopeColumns
        functions._native_scope=ScopeColumns(None,packet.calls,packet.scheduler,packet.names,packet.ranks,
            packet.source_ids,packet.call_threads,packet.scheduler_threads)
        functions._native_running=running
    return packet


@lru_cache(maxsize=8)
def _measured_scope_available(library):
    from .decision_kernel import _bound
    return hasattr(library,'perfsage_function_scope_abi') and _bound(library,'perfsage_function_scope_abi',())()==3


def _function_buffers(packet):
    import numpy as np
    size = len(packet.names)
    for column, dtype, width in ((packet.calls, np.int64, 9), (packet.scheduler, np.int64, 2),
                                 (packet.deltas, np.float64, 2)):
        if (not isinstance(column, np.ndarray) or column.dtype != dtype or
                not column.flags.c_contiguous or column.ndim != 2 or column.shape[1] != width):
            raise ValueError('invalid core packet column shape or dtype')
    if (packet.ranks.dtype != np.int64 or packet.ranks.shape != (size,) or
            not packet.ranks.flags.c_contiguous or packet.deltas.shape[0] != size):
        raise ValueError('invalid core packet name dictionary')
    groups = np.empty(size*6, dtype=np.int64)
    order = np.empty(size, dtype=np.int64)
    selection = np.empty(8, dtype=np.int64)
    pointer = lambda value: value.ctypes.data_as(_IP)
    multi=packet.call_threads is not None
    if multi:
        for codes,expected_count in ((packet.call_threads,len(packet.calls)),(packet.scheduler_threads,len(packet.scheduler))):
            if not isinstance(codes,np.ndarray) or codes.dtype!=np.int64 or codes.shape!=(expected_count,) or not codes.flags.c_contiguous:
                raise ValueError('invalid core packet thread column')
    measured=packet.measured_loads
    if measured is not None:
        if (not isinstance(measured,np.ndarray) or measured.dtype!=np.int64 or
                measured.shape!=(size,6) or not measured.flags.c_contiguous or measured.flags.writeable):
            raise ValueError('invalid immutable function load groups')
        from perfsage.interval_ops import native_library
        if not _measured_scope_available(native_library()):measured=None
    scope = _Scope(3 if measured is not None else 2 if multi else 1, pointer(packet.calls), len(packet.calls), pointer(packet.scheduler),
        len(packet.scheduler), pointer(packet.ranks), packet.deltas.ctypes.data_as(_DP),
        size, int(packet.paired), packet.duration, packet.minimum_ms, packet.minimum_ratio,
        pointer(packet.call_threads) if multi else None,pointer(packet.scheduler_threads) if multi else None,
        pointer(measured) if measured is not None else None)
    result = _Result(pointer(groups), pointer(order), pointer(selection))
    return scope, result, groups, order, selection


def _project_function_result(packet, groups, order, selection):
    """Restore presentation labels and evidence IDs, without making a decision."""
    leaves = []
    for group in order:
        if group < 0:
            break
        group = int(group)
        calls, running, wall, inclusive_running, inclusive_wall, leaf = map(int, groups[group*6:group*6+6])
        leaves.append(dict(name=packet.names[group], calls=calls, running_ns=running, wall_ns=wall,
            inclusive_running_ns=inclusive_running, inclusive_wall_ns=inclusive_wall,
            leaf_calls=leaf, complete=True, source_ids=packet.source_ids[group],
            running_delta_ns=int(packet.deltas[group, 0]), call_delta=packet.call_deltas[group]))
    candidates = [leaves[int(selection[0])]] if selection[0] >= 0 else []
    return FunctionLoadCandidates(leaves, candidates, selection)


def execute_function_scope(packet):
    """One synchronous domain call; no pointers survive it, no partial result."""
    from perfsage.interval_ops import native_library
    from .decision_kernel import _bound
    scope, result, groups, order, selection = _function_buffers(packet)
    function = _bound(native_library(), 'perfsage_analyze_function_scope',
                      (ctypes.POINTER(_Scope), ctypes.POINTER(_Result)))
    if function(ctypes.byref(scope), ctypes.byref(result)):
        return None
    return _project_function_result(packet, groups, order, selection)


def analyze_function_scope(functions, running, comparison, duration, policy):
    from .decision_kernel import supports
    if not supports('perfsage_analyze_function_scope'):
        return None
    packet = prepare_function_scope(functions, running or [], comparison, duration, policy or {})
    return execute_function_scope(packet) if packet is not None else None


class _Measurement(ctypes.Structure):
    _fields_=[('scope',ctypes.POINTER(_Scope)),('groups',_IP),('loads',_IP)]

from .resource_statistics import _Scope as _ResourceScope

class _AnalysisMeasurement(ctypes.Structure):
    _fields_=[('functions',ctypes.POINTER(_Measurement)),('function_count',ctypes.c_size_t),
              ('resources',ctypes.POINTER(_ResourceScope))]


@lru_cache(maxsize=8)
def _measurement_available(library):
    from .decision_kernel import _bound
    return (hasattr(library,'perfsage_measure_analysis_scopes') and
            hasattr(library,'perfsage_analysis_measurement_abi') and
            _bound(library,'perfsage_analysis_measurement_abi',())()==2 and
            hasattr(library,'perfsage_function_measurement_abi') and
            _bound(library,'perfsage_function_measurement_abi',())()==3)

def _project_measurement(names,groups):
    """Each consumer owns its label dictionaries; numerical facts stay read-only."""
    summary={}
    for name,values in zip(names,groups.reshape(-1,6)):
        calls,wall,running,exclusive_running,exclusive_wall,eligible=map(int,values)
        item=dict(calls=calls,wall_ns=wall,running_ns=running)
        if eligible:item.update(exclusive_running_ns=exclusive_running,exclusive_wall_ns=exclusive_wall)
        summary[name]=item
    return summary


def _prepare_measurements(results):
    """Encode independent function scopes and retain immutable cached groups."""
    from .decision_kernel import supports
    results=list(results);output=[None]*len(results)
    packets=[];positions=[];native_ok=None
    for position,result in enumerate(results):
        functions=result.get('functions',[])
        encoded=getattr(functions,'_native_scope',None)
        cached=getattr(encoded,'measurements',None)
        from .columns import InvocationFunctions
        if (isinstance(functions,InvocationFunctions) and not functions.accepts_running(
                (result.get('resource_context') or {}).get('target_running_intervals') or [])):cached=None
        if cached is not None and len(encoded.calls)==len(functions):
            import numpy as np
            if (not isinstance(cached,np.ndarray) or cached.dtype!=np.int64 or
                    cached.shape!=(len(encoded.names),6) or not cached.flags.c_contiguous or
                    cached.flags.writeable):raise ValueError('invalid immutable function measurement')
            output[position]=_project_measurement(encoded.names,cached)
            continue
        if native_ok is None:
            from perfsage.interval_ops import native_library
            library=native_library()
            native_ok=supports('perfsage_measure_analysis_scopes') and _measurement_available(library)
        if not native_ok:continue
        # Inclusive accounting preserves raw keys and arithmetic. The narrow
        # native scope must not normalize empty names or truncate fractions.
        if any(not isinstance(row.get('name'),str) or not row['name'] or
               any(not isinstance(value,int) for value in (row.get('start_ns'),row.get('end_ns'),
                    row.get('states_ns',{}).get('running',0))) for row in functions):continue
        if not functions:output[position]={};continue
        packet=prepare_function_scope(functions,(result.get('resource_context') or {}).get('target_running_intervals') or [],
            {},0,dict(function_load_min_duration_ms=0,function_load_min_running_ratio=0))
        if packet is None:continue
        encoded=getattr(functions,'_native_scope',None)
        buffers=_function_buffers(packet)
        import numpy as np
        loads=np.empty((len(packet.names),6),dtype=np.int64)
        packets.append((packet,buffers,functions,encoded,loads));positions.append(position)
    return output,packets,positions


def _project_measurements(output,packets,positions,*,project=True):
    from .columns import ScopeColumns
    from dataclasses import replace
    for position,(packet,buffers,functions,encoded,loads) in zip(positions,packets):
        buffers[2].flags.writeable=False
        groups=buffers[2].reshape(-1,6)
        groups.flags.writeable=False
        loads.flags.writeable=False
        # Only immutable generation columns carry reuse. New composed scopes
        # get a fresh descriptor and never inherit participant measurements.
        if (isinstance(encoded,ScopeColumns) and packet.calls is encoded.calls and
                getattr(functions,'_native_scope',None) is encoded):
            functions._native_scope=replace(encoded,measurements=groups,function_loads=loads)
        if project:output[position]=_project_measurement(packet.names,groups)
    return output


@dataclass
class PreparedAnalysisMeasurement:
    output: list
    packets: list
    positions: list
    resource: object
    request: object


def prepare_analysis_scopes(results,*,include_functions=True,include_resources=True):
    """Borrow numeric inputs; a frame batch can consume measurements in-kernel."""
    from .decision_kernel import supports
    from . import resource_statistics
    results=list(results)
    if include_functions:output,packets,positions=_prepare_measurements(results)
    else:output,packets,positions=[None]*len(results),[],[]
    resource=resource_statistics.prepare(results) if include_resources else None
    prepared=PreparedAnalysisMeasurement(output,packets,positions,resource,None)
    if not packets and (resource is None or resource.scope is None):return prepared
    from perfsage.interval_ops import native_library
    library=native_library()
    if not supports('perfsage_measure_analysis_scopes') or not _measurement_available(library):return prepared
    requests=(_Measurement*len(packets))(*[_Measurement(ctypes.pointer(buffers[0]),
        buffers[2].ctypes.data_as(_IP),loads.ctypes.data_as(_IP)) for packet,buffers,_,_,loads in packets])
    prepared.request=_AnalysisMeasurement(requests,len(packets),ctypes.pointer(resource.scope)
                                 if resource is not None and resource.scope is not None else None)
    return prepared


def project_analysis_scopes(prepared,*,include_function_projection=True,include_resource_summaries=True):
    """Restore measurement labels only after the complete native call succeeds."""
    from . import resource_statistics
    output,packets,positions=prepared.output,prepared.packets,prepared.positions
    if packets:_project_measurements(output,packets,positions,project=include_function_projection)
    resource=prepared.resource
    medians=(resource_statistics.project(resource,include_summaries=include_resource_summaries) if resource is not None and resource.scope is not None
             else resource.output if resource is not None else [None]*len(output))
    return output,medians


def measure_analysis_scopes(results,*,include_functions=True,include_resources=True,with_columns=False):
    """One synchronous boundary for both function and raw resource facts."""
    from .decision_kernel import _bound
    results=list(results)
    prepared=prepare_analysis_scopes(results,include_functions=include_functions,include_resources=include_resources)
    medians=prepared.resource.output if prepared.resource is not None else [None]*len(prepared.output)
    if prepared.request is None:
        values=(prepared.output,medians)
        return values+(measurement_columns(prepared,results),) if with_columns else values
    from perfsage.interval_ops import native_library
    library=native_library()
    function=_bound(library,'perfsage_measure_analysis_scopes',(ctypes.POINTER(_AnalysisMeasurement),))
    if function(ctypes.byref(prepared.request)):
        values=(prepared.output,medians)
        return values+(None,) if with_columns else values
    columns=measurement_columns(prepared,results) if with_columns else None
    values=project_analysis_scopes(prepared,include_function_projection=columns is None)
    return values+(columns,) if with_columns else values


def measurement_columns(prepared,results):
    """Borrow the completed numeric measurements before dictionary projection."""
    import numpy as np
    packets=dict(zip(prepared.positions,prepared.packets));columns=[]
    for position,result in enumerate(results):
        if position in packets:
            packet,buffers,_,_,loads=packets[position]
            columns.append((packet.names,buffers[2].reshape(-1,6),loads))
        elif prepared.output[position] is None:return None
        elif not result.get('functions'):
            columns.append(((),np.empty((0,6),dtype=np.int64),np.empty((0,6),dtype=np.int64)))
        else:
            encoded=getattr(result['functions'],'_native_scope',None)
            if encoded is None or encoded.measurements is None or encoded.function_loads is None:return None
            columns.append((encoded.names,encoded.measurements,encoded.function_loads))
    return columns


def measure_function_scopes(results):
    return measure_analysis_scopes(results,include_resources=False)[0]


def prepare_running_scope(observation, result, comparison, duration, policy):
    """Borrow the scope's compact columns; no numerical decision is made here."""
    from .decision_kernel import supports, _bound
    if not supports('perfsage_analyze_running_scope'):
        return None
    from .frequency_kernel import _encode, _finite
    import numpy as np
    resources = result.get('resource_context') or {}
    running = resources.get('target_running_intervals') or []
    frequencies = resources.get('cpu_frequency_intervals') or []
    if not isinstance(frequencies, (list, tuple)):
        return None
    reference = resources.get('max_observed_cpu_frequency')
    if reference is not None and (not _finite(reference) or reference < 0):
        return None
    frequencies = [row for row in frequencies if row.get('frequency') is not None]
    values = [row['frequency'] for row in frequencies]
    if any(not _finite(value) for value in values):
        return None
    packet = prepare_function_scope(result.get('functions') or [], running, comparison, duration, policy)
    if packet is None:
        return None
    cpus = {}
    runs, freq = _encode(running, cpus), _encode(frequencies, cpus)
    if runs is None or freq is None:
        return None
    observed = max(0, int(observation.get('end_ns', 0))-int(observation.get('start_ns', 0)))
    states = result.get('states_ns') or {}
    if not observed:
        observed = sum(states.values())+int(result.get('unknown_ns') or 0)
    running_ns = states.get('running', 0)
    interrupts = resources.get('interrupt_totals_ns') or {}
    interrupt_values = list(interrupts.values())
    interrupt_deltas = list((comparison.get('resource_delta') or {}).get('interrupt_delta_ns', {}).values())
    if any(not isinstance(value, int) or abs(value)>2**53-1 for value in
           [observed, running_ns]+interrupt_values+interrupt_deltas):
        return None
    threshold = policy.get('supply_threshold_ms')
    ratio = float(policy.get('sleep_supply_ratio_threshold', .60))
    if (threshold is not None and not _finite(float(threshold))) or not _finite(ratio):
        return None
    columns = [np.asarray(column, dtype=np.int64) for column in runs+freq]
    columns.extend((np.asarray(values, dtype=np.float64), np.asarray(interrupt_values, dtype=np.int64),
                    np.asarray(interrupt_deltas, dtype=np.int64)))
    for column in columns:
        column.flags.writeable = False
    scope, function_result, groups, order, selection = _function_buffers(packet)
    pointer = lambda value: value.ctypes.data_as(_IP)
    inputs = _RunningScope(1, ctypes.pointer(scope), pointer(columns[0]), pointer(columns[1]), len(running),
        pointer(columns[2]), pointer(columns[3]), columns[4].ctypes.data_as(_DP), len(frequencies),
        reference or 0, pointer(columns[5]), len(interrupt_values), pointer(columns[6]), len(interrupt_deltas),
        observed, running_ns, int(threshold is not None), float(threshold or 0),
        int(observation.get('supply_judgment_scope') == 'sleep_blocker'), ratio)
    integers = np.empty(8, dtype=np.int64)
    ratios = np.empty(2, dtype=np.float64)
    outputs = _RunningResult(ctypes.pointer(function_result), pointer(integers), ratios.ctypes.data_as(_DP))
    return (inputs, outputs, packet, groups, order, selection, integers, ratios,
            reference, threshold, ratio, interrupts, columns, scope, function_result)


def project_running_scope(prepared):
    """Project an already-computed native result without querying or deciding."""
    (inputs, outputs, packet, groups, order, selection, integers, ratios,
     reference, threshold, ratio, interrupts, columns, scope, function_result) = prepared
    branch, index, total, covered, impact, estimate, threshold_ns, status = map(int, integers)
    supply = dict(status='insufficient' if status else 'load_required', total_running_ns=total,
        covered_running_ns=covered, coverage_ratio=float(ratios[0]), max_observed_cpu_frequency=reference,
        supply_ratio=float(ratios[1]) if inputs.observed_running else None, impact_duration_ns=impact,
        estimated_full_supply_duration_ns=estimate, threshold_ns=threshold_ns if threshold is not None else None)
    if inputs.blocker_scope:
        supply.update(judgment_basis='sleep_blocker_supply_ratio', ratio_threshold=ratio)
    return RunningScopeResult(branch, supply,
        _project_function_result(packet, groups, order, selection) if branch==3 else None,
        list(interrupts)[index] if index>=0 else None)


def analyze_running_scope(observation, result, comparison, duration, policy):
    """Compatibility entry delegates the same prepared native scope."""
    from .decision_kernel import _bound
    from perfsage.interval_ops import native_library
    prepared=prepare_running_scope(observation,result,comparison,duration,policy)
    if prepared is None:return None
    inputs,outputs=prepared[:2]
    function=_bound(native_library(),'perfsage_analyze_running_scope',
                    (ctypes.POINTER(_RunningScope),ctypes.POINTER(_RunningResult)))
    if function(ctypes.byref(inputs),ctypes.byref(outputs)):return None
    return project_running_scope(prepared)
