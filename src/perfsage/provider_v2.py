"""Readable provider boundary. Opaque payloads stay in memory, never parsed here."""
from copy import deepcopy
from contextlib import nullcontext
import logging
import json
import math
from numbers import Real, Integral
from threading import RLock
from time import monotonic
from hashlib import sha256
from .provider_progress import ProviderProgress, progress
from .operation_normalization import inherit_operation, operation_key, deduplicate_operations
from .frame_identity import assign_frame_identities, frame_key, locator, match_jank_frames

import pandas as pd

LOGGER = logging.getLogger('perfsage.pipeline')
STATES = ('running_time_ms', 'runnable_time_ms', 'sleep_time_ms',
          'uninterruptible_sleep_time_ms', 'io_wait_time_ms')
FRAME_KEY = ('trace_id', 'frame_id')
OWNER = ('test_case_name', 'test_case_execution_id', 'operation_id')
RAW_FIELDS = ('caller_data', 'io_file_data', 'high_load_thread_data')
CONVERSIONS = {
    'caller': ('convert_caller_data', ('caller_name', 'duration_us')),
    'io_file': ('convert_io_file_data', ('file_name', 'access_count')),
    'high_load_threads': ('convert_high_load_threads',
                         ('process_name', 'process_id', 'thread_name', 'thread_id',
                          'cgroup', 'priority', 'cpu_load')),
}


class ProviderContractError(ValueError):
    pass


class FrameLocatorRequired(ProviderContractError):
    """Only this frame's evidence query is unavailable; keep its observations."""
    code = 'FRAME_LOCATOR_REQUIRED'


def _fail(path, rule):
    # Values/opaque payloads are deliberately not interpolated into diagnostics.
    message = f'{path}: {rule}'
    LOGGER.error('stage=provider_contract status=failed field=%s rule=%s', path, rule)
    raise ProviderContractError(message)


def _log_operation_failure(path, side, row, catalog, operations, source_row):
    """Log only association identifiers; never dump opaque cells or full rows."""
    def identity(record):
        return {key: {'repr': repr(record[key]), 'type': type(record[key]).__name__}
                for key in OWNER + FRAME_KEY if key in record}
    lookup = str(row['operation_id'])
    candidates = []
    count = 0
    for candidate_side, entries in catalog.items():
        for entry in entries:
            candidate_key = str(entry['operation_id'])
            if candidate_key == lookup or candidate_key.strip() == lookup.strip():
                count += 1
                if len(candidates) < 10:
                    candidates.append(dict(side=candidate_side, identity=identity(entry),
                        exact_lookup_key=candidate_key == lookup))
    payload = dict(field=path, side=side, lookup_key=lookup,
        row=identity(row), source_row=identity(source_row),
        current_case_operation_count=len(operations),
        same_or_whitespace_similar_candidates=candidates, candidate_count=count,
        current_case_sample=[identity(entry) for entry in operations[:5]],
        implementation=__file__)
    LOGGER.error('stage=provider_association status=failed diagnostic=%s',
                 json.dumps(payload, ensure_ascii=False))


def _number(value, path, *, nonnegative=True):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        _fail(path, 'expected finite number; map the declared unit, do not fill missing data with zero')
    if nonnegative and value < 0:
        _fail(path, 'expected nonnegative number')


def _log_provider_request(method, scope_id, kwargs):
    args = {}
    for key, value in kwargs.items():
        if key == 'raw_value':
            summary = {'type': type(value).__name__, 'content': 'omitted'}
            if isinstance(value, (str, bytes, list, tuple, dict, pd.DataFrame)):
                summary['size'] = len(value)
            args[key] = summary
        else:
            args[key] = value
    LOGGER.info(json.dumps(dict(stage='provider_request', status='calling',
        method=method, scope_id=scope_id, arguments=args), ensure_ascii=False,
        default=lambda value: repr(value)))


def records(value, path, required=()):
    if not isinstance(value, pd.DataFrame):
        _fail(path, 'expected pandas.DataFrame')
    missing = set(required) - set(value.columns)
    if missing:
        _fail(path, 'missing columns: ' + ', '.join(sorted(missing)))
    # Validate the small set of scalar identity columns before materialising rows.
    # This avoids repeating the same required-field branch for every cell in large
    # frame tables.  Opaque payload columns are deliberately excluded.
    progress('required_field_validation',rows_total=len(value),rows_processed=0)
    for key in required:
        series = value[key]
        invalid = series.isna()
        if series.dtype == object:
            invalid = invalid | series.map(lambda item: isinstance(item, str) and not item.strip())
        if invalid.any():
            index = int(invalid.to_numpy().nonzero()[0][0])
            _fail(f'{path}[{index}].{key}', 'required value missing')
    progress('dataframe_to_records',rows_total=len(value),columns=len(value.columns))
    columns = list(value.columns)
    output = []
    # itertuples avoids the intermediate list of dictionaries created by
    # DataFrame.to_dict('records'), which is material for 100k+ frame tables.
    for index, values in enumerate(value.itertuples(index=False, name=None)):
        clean = {}
        for key, item in zip(columns, values):
            if key not in RAW_FIELDS and (item is pd.NA or item is pd.NaT or
                    isinstance(item, float) and math.isnan(item)):
                item = None
            # Pandas may promote an integer ID column to float. Normalize at
            # ingestion so validation, analysis and report joins use the same
            # identity. Opaque strings (including leading zeros) stay exact.
            if key in ('operation_id', 'test_case_execution_id') and item is not None:
                item = _normalize_numeric_id(item, f'{path}[{index}].{key}')
            clean[key] = item
        output.append(clean)
        if (index+1)%10000==0:
            progress('required_field_validation',rows_total=len(value),rows_processed=index+1)
    progress('required_field_validation_complete',rows_total=len(value),rows_processed=len(output))
    return output


def _normalize_numeric_id(value, path):
    if isinstance(value, bool):
        _fail(path, 'INVALID_ID_TYPE: boolean is not an identifier; return a string or integer ID')
    if isinstance(value, Integral):
        return int(value)
    if isinstance(value, Real):
        if not math.isfinite(value) or value != int(value):
            _fail(path, 'INVALID_NUMERIC_ID: return an integer ID or preserve the original string ID')
        if abs(value) >= 2**53:
            _fail(path, 'UNSAFE_FLOAT_ID: precision may already be lost; return the original string or integer ID')
        return int(value)
    return value


def priority_is_analyzable(value):
    """Provider-defined increasing scale, not Linux nice or raw kernel prio."""
    return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value) and value <= 100


class ProviderSession:
    """One configured input range per instance; no implicit cross-run cache reuse.

    The provider owns source selection. Calls are cached only after successful
    validation. Exceptions are logged with method/context, not raw payloads.
    """
    def __init__(self, provider, *, heartbeat_seconds=30, trace_fact_cache=None):
        self.provider = provider
        self.trace_fact_cache = trace_fact_cache
        self.heartbeat_seconds=heartbeat_seconds
        self._cache = {}
        self._lock = RLock()
        self._key_locks = {}
        self._frame_identities = {}
        self._frame_query_ambiguities = {}

    def fork_catalogs(self):
        """Create an isolated heavy-data session while reusing validated catalogs.

        Heavy per-case tables and frame identities remain private to the child, so
        concurrent cases can be released independently without retaining another
        case's frame data or repeating the catalog queries.
        """
        child = ProviderSession(self.provider, heartbeat_seconds=self.heartbeat_seconds,
                                trace_fact_cache=self.trace_fact_cache)
        with self._lock:
            for key in (('applications',), ('operations',)):
                if key in self._cache:
                    child._cache[key] = self._cache[key]
        return child

    def _get(self, key, method, validate=lambda value: value, *, quiet=False,
             compact_progress=False, **kwargs):
        scope_id=sha256(repr(key).encode('utf-8')).hexdigest()[:12]
        if quiet:
            return self._get_monitored(key,method,validate,quiet=True,**kwargs)
        with ProviderProgress(method,scope_id,self.heartbeat_seconds,verbose=not compact_progress):
            return self._get_monitored(key,method,validate,**kwargs)

    def _get_monitored(self, key, method, validate, *, quiet=False, **kwargs):
        scope_id=sha256(repr(key).encode('utf-8')).hexdigest()[:12]
        with self._lock:
            gate = self._key_locks.setdefault(key, RLock())
        # Coalesce identical requests; independent requests may run concurrently.
        with gate:
            if key in self._cache:
                if not quiet:
                    LOGGER.info('stage=provider_call method=%s status=cache_hit scope_id=%s', method, scope_id)
                return self._cache[key]
            start = monotonic()
            if not quiet:
                LOGGER.info('stage=provider_call method=%s status=started scope_id=%s', method, scope_id)
            try:
                function = getattr(self.provider, method, None)
                if not callable(function):
                    _fail(method, 'provider must implement this callable')
                if not quiet: progress('provider_execution')
                _log_provider_request(method, scope_id, kwargs)
                raw=function(**kwargs)
                if not quiet:
                    progress('provider_returned',result_type=type(raw).__name__,
                             rows_total=len(raw) if isinstance(raw,(pd.DataFrame,list,dict)) else -1,
                             columns=len(raw.columns) if isinstance(raw,pd.DataFrame) else -1)
                    progress('validation')
                result = validate(raw)
                if not quiet: progress('validation_complete')
            except Exception as exc:
                LOGGER.error('stage=provider_call method=%s status=failed scope_id=%s error_type=%s elapsed_ms=%.2f',
                             method, scope_id, type(exc).__name__, (monotonic()-start)*1000)
                raise
            self._cache[key] = result
            if not quiet:
                LOGGER.info('stage=provider_call method=%s status=completed scope_id=%s elapsed_ms=%.2f',
                            method, scope_id, (monotonic()-start)*1000)
            return result

    def list_applications(self):
        def validate(value):
            if not isinstance(value, list): _fail('list_applications', 'expected list of objects')
            names = set()
            for index, row in enumerate(value):
                name = row.get('application_name') if isinstance(row, dict) else None
                if not isinstance(name, str) or not name.strip():
                    _fail(f'list_applications[{index}].application_name', 'expected nonempty name')
                names.add(name)
            return [{'application_name': name} for name in sorted(names)]
        return deepcopy(self._get(('applications',), 'list_applications', validate))

    def release_case(self, test_case_name):
        """Keep small catalogs, release heavy per-case facts and opaque values."""
        with self._lock:
            self._cache = {key:value for key,value in self._cache.items()
                           if key in (('applications',), ('operations',))}
            self._key_locks = {key:value for key,value in self._key_locks.items()
                               if key in (('applications',), ('operations',))}
            self._frame_identities.clear()
            self._frame_query_ambiguities.clear()

    def list_operations(self):
        def validate(value):
            if not isinstance(value, dict) or 'target' not in value:
                _fail('list_operations', 'expected target/baseline dictionary of DataFrames')
            result = {}
            for side in ('target', 'baseline'):
                if side not in value: continue
                rows = records(value[side], side+'.operations', OWNER +
                               ('operation_name', 'operation_index', 'operation_start_time_us', 'operation_duration_s'))
                for i, row in enumerate(rows):
                    for field in ('operation_index', 'operation_start_time_us', 'operation_duration_s'):
                        _number(row[field], f'{side}.operations[{i}].{field}')
                    if int(row['operation_index']) != row['operation_index']:
                        _fail(f'{side}.operations[{i}].operation_index', 'expected integer ordinal')
                from .operation_normalization import normalize_operations
                result[side] = normalize_operations(deduplicate_operations(rows))
            return result
        return deepcopy(self._get(('operations',), 'list_operations', validate))

    def load_event_catalog(self):
        """Load interaction/lifecycle metadata without loading either frame table.

        The vNext importer uses this narrow path once and persists the validated
        rows in its immutable import manifest.  Analysis workers therefore never
        call the provider and a provider integration does not accidentally pay
        the cost of ``load_frames`` merely to improve frame alignment.
        """
        catalog = self.list_operations()
        output = []
        for side, operations in catalog.items():
            by_case = {}
            for operation in operations:
                by_case.setdefault(operation['test_case_name'], []).append(operation)
            for test_case_name, case_operations in sorted(by_case.items()):
                ids = sorted({row['test_case_execution_id'] for row in case_operations}, key=str)
                kwargs = dict(side=side, test_case_name=test_case_name,
                              test_case_execution_ids=ids)
                by_operation = {operation_key(row): row for row in case_operations}
                def validate(value, side=side, test_case_name=test_case_name,
                             ids=ids, by_operation=by_operation):
                    rows = records(value, side+'.events',
                        OWNER + ('thread_name', 'thread_id', 'event_type',
                                 'event_start_time_us'))
                    selected = []
                    for index, row in enumerate(rows):
                        if (row['test_case_name'] != test_case_name or
                                row['test_case_execution_id'] not in ids):
                            continue
                        path = '%s.events[%d]' % (side,index)
                        operation = by_operation.get(operation_key(row))
                        if operation is None:
                            _fail(path+'.operation_id',
                                  'OPERATION_NOT_FOUND: event operation is absent from list_operations')
                        _number(row['event_start_time_us'], path+'.event_start_time_us')
                        end = row.get('event_end_time_us')
                        if end is not None:
                            _number(end, path+'.event_end_time_us')
                            if end < row['event_start_time_us']:
                                _fail(path+'.event_end_time_us', 'ends before start')
                        inherit_operation(row, operation)
                        row['side'] = side
                        allowed = ('side','test_case_name','test_case_execution_id','operation_id',
                                   'operation_name','operation_index','operation_type',
                                   'thread_name','thread_id','event_type','status',
                                   'event_start_time_us','event_end_time_us')
                        selected.append({field:row.get(field) for field in allowed
                                         if field in row})
                    return selected
                key = ('load_events_vnext',side,test_case_name,tuple(ids))
                output.extend(self._get(key,'load_events',validate,compact_progress=True,**kwargs))
        return deepcopy(output)

    def load_jank_frame_catalog(self, sides=('target','baseline')):
        """Load only provider-owned jank labels for the vNext Trace engine.

        This deliberately does not call ``load_frames`` or any Trace-fact
        extraction method.  The provider remains the authority for which
        frames are jank; vNext resolves those identities against its own Trace
        index and extracts every scheduler/function/wakeup fact itself.
        """
        requested=tuple(dict.fromkeys(str(side) for side in sides))
        if not requested or any(side not in ('target','baseline') for side in requested):
            raise ValueError('sides must contain target and/or baseline')
        catalog=self.list_operations();output=[]
        for side in requested:
            if side not in catalog:
                _fail(side+'.operations',
                      'requested Trace side is missing from provider list_operations')
            operations=catalog.get(side,[])
            by_case={}
            for operation in operations:
                by_case.setdefault(operation['test_case_name'],[]).append(operation)
            for test_case_name,case_operations in sorted(by_case.items()):
                ids=sorted({row['test_case_execution_id'] for row in case_operations},key=str)
                kwargs=dict(side=side,test_case_name=test_case_name,
                            test_case_execution_ids=ids)
                by_operation={operation_key(row):row for row in case_operations}
                def validate(value,side=side,test_case_name=test_case_name,ids=ids,
                             by_operation=by_operation,case_operations=case_operations):
                    required=OWNER+FRAME_KEY+('application_name','process_name','thread_id',
                                              'frame_start_time_us','frame_duration_ms')
                    rows=records(value,side+'.jank_frames',required);selected=[];seen=set()
                    for index,row in enumerate(rows):
                        if (row['test_case_name']!=test_case_name or
                                row['test_case_execution_id'] not in ids):continue
                        path='%s.jank_frames[%d]' % (side,index)
                        operation=by_operation.get(operation_key(row))
                        if operation is None:
                            operation=next((candidate for candidate in case_operations
                                if str(candidate['operation_id'])==str(row['operation_id'])),None)
                        if operation is None:
                            _fail(path+'.operation_id',
                                  'OPERATION_NOT_FOUND: frame operation is absent from list_operations')
                        if operation['test_case_execution_id']!=row['test_case_execution_id']:
                            _fail(path+'.test_case_execution_id','OPERATION_EXECUTION_MISMATCH')
                        for field in ('thread_id','frame_start_time_us','frame_duration_ms'):
                            _number(row[field],path+'.'+field)
                        identity=(str(row['trace_id']),str(row['frame_id']),int(row['thread_id']),
                                  float(row['frame_start_time_us']))
                        if identity in seen:
                            LOGGER.warning('stage=provider_contract status=degraded action=keep_first '
                                           'reason=duplicate_external_jank side=%s case=%s index=%d',
                                           side,test_case_name,index)
                            continue
                        seen.add(identity);inherit_operation(row,operation);row['side']=side
                        selected.append(row)
                    return selected
                key=('load_jank_frames_vnext',side,test_case_name,tuple(ids))
                output.extend(self._get(key,'load_jank_frames',validate,
                    compact_progress=True,**kwargs))
        return deepcopy(output)

    def load_case(self, test_case_name, *, mode='difference', skip_without_target_jank=False):
        if mode not in ('difference', 'optimization'): raise ValueError('invalid analysis mode')
        catalog = self.list_operations()
        output = {}
        for side in (('target', 'baseline') if mode == 'difference' else ('target',)):
            operations = [r for r in catalog.get(side, []) if r['test_case_name'] == test_case_name]
            if not operations:
                _fail(f'{side}.operations', 'requested case missing; do not treat missing comparison as zero')
            ids = sorted({r['test_case_execution_id'] for r in operations}, key=str)
            kwargs = dict(side=side, test_case_name=test_case_name, test_case_execution_ids=ids)
            by_operation = {operation_key(r): r for r in operations}
            output[side] = {'operations': operations}
            tables = [('frames', 'load_frames'), ('jank_frames', 'load_jank_frames'), ('events', 'load_events')]
            if skip_without_target_jank and side == 'target':
                tables = [tables[1], tables[0], tables[2]]
            for table, method in tables:
                def validate(value, table=table):
                    required = OWNER + (('thread_name', 'thread_id', 'event_type', 'event_start_time_us')
                        if table == 'events' else FRAME_KEY + ('application_name', 'process_name', 'thread_id',
                                                             'frame_start_time_us', 'frame_duration_ms'))
                    rows = records(value, side+'.'+table, required)
                    progress('scope_and_value_validation',rows_total=len(rows),rows_processed=0)
                    selected, seen = [], set()
                    for i, row in enumerate(rows):
                        if i and i%10000==0:
                            progress('scope_and_value_validation',rows_total=len(rows),rows_processed=i,rows_retained=len(selected))
                        path = f'{side}.{table}[{i}]'
                        if row['test_case_name'] != test_case_name or row['test_case_execution_id'] not in ids:
                            continue
                        op = by_operation.get(operation_key(row))
                        if op is None:
                            # Preserve the specific diagnostic for an ID in another execution.
                            op = next((r for r in operations if str(r['operation_id']) == str(row['operation_id'])), None)
                        if op is None:
                            _log_operation_failure(path+'.operation_id', side, row, catalog, operations,
                                {key: value[key].iloc[i] for key in OWNER + FRAME_KEY if key in value.columns})
                            _fail(path+'.operation_id',
                                'OPERATION_NOT_FOUND: no operation in the same side/case; '
                                'compare this row with list_operations() for the current side and test_case_name; '
                                'check operation_id value/type (strings are exact, including whitespace and leading zeros)')
                        if op['test_case_execution_id'] != row['test_case_execution_id']:
                            _log_operation_failure(path+'.test_case_execution_id', side, row, catalog, operations,
                                {key: value[key].iloc[i] for key in OWNER + FRAME_KEY if key in value.columns})
                            _fail(path+'.test_case_execution_id',
                                'OPERATION_EXECUTION_MISMATCH: operation_id exists but belongs to a different execution; '
                                'compare this row with the matching list_operations() row; '
                                'check test_case_execution_id value/type; do not merge different executions')
                        if table == 'events':
                            _number(row['event_start_time_us'], path+'.event_start_time_us')
                            end = row.get('event_end_time_us')
                            if end is not None:
                                _number(end, path+'.event_end_time_us')
                                if end < row['event_start_time_us']: _fail(path+'.event_end_time_us', 'ends before start')
                        else:
                            for field in ('frame_start_time_us', 'frame_duration_ms'):
                                _number(row[field], path+'.'+field)
                            identity = (str(row['frame_id']), *locator(row))
                            if identity in seen:
                                LOGGER.warning('stage=provider_contract status=degraded field=%s action=keep_first reason=duplicate_frame identity=%s',path,identity)
                                continue
                            seen.add(identity)
                            for prefix in ('', 'render_'):
                                for field in STATES + ('mean_cpu_supply',):
                                    metric_value = row.get(prefix+field)
                                    if metric_value is not None: _number(metric_value, path+'.'+prefix+field)
                            if row.get('is_display') is not None and not isinstance(row['is_display'], bool):
                                _fail(path+'.is_display', 'expected boolean or null, not a string')
                        inherit_operation(row, op)
                        selected.append(row)
                    LOGGER.info('stage=provider_scope side=%s table=%s received=%d retained=%d', side, table, len(rows), len(selected))
                    progress('scope_and_value_validation_complete',rows_total=len(rows),rows_processed=len(rows),rows_retained=len(selected))
                    return selected
                key = (method, side, test_case_name, tuple(ids))
                output[side][table] = self._get(key, method, validate, **kwargs)
                if skip_without_target_jank and side == 'target' and table == 'jank_frames' and not output[side][table]:
                    # Deliberately leave unqueried tables absent, not fake empty.
                    output['skip_reason'] = 'target_no_jank'
                    return output
            # Split analysis identities within each source table; cross-table
            # timestamps use different conventions and do not establish ambiguity.
            assign_frame_identities(output[side]['frames'], [])
            assign_frame_identities([], output[side]['jank_frames'])
            matches = match_jank_frames(output[side]['frames'], output[side]['jank_frames'])
            occupied = {frame_key(r) for r in output[side]['frames']}
            for index, row in enumerate(output[side]['jank_frames']):
                full = output[side]['frames'][matches[index]] if index in matches else None
                conflicts = [field for field in OWNER + ('application_name',) if full is not None and full[field] != row[field]]
                if full is None or conflicts:
                    if frame_key(row) in occupied:
                        row['analysis_frame_id'] = '@jank:' + json.dumps(locator(row),separators=(',',':'))
                        while frame_key(row) in occupied:
                            row['analysis_frame_id'] = '@' + row['analysis_frame_id']
                    row['full_frame_association'] = 'unconfirmed'
                    occupied.add(frame_key(row))
                    LOGGER.warning('stage=provider_association status=degraded action=retain_jank '
                        'side=%s index=%s trace_id=%s frame_id=%s start_time_us=%s reason=%s conflicting_fields=%s',
                        side,index,row['trace_id'],row['frame_id'],row['frame_start_time_us'],
                        'scope_conflict' if conflicts else 'no_unused_candidate_within_1s',conflicts)
                else:
                    row['analysis_frame_id'] = full['analysis_frame_id']
                    row['frame_identity_requires_locator'] = full['frame_identity_requires_locator']
                    row['full_frame_association'] = 'matched'
            self._register_frame_queries(side, output[side])
            if not output[side]['frames']:
                LOGGER.warning('stage=provider_scope side=%s status=no_frames case=%s reason=successful_query_returned_no_frames',side,test_case_name)
        return output

    def _register_frame_queries(self, side, tables):
        # An association alias is not a source locator. In particular, differing
        # full/jank timestamps or owners do not prove that the source frame ID
        # is ambiguous. Multiplicity is checked independently within each table.
        # Keep only conflicting IDs beyond this scan (not another full-frame
        # index); once observed, ambiguity remains until the case is released.
        with self._lock:
            for table in ('frames', 'jank_frames'):
                first = {}
                for row in tables[table]:
                    raw_key = (side, str(row['trace_id']), str(row['frame_id']))
                    position = locator(row)
                    if str(row['frame_id']) in ('-1', '-1.0'):
                        self._frame_query_ambiguities[raw_key] = 'missing_frame_number'
                    elif raw_key in first and first[raw_key] != position:
                        self._frame_query_ambiguities[raw_key] = 'multiple_locators_in_' + table
                    first.setdefault(raw_key, position)
            for table in ('frames', 'jank_frames'):
                for row in tables[table]:
                    raw_key = (side, str(row['trace_id']), str(row['frame_id']))
                    raw_identity = (row['trace_id'], row['frame_id'])
                    row['frame_identity_requires_locator'] = raw_key in self._frame_query_ambiguities
                    self._frame_identities[(side, *frame_key(row))] = raw_identity
                    self._frame_identities[raw_key] = raw_identity

    def convert(self, kind, raw_value):
        """Cache by object identity while retaining the object; never hash/parse payload."""
        method, columns = CONVERSIONS[kind]
        key = ('convert', kind, id(raw_value))
        def validate(value):
            rows = records(value, method, columns)
            for i, row in enumerate(rows):
                for field in ('duration_us', 'access_count', 'cpu_load', 'priority'):
                    if field in row: _number(row[field], f'{method}[{i}].{field}', nonnegative=field!='priority')
                if 'access_count' in row and int(row['access_count']) != row['access_count']:
                    _fail(f'{method}[{i}].access_count', 'expected integer count')
            return (raw_value, rows)
        # Conversions are routinely invoked thousands of times during a macro
        # scan.  Per-item start/progress/completion logs dominate their actual
        # cost; failures remain logged with the exact converter and rule.
        return deepcopy(self._get(key, method, validate, quiet=True, raw_value=raw_value)[1])

    def ensure_frame_query_safe(self, side, trace_id, frame_id):
        key = (side, str(trace_id), str(frame_id))
        raw_trace, raw_frame = self._frame_identities.get(key, (trace_id, frame_id))
        reason = self._frame_query_ambiguities.get((side, str(raw_trace), str(raw_frame)))
        if str(raw_frame) in ('-1', '-1.0'):
            reason = 'missing_frame_number'
        if (key not in self._frame_identities and str(frame_id).startswith('@')
                and str(frame_id).lstrip('@').startswith(('jank:', 'frame:'))):
            reason = 'unresolved_analysis_identity'
        if reason:
            message = ('FRAME_LOCATOR_REQUIRED: side=%s trace_id=%s source_frame_id=%s '
                       'analysis_frame_id=%s reason=%s; keep observations, skip only this '
                       'frame-id query; do not pass analysis aliases as source frame numbers' %
                       (side, trace_id, raw_frame, frame_id, reason))
            LOGGER.warning('stage=frame_query status=unavailable action=retain_frame %s', message)
            raise FrameLocatorRequired(message)

    def frame_statistics(self, kind, *, side, trace_id, frame_id):
        result = self.frame_statistics_many(kind, side=side,
            frames=[dict(trace_id=trace_id, frame_id=frame_id)])[0]
        if result['error'] is not None:
            raise result['error']
        return result['rows']

    def frame_statistics_many(self, kind, *, side, frames, batch_size=128):
        """Batch existing database APIs, retaining per-frame cache and failures.

        Results correspond to the input list, including duplicate aliases. A
        failed batch gets at most one single-frame fallback for each member.
        A frame omitted from a successful batch is confirmed once individually
        because legacy adapters may accidentally process only the first item.
        There is no recursive retry and failed/unsafe items are never cached.
        """
        if isinstance(batch_size, bool) or not isinstance(batch_size, Integral) or batch_size < 1:
            raise ValueError('statistics batch_size must be a positive integer')
        # Keep a predictable failure-fallback and request-size upper bound even
        # if an internal caller passes an excessively large batch size.
        batch_size = min(int(batch_size), 128)
        frames = list(frames)
        method = {'function': 'load_function_statistics', 'blocking': 'load_blocking_thread_statistics'}[kind]
        required = FRAME_KEY + (('function_name', 'call_count', 'total_time_ms', 'running_time_ms')
                               if kind=='function' else ('thread_name', 'blocked_time_ms'))
        output = [None] * len(frames)
        raw_frames, members = {}, {}
        for index, frame in enumerate(frames):
            try:
                trace_id, frame_id = frame['trace_id'], frame['frame_id']
                self.ensure_frame_query_safe(side, trace_id, frame_id)
                raw_trace, raw_frame = self._frame_identities.get(
                    (side, str(trace_id), str(frame_id)), (trace_id, frame_id))
                identity = (str(raw_trace), str(raw_frame))
                raw_frames.setdefault(identity, dict(trace_id=raw_trace, frame_id=raw_frame))
                members.setdefault(identity, []).append(index)
            except Exception as exc:
                output[index] = dict(rows=[], error=exc)

        def validate(value, requested):
            rows = records(value, method, required)
            grouped = {identity: [] for identity in requested}
            for i, row in enumerate(rows):
                identity = tuple(str(row[f]) for f in FRAME_KEY)
                if identity not in grouped:
                    _fail(f'{method}[{i}]', 'statistics identity differs from requested frames')
                for field in ('call_count', 'total_time_ms', 'running_time_ms', 'blocked_time_ms') + STATES:
                    if row.get(field) is not None: _number(row[field], f'{method}[{i}].{field}')
                if 'call_count' in row and int(row['call_count']) != row['call_count']:
                    _fail(f'{method}[{i}].call_count', 'expected integer count')
                grouped[identity].append(row)
            # Missing rows are only a provisional empty result in multi-frame
            # queries: the caller confirms them with an individual query.
            return grouped

        def cache_key(identity):
            return (method, side, *identity)

        def single(identity):
            return self._get(cache_key(identity), method,
                lambda value: validate(value, [identity])[identity], compact_progress=True,
                side=side, frames=[raw_frames[identity]])

        def record(identity, rows=None, error=None):
            for index in members[identity]:
                # Opaque cells must reach the converter unchanged. Copying an
                # arbitrary object can change its meaning and defeats identity caching.
                copied=[{k:(v if k in RAW_FIELDS else deepcopy(v)) for k,v in row.items()}
                        for row in rows] if rows is not None else []
                output[index] = dict(rows=copied, error=error)

        # Coalesce overlapping requests within one session. Application/case
        # sessions remain independent, and function/blocking kinds have separate
        # gates. No provider work executes while holding the global cache lock.
        with self._lock:
            gate = self._key_locks.setdefault(('statistics_batch', method, side), RLock())
        with gate:
            missing = []
            for identity in raw_frames:
                key = cache_key(identity)
                if key in self._cache:
                    record(identity, rows=self._cache[key])
                else:
                    missing.append(identity)
            cached_count = len(raw_frames) - len(missing)
            fallback_count = 0
            confirmation_count = 0
            if missing:
                LOGGER.info('stage=statistics_batch status=started kind=%s side=%s requested_frames=%d '
                            'unique_frames=%d cache_hits=%d query_frames=%d batch_size=%d',
                            kind, side, len(frames), len(raw_frames), cached_count, len(missing), batch_size)
            for offset in range(0, len(missing), batch_size):
                chunk = missing[offset:offset + batch_size]
                batch_key = ('statistics_batch_result', method, side, tuple(chunk))
                try:
                    if len(chunk) == 1:
                        found = {chunk[0]: single(chunk[0])}
                    else:
                        found = self._get(batch_key, method,
                            lambda value: validate(value, chunk), compact_progress=True,
                            side=side, frames=[raw_frames[identity] for identity in chunk])
                        for identity, rows in found.items():
                            if rows:
                                self._cache[cache_key(identity)] = rows
                        # A flat table has no per-request completion envelope.
                        # Do not let an adapter that reads only frames[0]
                        # silently convert all other requested frames to empty.
                        unrepresented = [identity for identity, rows in found.items() if not rows]
                        for identity in unrepresented:
                            confirmation_count += 1
                            try:
                                found[identity] = single(identity)
                            except Exception as item_error:
                                del found[identity]
                                record(identity, error=item_error)
                    for identity, rows in found.items():
                        record(identity, rows=rows)
                except Exception as exc:
                    if len(chunk) == 1:
                        record(chunk[0], error=exc)
                    else:
                        LOGGER.warning('stage=statistics_batch status=failed kind=%s side=%s frames=%d '
                                       'action=single_frame_fallback max_fallback_calls=%d error_code=%s error=%s',
                                       kind, side, len(chunk), len(chunk),
                                       getattr(exc, 'code', None) or type(exc).__name__, exc)
                        # One bounded pass isolates invalid/provider-failed
                        # frames; good records before/after them stay usable.
                        for identity in chunk:
                            fallback_count += 1
                            try:
                                record(identity, rows=single(identity))
                            except Exception as item_error:
                                record(identity, error=item_error)
                finally:
                    self._cache.pop(batch_key, None)
                LOGGER.info('stage=statistics_batch event=progress status=progress kind=%s side=%s completed=%d '
                            'total=%d fallback_calls=%d empty_confirmation_calls=%d', kind, side,
                            min(offset + len(chunk), len(missing)), len(missing), fallback_count, confirmation_count)
            if missing:
                LOGGER.info('stage=statistics_batch status=completed kind=%s side=%s requested_frames=%d '
                            'available_or_empty=%d failed=%d cache_hits=%d fallback_calls=%d empty_confirmation_calls=%d',
                            kind, side, len(frames), sum(item['error'] is None for item in output),
                            sum(item['error'] is not None for item in output), cached_count, fallback_count, confirmation_count)
        return output

    def extract_frames(self, *, side, trace_id, frame_ids):
        """Resolve analysis aliases, query/cache raw IDs once, return by alias."""
        identities = {}
        raw_frames = {}
        for frame_id in frame_ids:
            self.ensure_frame_query_safe(side, trace_id, frame_id)
            raw_trace, raw_frame = self._frame_identities.get(
                (side, str(trace_id), str(frame_id)), (trace_id, frame_id))
            identities[str(frame_id)] = (raw_trace, raw_frame)
            raw_frames[str(raw_frame)] = raw_frame
        if not identities:
            return {}
        if all(('extract_frame',side,str(raw_trace),str(raw_frame)) in self._cache
               for raw_trace, raw_frame in identities.values()):
            # A later query for new frames may hold this Trace's extraction lock
            # for minutes. Already available in-memory facts need not wait.
            LOGGER.info('stage=trace_cache event=completed status=completed side=%s trace_id=%s '
                        'requested_frames=%d memory_hits=%d disk_hits=0 extraction_frames=0',
                        side,trace_id,len(raw_frames),len(raw_frames))
            return {alias:deepcopy(self._cache[('extract_frame',side,str(raw_trace),str(raw_frame))])
                    for alias,(raw_trace,raw_frame) in identities.items()}
        with self._lock:
            gate = self._key_locks.setdefault(('trace_extraction', side, str(trace_id)), RLock())
        with gate, (self.trace_fact_cache.trace_lock(side, trace_id) if self.trace_fact_cache else nullcontext()):
            disk_hits = 0
            for fid, raw_frame in raw_frames.items():
                cache_key = ('extract_frame',side,str(trace_id),fid)
                if cache_key in self._cache or self.trace_fact_cache is None:
                    continue
                raw_trace = next(iter(identities.values()))[0]
                saved = self.trace_fact_cache.get(side, trace_id, 'frame', fid,
                    lambda value, raw_frame=raw_frame: self._validate_frame(value, raw_trace, raw_frame))
                if saved is not None:
                    self._cache[cache_key] = saved
                    disk_hits += 1
            missing = [fid for fid in raw_frames if ('extract_frame',side,str(trace_id),fid) not in self._cache]
            LOGGER.info('stage=trace_cache event=completed status=completed side=%s trace_id=%s '
                        'requested_frames=%d memory_hits=%d disk_hits=%d extraction_frames=%d',
                        side,trace_id,len(raw_frames),len(raw_frames)-len(missing)-disk_hits,disk_hits,len(missing))
            batch = getattr(self.provider, 'extract_frame_facts_batch', None)
            if missing and callable(batch):
                raw_trace = next(iter(identities.values()))[0]
                def validate(values):
                    if not isinstance(values, list):
                        _fail('extract_frame_facts_batch', 'expected list of frame fact objects')
                    found = {}
                    for index, value in enumerate(values):
                        path = f'extract_frame_facts_batch[{index}]'
                        if not isinstance(value, dict): _fail(path, 'expected frame object')
                        fid = str(value.get('frame_id'))
                        if fid not in missing or fid in found:
                            _fail(path+'.frame_id', 'unexpected or duplicate frame identity')
                        found[fid] = self._validate_frame(value, raw_trace, raw_frames[fid], path)
                    if set(found) != set(missing):
                        _fail('extract_frame_facts_batch', 'missing requested frames; return every requested frame, do not silently omit failures')
                    return found
                LOGGER.info('stage=trace_batch status=started requested_frames=%d cached_frames=%d extraction_frames=%d',
                            len(raw_frames),len(raw_frames)-len(missing),len(missing))
                batch_key = ('extract_frame_batch',side,str(trace_id),tuple(sorted(missing)))
                found = self._get(batch_key,
                                  'extract_frame_facts_batch',validate,compact_progress=True,
                                  side=side,trace_id=raw_trace,
                                  frame_ids=[raw_frames[fid] for fid in missing])
                for fid, value in found.items():
                    self._cache[('extract_frame',side,str(trace_id),fid)] = value
                    if self.trace_fact_cache is not None:
                        self.trace_fact_cache.put(side, trace_id, 'frame', fid, value)
                self._cache.pop(batch_key, None)  # only retain canonical per-frame entries
            elif missing:
                LOGGER.info('stage=trace_batch status=legacy_single_frame_fallback extraction_frames=%d',len(missing))
                for fid in missing:
                    value = self._extract_frame_single(side=side,trace_id=next(iter(identities.values()))[0],frame_id=raw_frames[fid])
                    if self.trace_fact_cache is not None:
                        self.trace_fact_cache.put(side, trace_id, 'frame', fid, value)
            return {alias:deepcopy(self._cache[('extract_frame',side,str(raw_trace),str(raw_frame))])
                    for alias,(raw_trace,raw_frame) in identities.items()}

    @staticmethod
    def _validate_frame(value, trace_id, frame_id, path='extract_frame_facts'):
        if not isinstance(value, dict): _fail(path, 'expected dictionary')
        for field, expected in (('trace_id',trace_id), ('frame_id',frame_id)):
            if str(value.get(field)) != str(expected): _fail(path+'.'+field, 'identity mismatch')
        for role in ('main_thread', 'render_thread'):
            thread = value.get(role)
            if not isinstance(thread, dict): _fail(path+'.'+role, 'expected thread object')
            validate_tree(thread.get('function_trees'), path+'.'+role+'.function_trees')
        validate_tree(value.get('wakeup_trees'), path+'.wakeup_trees', wakeup=True)
        return deepcopy(value)

    def extract_frame(self, *, side, trace_id, frame_id):
        return self.extract_frames(side=side,trace_id=trace_id,frame_ids=[frame_id])[str(frame_id)]

    def _extract_frame_single(self, *, side, trace_id, frame_id):
        trace_id, frame_id = self._frame_identities.get((side,str(trace_id),str(frame_id)), (trace_id,frame_id))
        def validate(value):
            return self._validate_frame(value,trace_id,frame_id)
        return deepcopy(self._get(('extract_frame',side,str(trace_id),str(frame_id)), 'extract_frame_facts', validate,
                                  compact_progress=True,
                                  side=side,trace_id=trace_id,frame_id=frame_id))

    @staticmethod
    def _validate_thread(value, trace_id, interval):
        if not isinstance(value, dict):
            _fail('extract_thread_interval_facts', 'expected dictionary with function_trees')
        for field, expected in dict(trace_id=trace_id, **interval).items():
            if value.get(field) != expected:
                _fail('extract_thread_interval_facts.'+field, 'request identity/range mismatch')
        validate_tree(value.get('function_trees'), 'function_trees')
        if 'wakeup_trees' not in value:
            LOGGER.warning('stage=thread_facts status=partial reason=WAKEUP_TREES_MISSING '
                           'trace_id=%s thread_id=%s start_time_us=%s end_time_us=%s '
                           'action=return_wakeup_trees_in_thread_interval_payload; function_analysis_retained',
                           trace_id, interval['thread_id'], interval['start_time_us'], interval['end_time_us'])
        else:
            path = 'extract_thread_interval_facts.wakeup_trees'
            validate_tree(value['wakeup_trees'], path, wakeup=True)
            if len(value['wakeup_trees']) != 1:
                _fail(path, 'expected one queried-thread root; no blocking means root.children=[]')
            root = value['wakeup_trees'][0]
            for field in ('thread_id', 'start_time_us', 'end_time_us'):
                if root.get(field) != interval[field]:
                    _fail(path+'[0].'+field, 'root must match requested thread and interval')
        return deepcopy(value)

    def extract_thread(self, *, side, trace_id, thread_id, start_time_us, end_time_us):
        result = self.extract_threads(side=side, trace_id=trace_id, intervals=[dict(
            thread_id=thread_id, start_time_us=start_time_us, end_time_us=end_time_us)])[0]
        if result['error'] is not None:
            raise result['error']
        return result['payload']

    def extract_threads(self, *, side, trace_id, intervals):
        """One Trace, exact intervals, aligned results; only uncached requests are sent."""
        intervals = list(intervals)
        keys, requested = [], {}
        for i, interval in enumerate(intervals):
            if not isinstance(interval, dict) or set(interval) != {'thread_id','start_time_us','end_time_us'}:
                _fail(f'extract_threads.intervals[{i}]', 'expected thread_id, start_time_us, end_time_us')
            tid, start, end = (interval[k] for k in ('thread_id','start_time_us','end_time_us'))
            if isinstance(tid, bool) or not isinstance(tid, (str, Integral, Real)) or not str(tid).strip():
                _fail(f'extract_threads.intervals[{i}].thread_id', 'expected thread identifier')
            if isinstance(tid, Real): _number(tid, 'extract_thread.thread_id', nonnegative=False)
            _number(start, 'extract_thread.start_time_us')
            _number(end, 'extract_thread.end_time_us')
            if end <= start: _fail('extract_thread.end_time_us', 'must be greater than start')
            key = (tid, start, end)
            keys.append(key)
            requested.setdefault(key, dict(interval))
        if not keys:
            return []
        def memory_key(key):
            return ('extract_thread',side,trace_id,*key)
        def output(errors):
            return [dict(payload=deepcopy(self._cache.get(memory_key(key))), error=errors.get(key)) for key in keys]
        if all(memory_key(key) in self._cache for key in requested):
            return output({})
        with self._lock:
            gate = self._key_locks.setdefault(('trace_extraction',side,str(trace_id)), RLock())
        with gate, (self.trace_fact_cache.trace_lock(side, trace_id) if self.trace_fact_cache else nullcontext()):
            disk_hits = 0
            for key, interval in requested.items():
                if memory_key(key) in self._cache or self.trace_fact_cache is None:
                    continue
                saved = self.trace_fact_cache.get(side, trace_id, 'thread', [str(key[0]),*key[1:]],
                    lambda value, interval=interval: self._validate_thread(value,trace_id,interval))
                if saved is not None:
                    self._cache[memory_key(key)] = saved
                    disk_hits += 1
            missing = [key for key in requested if memory_key(key) not in self._cache]
            LOGGER.info('stage=trace_cache event=completed status=completed side=%s trace_id=%s kind=thread '
                        'requested_intervals=%d memory_hits=%d disk_hits=%d extraction_intervals=%d',
                        side,trace_id,len(requested),len(requested)-len(missing)-disk_hits,disk_hits,len(missing))
            errors = {}
            def store(key, value):
                if self.trace_fact_cache is not None:
                    self.trace_fact_cache.put(side, trace_id, 'thread', [str(key[0]),*key[1:]], value)
                self._cache[memory_key(key)] = value
            batch = getattr(self.provider, 'extract_thread_interval_facts_batch', None)
            if missing and callable(batch):
                def validate(values):
                    if not isinstance(values, list):
                        _fail('extract_thread_interval_facts_batch', 'expected list of thread interval objects')
                    found = {}
                    expected = set(missing)
                    for index, value in enumerate(values):
                        path = f'extract_thread_interval_facts_batch[{index}]'
                        if not isinstance(value, dict): _fail(path, 'expected interval object')
                        key = tuple(value.get(f) for f in ('thread_id','start_time_us','end_time_us'))
                        try:
                            accepted = key in expected and key not in found
                        except TypeError:
                            accepted = False
                        if not accepted: _fail(path, 'unexpected or duplicate thread/interval identity')
                        found[key] = self._validate_thread(value,trace_id,requested[key])
                    if set(found) != expected:
                        _fail('extract_thread_interval_facts_batch', 'missing requested intervals; do not silently omit failures')
                    return found
                batch_key = ('extract_thread_batch',side,str(trace_id),tuple(missing))
                try:
                    found = self._get(batch_key, 'extract_thread_interval_facts_batch', validate,
                        compact_progress=True, side=side,trace_id=trace_id,intervals=[requested[k] for k in missing])
                    for key, value in found.items():
                        store(key,value)
                except Exception as exc:
                    errors.update((key,exc) for key in missing if memory_key(key) not in self._cache)
                    LOGGER.warning('stage=thread_batch status=failed side=%s trace_id=%s intervals=%d '
                                   'error_type=%s action=retain_cached_no_single_retry',side,trace_id,len(missing),type(exc).__name__)
                finally:
                    self._cache.pop(batch_key,None)
            elif missing:
                method = getattr(self.provider,'extract_thread_interval_facts',None)
                LOGGER.info('stage=thread_batch status=legacy_single_interval_fallback side=%s trace_id=%s intervals=%d',
                            side,trace_id,len(missing))
                for key in missing:
                    try:
                        if not callable(method):
                            raise NotImplementedError('thread interval extraction unavailable')
                        value = self._get(memory_key(key),'extract_thread_interval_facts',
                            lambda value, key=key: self._validate_thread(value,trace_id,requested[key]),
                            compact_progress=True,side=side,trace_id=trace_id,**requested[key])
                        store(key,value)
                    except Exception as exc:
                        errors[key] = exc
                        LOGGER.warning('stage=thread_batch status=failed side=%s trace_id=%s interval=%s '
                                       'error_type=%s action=continue_other_intervals',side,trace_id,key,type(exc).__name__)
            return output(errors)


def validate_tree(roots, path, *, wakeup=False):
    """Iterative structural checks. No synthetic scheduler slices or parent data."""
    if not isinstance(roots, list): _fail(path, 'expected list of roots')
    stack = [(node, f'{path}[{i}]', None) for i,node in enumerate(roots)]
    seen = set()
    root_threads = set()
    while stack:
        node, current, parent_range = stack.pop()
        if not isinstance(node, dict): _fail(current, 'expected node object')
        if id(node) in seen: _fail(current, 'cyclic or shared node; each occurrence must be independent')
        seen.add(id(node))
        name = 'thread_name' if wakeup else 'function_name'
        if not isinstance(node.get(name), str) or not node[name].strip(): _fail(current+'.'+name, 'required name missing')
        if wakeup and node.get('thread_id') is None: _fail(current+'.thread_id', 'required for on-demand thread extraction')
        is_root = parent_range is None
        duration_field = ('end_time_us' if is_root else 'blocked_duration_us') if wakeup else 'duration_us'
        for field in ('start_time_us', duration_field):
            _number(node.get(field), current+'.'+field)
        start = node['start_time_us']
        end = node[duration_field] if wakeup and is_root else start+node[duration_field]
        if wakeup:
            if end <= start: _fail(current+'.'+duration_field, 'interval must have positive duration')
            if is_root:
                if 'blocked_duration_us' in node:
                    _fail(current+'.blocked_duration_us', 'root describes full analysis range; use end_time_us, not a blocking event duration')
                identity=str(node['thread_id'])
                if identity in root_threads: _fail(current+'.thread_id', 'one full-range root per thread; put repeated blocking events in children')
                root_threads.add(identity)
            elif start < parent_range[0] or end > parent_range[1]:
                _fail(current, 'blocking event must be within parent analysis/dependency interval; check microsecond units and event association')
        for field in STATES:
            if node.get(field) is not None: _number(node[field], current+'.'+field)
        children = node.get('children')
        if not isinstance(children, list): _fail(current+'.children', 'expected list')
        stack.extend((child, f'{current}.children[{i}]', (start,end)) for i,child in enumerate(children))
