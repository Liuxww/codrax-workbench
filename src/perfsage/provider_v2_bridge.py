"""Translate the public provider contract inside PerfSage, never in source adapters."""
from copy import deepcopy
import logging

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
            processes = {(r['test_scene_trial_id'], r['atom_scene_operate_id'], r['process_name']) for r in frames}
            context[side] = {
                'frames': deepcopy(frames),
                'jank_frames': [deepcopy(r) for r in tables['jank_frames'] if r['app_name']==app],
                'operations': [dict(r, app_name=app) for r in tables['operations']],
                'events': [dict(r, app_name=app) for r in tables['events']
                           if (r['test_scene_trial_id'], r['atom_scene_operate_id'], r['thread_name']) in processes],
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
    def __init__(self, session):
        self.session = session

    def capabilities(self):
        return ['frame_call_tree', 'frame_wakeup_tree']

    def extract_thread(self, **request):
        if not callable(getattr(self.session.provider,'extract_thread_interval_facts',None)):
            raise NotImplementedError('thread interval extraction unavailable')
        return self.session.extract_thread(**request)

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
        for (side,trace_id), members in groups.items():
            try:
                extracted[(side,trace_id)] = self.session.extract_frames(side=side,trace_id=trace_id,
                    frame_ids=[q.frame_key['function_name'] for q in members])
            except Exception as exc:
                failures[(side,trace_id)] = exc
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
                LOGGER.error('stage=provider_bridge status=failed side=%s frame=%s error_type=%s',
                             query.side, query.frame_key, type(exc).__name__)
                results.append(TraceQueryResult(query.query_id,'error',error_code=type(exc).__name__,
                                               message='provider extraction failed; see provider_call / provider_contract log'))
        return results

    def _statistics(self, kind, side, frame_keys):
        output = []
        for key in frame_keys:
            rows = self.session.frame_statistics(kind, side=side,trace_id=key['trace_path_id'],frame_id=key['function_name'])
            converted = []
            for row in rows:
                if kind=='function':
                    converted.append(dict(function_name=row['function_name'],cnt=row['call_count'],
                                          total_time=row['total_time_ms'],running_time=row['running_time_ms']))
                else:
                    item = dict(thread_name=row['thread_name'],cost=row['blocked_time_ms'])
                    fields = dict(STATE_MAP, uninterruptible_sleep_time_ms='d_time', io_wait_time_ms='io_time', priority='priority')
                    for field, target in fields.items():
                        if row.get(field) is not None: item[target]=row[field]
                    converted.append(item)
            output.append(dict(frame_key=dict(key),status='available' if converted else 'empty',
                               **{'frame_func_info' if kind=='function' else 'blocking_threads':converted}))
        return output

    def load_frame_function_stats(self, *, side, frame_keys):
        return self._statistics('function',side,frame_keys)

    def load_frame_blocking_stats(self, *, side, frame_keys):
        return self._statistics('blocking',side,frame_keys)
