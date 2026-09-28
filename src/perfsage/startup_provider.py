"""Compatibility helpers for historical provider-produced startup facts.

The formal startup pipeline no longer imports this module.  Providers now
return only startup locators; PerfSage reads and interprets the Trace itself.
The converters remain temporarily available for callers that need to read old
cached artifacts, not as an active production extraction path.
"""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from uuid import uuid4
from .provider_v2 import ProviderSession
from .trace_fact_cache import TraceFactCache, cache_options
from .analysis_progress import AnalysisProgress

STATE_FIELDS = {'running_time_ms':'Running', 'runnable_time_ms':'Runnable',
                'sleep_time_ms':'Sleep', 'uninterruptible_sleep_time_ms':'Uninterruptible',
                'io_wait_time_ms':'IO'}


def identity(row):
    return row['side'], row['trace_id'], row['startup_id']


def empty_facts(row):
    return dict(start_us=row['start_us'], end_us=row.get('complete_us') or row['first_frame_us']+2000000,
                slices=[], states=[], binder_events=[], diagnostics={'source':'provider'})


def convert(payload, row):
    facts=empty_facts(row)
    if 'wakeup_trees' in payload:
        facts['wakeup_trees']=payload['wakeup_trees']
    stack=[(n,[]) for n in reversed(payload['function_trees'])]
    while stack:
        node,parents=stack.pop()
        path=parents+[node['function_name']]
        facts['slices'].append(dict(id=len(facts['slices'])+1,thread_id=row['process_id'],
            process_id=row['process_id'],thread_name=row['application_name'],thread_role='main',
            name=node['function_name'],path=path,depth=len(parents),start_us=node['start_time_us'],
            end_us=node['start_time_us']+node['duration_us'],
            aggregate_states_ms={state:node[field] for field,state in STATE_FIELDS.items() if node.get(field) is not None}))
        stack.extend((child,path) for child in reversed(node['children']))
    return facts


def fetch_startups(provider, rows, output, workers):
    groups=defaultdict(list)
    for row in rows: groups[row['side'],row['trace_id']].append(row)
    cache=TraceFactCache(**cache_options(output,uuid4().hex,{r['side'] for r in rows}))
    session=ProviderSession(provider,trace_fact_cache=cache)
    progress=AnalysisProgress('startup_trace_progress',len(groups))
    facts,errors={},[]
    def fetch(key, records):
        intervals=[dict(thread_id=r['process_id'],start_time_us=r['start_us'],
                        end_time_us=r.get('complete_us') or r['first_frame_us']+2000000) for r in records]
        return session.extract_threads(side=key[0],trace_id=key[1],intervals=intervals)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        tasks={pool.submit(fetch,key,records):records for key,records in groups.items()}
        for task in as_completed(tasks):
            records=tasks[task]
            failed=False
            try:
                results=task.result()
            except Exception as exc:
                results=[dict(error=exc,payload=None) for r in records]
            for row,result in zip(records,results):
                try:
                    if result['error'] is not None: raise result['error']
                    facts[identity(row)]=convert(result['payload'],row)
                except Exception as exc:
                    failed=True
                    facts[identity(row)]=empty_facts(row)
                    errors.append(dict(startup_id=row['startup_id'],trace_id=row['trace_id'],error=str(exc)))
            progress.advance(failed=failed)
    return facts,errors
