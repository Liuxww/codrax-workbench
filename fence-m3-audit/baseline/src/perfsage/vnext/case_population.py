"""Measured population metadata, independent of optional model invocation."""
import math
from ..analysis.diagnostic_counters import reduce

SCHEMA='codrax-investigation-population/1'


def measure(facts):
    if not isinstance(facts,dict) or 'metrics' not in facts or 'sources' not in facts:return None
    targets=[source for source in facts['sources'] if source.get('side')=='target']
    unmeasured=[source['source_id'] for source in targets if source.get('status')!='observed'
        or source.get('target_detection_status')=='unconfirmed'
        or source.get('analysis_skipped') not in (None,False,'target_no_jank')]
    counts=[float(metric.get('count') or 0) for metric in facts['metrics']
        if metric.get('side')=='target' and metric.get('metric_kind')=='jank']
    value=dict(schema=SCHEMA,basis='selected_target_jank_metrics',target_jank=reduce([counts])[0],
        target_sources=[[source['source_id'],source.get('sha256') or ''] for source in targets],
        unmeasured_source_ids=unmeasured,complete=bool(targets) and not unmeasured)
    return validate(value)


def validate(value):
    if not isinstance(value,dict) or set(value)!={'schema','basis','target_jank','target_sources','unmeasured_source_ids','complete'}:
        raise ValueError('invalid investigation population')
    if value['schema']!=SCHEMA or value['basis']!='selected_target_jank_metrics':raise ValueError('unknown population basis')
    count=value['target_jank']
    try:valid_count=type(count) in (int,float) and count>=0 and math.isfinite(count)
    except OverflowError:valid_count=False
    if not valid_count:raise ValueError('invalid population count')
    sources=value['target_sources'];unknown=value['unmeasured_source_ids']
    if not isinstance(sources,list) or not isinstance(unknown,list):raise ValueError('invalid population source list')
    if any(not isinstance(item,str) for item in unknown):raise ValueError('invalid unmeasured source identity')
    identities=[]
    for row in sources:
        if (not isinstance(row,list) or len(row)!=2 or not isinstance(row[0],str) or not row[0]
                or not isinstance(row[1],str) or (not row[1] and row[0] not in unknown)
                or (row[1] and (len(row[1])!=64 or any(char not in '0123456789abcdef' for char in row[1])))):
            raise ValueError('invalid population source identity')
        identities.append(row[0])
    if (len(set(identities))!=len(identities) or any(not isinstance(item,str) for item in unknown)
            or len(set(unknown))!=len(unknown) or not set(unknown)<=set(identities)):
        raise ValueError('population source ownership differs')
    if type(value['complete']) is not bool or value['complete']!=(bool(sources) and not unknown):
        raise ValueError('population completeness differs from measurement availability')
    return dict(value,target_sources=[list(row) for row in sources],unmeasured_source_ids=list(unknown))
