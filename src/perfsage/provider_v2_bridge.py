"""Translate the public provider contract inside PerfSage, never in source adapters."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
from threading import BoundedSemaphore

from .provider_v2 import STATES, RAW_FIELDS
from .trace_context import TraceQueryResult
from .operation_normalization import logical_operations, operation_key
from .frame_identity import frame_key

LOGGER = logging.getLogger('perfsage.pipeline')
STATE_MAP = dict(zip(STATES, ('running_time', 'runnable_time', 'sleep_time', 'interrupt_sleep_time', 'io_cost')))
STATE_MAP['mean_cpu_supply'] = 'mean_supply'


def engine_contexts(case, session=None):
    """One source case read, all actual apps retained as independent engine jobs."""
    from .system_perspectives import collect_system_observations
    system_observations=collect_system_observations(case,session) if session is not None else []
    sides = {}
    for side, tables in case.items():
        operations = {operation_key(r): r for r in tables['operations']}
        converted = {'frames': [], 'jank_frames': [], 'events': [], 'operations': [], 'trace_metadata': []}
        def owner(row):
            op = operations[operation_key(row)]
            return dict(test_scene_name=row['test_case_name'], test_scene_trial_id=str(row['test_case_execution_id']),
                        atom_scene_operate_id=str(row['operation_id']), operation_ordinal=op['operation_index'],
                        atom_scene_operation=op['operation_name'], operation_type=op.get('operation_type'),
                        current_page=op.get('cur_page'), next_page=op.get('next_page'))
        for table in ('frames', 'jank_frames'):
            for row in tables[table]:
                result = owner(row)
                result.update(app_name=row['application_name'], trace_path_id=str(row['trace_id']),
                              function_name=frame_key(row)[1], source_frame_id=row['frame_id'], kernel_time=row['frame_start_time_us'],
                              function_cost=row['frame_duration_ms'], process_name=row['process_name'], thread_id=row['thread_id'])
                result['frame_source'] = 'jank_only' if row.get('full_frame_association')=='unconfirmed' else 'full'
                for field in ('is_display', 'trace_url', 'oss_cause', 'priority'):
                    if row.get(field) is not None: result[field] = row[field]
                for prefix, out in (('', ''), ('render_', 'rt_')):
                    for field, target in STATE_MAP.items():
                        # Source currently reports unreliable RenderThread supply
                        # (usually zero). Disabled, not evidence of low supply.
                        if prefix == 'render_' and field == 'mean_cpu_supply':
                            continue
                        if row.get(prefix+field) is not None: result[out+target] = row[prefix+field]
                # Raw cells are intentionally excluded from analysis hashes/artifacts.
                converted[table].append(result)
        # Algorithms operate on observed frames, including real jank records
        # absent from the full table. Never modify the raw full table or claim
        # this is a successful association. Provenance is explicit.
        converted['frames'].extend(deepcopy(r) for r in converted['jank_frames'] if r['frame_source']=='jank_only')
        for row in logical_operations(tables['operations']):
            converted['operations'].append(dict(owner(row), atom_scene_operate_begin_time=row['operation_start_time_us'],
                                                 atom_scene_duration=row['operation_duration_s'],
                                                 operation_segments_us=row['operation_segments_us'],
                                                 source_operation_ids=row['source_operation_ids']))
        for row in tables['events']:
            kind = row['event_type']
            converted['events'].append(dict(owner(row), thread_name=row['thread_name'], thread_id=row['thread_id'],
                timestamp=row['event_start_time_us'], end_timestamp=row.get('event_end_time_us'),
                status='input' if kind in ('click','swipe') else kind, type=kind))
        sides[side] = converted
    applications = sorted({r['app_name'] for r in sides['target']['frames']})
    result = {}
    for app in applications:
        context = {'schema_version': 'operation_context/0.1', 'analysis': {'pipeline_type': 'android_app'}, 'baseline': {}}
        for side, tables in sides.items():
            frames = [r for r in tables['frames'] if r['app_name']==app]
            # Events may belong to another source fragment of the same logical
            # operation. A fragment without observed frames must not lose its events.
            processes = {(r['test_scene_trial_id'], r['operation_ordinal'], r['process_name']) for r in frames}
            context[side] = {
                'frames': deepcopy(frames),
                'jank_frames': [deepcopy(r) for r in tables['jank_frames'] if r['app_name']==app],
                'operations': [dict(r, app_name=app) for r in tables['operations']],
                'events': [dict(r, app_name=app) for r in tables['events']
                           if (r['test_scene_trial_id'], r['operation_ordinal'], r['thread_name']) in processes],
                'trace_metadata': [],
            }
        result[app] = context
        context['system_observations']=[r for r in system_observations if r['app']==app]
    return result


def _function_nodes(nodes, prefix):
    return [dict(node_id=f'{prefix}.{i}', event_name=n['function_name'], start_time_us=n['start_time_us'],
                 duration_us=n['duration_us'], children=_function_nodes(n['children'], f'{prefix}.{i}'),
                 **{field: n[field] for field in STATES if n.get(field) is not None}) for i,n in enumerate(nodes)]


def _wakeup_nodes(nodes, prefix='wake', *, roots=True):
    return [dict(node_id=f'{prefix}.{i}', thread_id=n['thread_id'], thread_name=n['thread_name'],
                 dependency_start_time_us=n['start_time_us'],
                 dependency_end_time_us=n['end_time_us'] if roots else n['start_time_us']+n['blocked_duration_us'],
                 analysis_scope_root=roots,
                 scheduler_slices=[],
                 scheduler_totals_us={state: n[field]*1000 for field,state in zip(STATES,('running','runnable','sleep','d','io')) if n.get(field) is not None},
                 children=_wakeup_nodes(n['children'],f'{prefix}.{i}',roots=False)) for i,n in enumerate(nodes)]


class ProviderV2Bridge:
    def __init__(self, session, *, trace_workers=8, query_gate=None):
        if isinstance(trace_workers, bool) or not isinstance(trace_workers, int) or trace_workers < 1:
            raise ValueError('trace_workers must be a positive integer')
        self.session = session
        self.trace_workers = trace_workers
        # The same bridge can serve multiple concurrently running analyzers.
        # Share the cap across their batches and optional thread queries; the
        # caller may also share a gate across separate case-owned bridges.
        self._query_gate = query_gate if query_gate is not None else BoundedSemaphore(trace_workers)

    def capabilities(self):
        return ['frame_call_tree', 'frame_wakeup_tree']

    def extract_thread(self, **request):
        result = self.extract_threads([request])[0]
        if result['error'] is not None:
            raise result['error']
        return result['payload']

    def extract_threads(self, requests):
        """Batch same-side/Trace intervals; independent Traces share the global cap."""
        requests = list(requests)
        groups, output = {}, [None]*len(requests)
        for index, request in enumerate(requests):
            try:
                group = (request['side'],str(request['trace_id']))
                interval = {field:request[field] for field in ('thread_id','start_time_us','end_time_us')}
                groups.setdefault(group, []).append((index, request['trace_id'], interval))
            except (TypeError, KeyError) as exc:
                output[index] = dict(payload=None,error=exc)

        def extract_group(group, members):
            try:
                with self._query_gate:
                    results = self.session.extract_threads(side=group[0],trace_id=members[0][1],
                                                          intervals=[m[2] for m in members])
                if len(results) != len(members):
                    raise ValueError('extract_threads must return one result per interval')
            except Exception as exc:
                results = [dict(payload=None,error=exc) for _ in members]
                LOGGER.warning('stage=thread_batch status=failed side=%s trace_id=%s error_type=%s '
                               'action=continue_other_traces',group[0],group[1],type(exc).__name__)
            return members, results

        def retain(members, results):
            for member, result in zip(members, results):
                output[member[0]] = result

        if len(groups) > 1 and self.trace_workers > 1:
            with ThreadPoolExecutor(max_workers=min(self.trace_workers,len(groups)),
                                    thread_name_prefix='perfsage-thread-trace') as pool:
                pending = [pool.submit(extract_group,group,members) for group,members in groups.items()]
                for future in as_completed(pending):
                    retain(*future.result())
        else:
            for group,members in groups.items():
                retain(*extract_group(group,members))
        return output

    def query_batch(self, queries):
        queries = list(queries)
        groups = {}
        unsafe = {}
        for query in queries:
            if query.fact_type in self.capabilities():
                try:
                    self.session.ensure_frame_query_safe(query.side, query.frame_key['trace_path_id'],query.frame_key['function_name'])
                except Exception as exc:
                    unsafe[query.query_id] = exc
                    continue
                groups.setdefault((query.side,str(query.frame_key['trace_path_id'])), []).append(query)
        extracted, failures = {}, {}

        def extract_group(group, members):
            side, trace_id = group
            try:
                # Each Trace stays batched. ProviderSession additionally
                # coalesces concurrent requests for the same Trace/cache key.
                with self._query_gate:
                    frames = self.session.extract_frames(side=side,trace_id=trace_id,
                        frame_ids=[q.frame_key['function_name'] for q in members])
                return group, frames, None
            except Exception as exc:
                return group, None, exc

        def retain(group, frames, error):
            if error is not None:
                failures[group] = error
            else:
                extracted[group] = frames

        if len(groups) > 1 and self.trace_workers > 1:
            with ThreadPoolExecutor(max_workers=min(self.trace_workers, len(groups)),
                                    thread_name_prefix='perfsage-trace') as pool:
                pending = [pool.submit(extract_group, group, members) for group, members in groups.items()]
                for future in as_completed(pending):
                    retain(*future.result())
        else:
            for group, members in groups.items():
                retain(*extract_group(group, members))
        results = []
        for query in queries:
            try:
                if query.fact_type not in self.capabilities():
                    results.append(TraceQueryResult(query.query_id, 'unsupported')); continue
                if query.query_id in unsafe: raise unsafe[query.query_id]
                group = (query.side,str(query.frame_key['trace_path_id']))
                if group in failures: raise failures[group]
                frame = extracted[group][str(query.frame_key['function_name'])]
                if query.fact_type=='frame_call_tree':
                    threads = []
                    for role, label in (('main_thread','main'),('render_thread','render_thread')):
                        item = frame[role]
                        threads.append(dict(thread_role=label,thread_id=item.get('thread_id'),
                            thread_name=item.get('thread_name',''),roots=_function_nodes(item['function_trees'],role)))
                    payload = dict(schema_version='frame_call_tree/0.1',threads=threads)
                    exists = any(t['roots'] for t in threads)
                else:
                    payload = dict(schema_version='frame_wakeup_tree/0.1',
                        direction='blocked_thread_to_upstream_dependency',roots=_wakeup_nodes(frame['wakeup_trees']))
                    exists = bool(payload['roots'])
                results.append(TraceQueryResult(query.query_id, 'available' if exists else 'empty',
                    facts=[payload] if exists else [], coverage={'complete': True},
                    source={'provider_contract': 'v2', 'coverage_assumption': 'successful extraction; upstream truncation not detectable'}))
            except Exception as exc:
                error_code = getattr(exc, 'code', None) or type(exc).__name__
                message = str(exc) or type(exc).__name__
                LOGGER.warning('stage=provider_bridge status=failed action=continue_other_frames side=%s '
                               'frame=%s error_code=%s error=%s',
                               query.side, query.frame_key, error_code, message)
                results.append(TraceQueryResult(query.query_id,'error',error_code=error_code,
                                               message=message))
        return results

    def _statistics(self, kind, side, frame_keys):
        frame_keys = list(frame_keys)
        if not frame_keys:
            return []
        output = []
        payload_field = 'frame_func_info' if kind=='function' else 'blocking_threads'
        try:
            with self._query_gate:
                results = self.session.frame_statistics_many(kind, side=side,
                    frames=[dict(trace_id=key['trace_path_id'], frame_id=key['function_name']) for key in frame_keys])
            if not isinstance(results, list) or len(results) != len(frame_keys):
                raise ValueError('frame_statistics_many must return one result per requested frame')
        except Exception as exc:
            results = [dict(rows=[], error=exc) for _ in frame_keys]
        for key, result in zip(frame_keys, results):
            try:
                if result['error'] is not None:
                    raise result['error']
                rows = result['rows']
                converted = []
                cacheable = True
                for row in rows:
                    if kind=='function':
                        converted.append(dict(function_name=row['function_name'],cnt=row['call_count'],
                                              total_time=row['total_time_ms'],running_time=row['running_time_ms']))
                    else:
                        item = dict(thread_name=row['thread_name'],cost=row['blocked_time_ms'])
                        fields = dict(STATE_MAP, uninterruptible_sleep_time_ms='d_time', io_wait_time_ms='io_time', priority='priority')
                        for field, target in fields.items():
                            if row.get(field) is not None: item[target]=row[field]
                        if row.get('thread_id') is not None: item['thread_id']=row['thread_id']
                        # Convert only when selected frame statistics are consumed,
                        # not while loading the full case. Never expose raw cells.
                        if row.get('io_file_data') is not None:
                            try:
                                with self._query_gate:
                                    files=self.session.convert('io_file',row['io_file_data'])
                                item['io_files']=[dict(file_name=f['file_name'],access_count=int(f['access_count'])) for f in files]
                                item['io_files_status']='available' if files else 'empty'
                            except Exception as exc:
                                cacheable=False
                                item['io_files_status']='error'
                                LOGGER.warning('stage=blocking_io_conversion status=failed action=retain_thread_statistics '
                                    'side=%s trace_id=%s frame_id=%s thread_name=%s thread_id=%s '
                                    'method=convert_io_file_data error_type=%s',side,key.get('trace_path_id'),
                                    key.get('function_name'),row['thread_name'],row.get('thread_id'),type(exc).__name__)
                        converted.append(item)
                output.append(dict(frame_key=dict(key),status='available' if converted else 'empty',cacheable=cacheable,
                                   **{payload_field:converted}))
            except Exception as exc:
                # A frame-id-only provider cannot resolve every observed frame.
                # Keep that frame's failure explicit without discarding earlier
                # successes or preventing later frames from being queried.
                error_code = getattr(exc, 'code', None) or type(exc).__name__
                message = str(exc) or type(exc).__name__
                LOGGER.warning('stage=provider_statistics status=failed action=continue_other_frames '
                               'kind=%s side=%s trace_id=%s analysis_frame_id=%s error_code=%s error=%s',
                               kind, side, key.get('trace_path_id'), key.get('function_name'), error_code, message)
                output.append(dict(frame_key=dict(key),status='error',error_code=error_code,
                                   message=message,**{payload_field:[]}))
        return output

    def load_frame_function_stats(self, *, side, frame_keys):
        return self._statistics('function',side,frame_keys)

    def load_frame_blocking_stats(self, *, side, frame_keys):
        return self._statistics('blocking',side,frame_keys)
