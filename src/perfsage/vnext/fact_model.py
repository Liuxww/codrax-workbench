"""Stable, parser-neutral Trace fact envelope used by workbench vNext.

Text ftrace, an official Streamer adapter, and a future native binary decoder
must all terminate at this boundary.  Analysis code must not depend on the
container that produced the facts.
"""
import json
from pathlib import Path


FACT_SCHEMA='perfsage-trace-facts/1'

MAP_FAMILIES=(
    'states','functions','thread_names','priorities','cpu_frequencies',
    'cpu_frequency_limits','blocked_reasons','thread_lifecycles','wakes',
)
LIST_FAMILIES=(
    'binder_events','io_intervals','filemap_events','present_signals',
    'interrupt_intervals','cpu_idle_intervals','quality',
)


def normalize_facts(value, *, source_format='normalized_facts_json'):
    """Validate the envelope and fill only representation-level defaults.

    Missing event families mean that the decoder observed no rows of that
    family.  This function deliberately does not invent events or repair time
    ranges.  Deep semantic checks remain owned by the analysis/query layer.
    """
    if not isinstance(value,dict):
        raise ValueError('normalized Trace facts must be an object')
    if value.get('schema') is not None:
        if value.get('schema')!=FACT_SCHEMA:
            raise ValueError('normalized Trace facts schema must be '+FACT_SCHEMA)
        value=value.get('facts')
        if not isinstance(value,dict):
            raise ValueError('normalized Trace facts envelope requires facts object')
    facts=dict(value)
    for name in MAP_FAMILIES:
        facts.setdefault(name,{})
        if not isinstance(facts[name],dict):
            raise ValueError('normalized Trace facts.%s must be an object' % name)
    for name in LIST_FAMILIES:
        facts.setdefault(name,[])
        if not isinstance(facts[name],list):
            raise ValueError('normalized Trace facts.%s must be an array' % name)
    for name in ('first_ns','last_ns'):
        number=facts.get(name)
        if isinstance(number,bool) or (number is not None and not isinstance(number,int)):
            raise ValueError('normalized Trace facts.%s must be an integer or null' % name)
    if facts.get('first_ns') is not None and facts.get('last_ns') is not None:
        if facts['last_ns']<facts['first_ns']:
            raise ValueError('normalized Trace facts.last_ns precedes first_ns')
    count=facts.get('event_count',0)
    if isinstance(count,bool) or not isinstance(count,int) or count<0:
        raise ValueError('normalized Trace facts.event_count must be a nonnegative integer')
    facts['event_count']=count
    facts.setdefault('quality_issue_count',len(facts['quality']))
    facts.setdefault('open_markers',0)
    facts.setdefault('binder_pairs',{'pairs':[],'ambiguous':[],'status':'unavailable'})
    facts.setdefault('present_fence_adapter',{'event_names':[],'enabled':False})
    facts.setdefault('adapter_caveats',[])
    facts.setdefault('archive_member',None)
    facts.setdefault('source_format',source_format)
    facts.setdefault('extractor_backend','external_normalized_facts')
    facts.setdefault('scheduler_backend','external_normalized_facts')
    facts.setdefault('marker_backend','external_normalized_facts')
    return facts


def load_facts(path, max_bytes):
    path=Path(path);size=path.stat().st_size
    if size<=0:raise ValueError('normalized Trace facts artifact is empty')
    if size>int(max_bytes):raise ValueError('normalized Trace facts exceed max_trace_bytes')
    try:value=json.loads(path.read_text(encoding='utf-8'))
    except (UnicodeDecodeError,json.JSONDecodeError) as exc:
        raise ValueError('normalized Trace facts are not valid UTF-8 JSON') from exc
    return normalize_facts(value)


def envelope(facts):
    return {'schema':FACT_SCHEMA,'facts':normalize_facts(facts)}
