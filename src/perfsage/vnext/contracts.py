"""Public vNext contracts and validation helpers."""
from dataclasses import dataclass, asdict
import hashlib
import json
import math


STATUSES = {'observed','partial','unsupported','failed','budget_exhausted'}
COMPARISON_METHODS = {'paired','stratified_normalized','raw_counts_only','not_comparable'}


def validate_constraints(value):
    if value is None:return {}
    if not isinstance(value,dict):raise ValueError('constraints: expected object')
    output=dict(value)
    if 'allowed_thread_ids' in output:
        rows=output['allowed_thread_ids']
        if not isinstance(rows,list) or any(isinstance(x,bool) or not isinstance(x,int) or x<=0 for x in rows):
            raise ValueError('constraints.allowed_thread_ids: expected positive integer array')
        output['allowed_thread_ids']=sorted(set(rows))
    if 'exclude_mechanisms' in output:
        rows=output['exclude_mechanisms']
        if not isinstance(rows,list) or any(not isinstance(x,str) or not x.strip() for x in rows):
            raise ValueError('constraints.exclude_mechanisms: expected non-empty string array')
        output['exclude_mechanisms']=sorted(set(x.strip() for x in rows))
    return output


def stable_id(prefix, value):
    encoded=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')
    return prefix+'-'+hashlib.sha256(encoded).hexdigest()[:16]


def finite(value, path):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
        raise ValueError(path+': expected finite number')
    return value


def validate_comparison_context(value):
    """Validate optional caller-supplied comparison eligibility metadata.

    Metric records remain useful without this object.  In that case workbench
    may compare raw counts or infer exact same-sample pairs, but it must not
    invent exposure denominators or a requested execution universe.
    """
    if value is None:
        return {}
    if not isinstance(value,dict):
        raise ValueError('comparison_context: expected object')
    output=dict(value)
    schema=output.get('schema','perfsage-comparison-context/1')
    if schema!='perfsage-comparison-context/1':
        raise ValueError('comparison_context.schema: expected perfsage-comparison-context/1')
    output['schema']=schema
    method=output.get('method')
    if method is not None and method not in COMPARISON_METHODS:
        raise ValueError('comparison_context.method: unsupported method')
    rule=output.get('matching_rule_version')
    if rule is not None and (not isinstance(rule,str) or not rule.strip()):
        raise ValueError('comparison_context.matching_rule_version: expected non-empty string')

    universe=output.get('requested_universe',{})
    if not isinstance(universe,dict):
        raise ValueError('comparison_context.requested_universe: expected object')
    normalized_universe={}
    for side in ('target','baseline'):
        rows=universe.get(side,[])
        if not isinstance(rows,list) or any(not isinstance(x,str) or not x.strip() for x in rows):
            raise ValueError('comparison_context.requested_universe.%s: expected non-empty string array' % side)
        normalized_universe[side]=list(dict.fromkeys(x.strip() for x in rows))
    output['requested_universe']=normalized_universe

    pairs=output.get('matched_pairs',[])
    if not isinstance(pairs,list):
        raise ValueError('comparison_context.matched_pairs: expected array')
    normalized_pairs=[];seen_target=set();seen_baseline=set()
    for index,pair in enumerate(pairs):
        path='comparison_context.matched_pairs[%d]' % index
        if not isinstance(pair,dict):
            raise ValueError(path+': expected object')
        target=pair.get('target_sample_id');baseline=pair.get('baseline_sample_id')
        if not isinstance(target,str) or not target.strip() or not isinstance(baseline,str) or not baseline.strip():
            raise ValueError(path+': target_sample_id and baseline_sample_id are required strings')
        target=target.strip();baseline=baseline.strip()
        if target in seen_target or baseline in seen_baseline:
            raise ValueError(path+': pairing must be one-to-one')
        seen_target.add(target);seen_baseline.add(baseline)
        normalized_pairs.append(dict(pair,target_sample_id=target,baseline_sample_id=baseline))
    output['matched_pairs']=normalized_pairs

    exposure=output.get('exposure',{})
    if not isinstance(exposure,dict):
        raise ValueError('comparison_context.exposure: expected object')
    normalized_exposure={}
    fields=('execution_count','observation_duration_ns','opportunity_count')
    for side in ('target','baseline'):
        row=exposure.get(side,{})
        if not isinstance(row,dict):
            raise ValueError('comparison_context.exposure.%s: expected object' % side)
        item=dict(row)
        for field in fields:
            if item.get(field) is None:
                continue
            finite(item[field],'comparison_context.exposure.%s.%s' % (side,field))
            if item[field]<0:
                raise ValueError('comparison_context.exposure.%s.%s: must be nonnegative' % (side,field))
        coverage=item.get('coverage_status','unknown')
        if coverage not in ('complete','partial','unknown'):
            raise ValueError('comparison_context.exposure.%s.coverage_status: expected complete, partial or unknown' % side)
        item['coverage_status']=coverage
        normalized_exposure[side]=item
    output['exposure']=normalized_exposure

    excluded=output.get('excluded',{})
    if not isinstance(excluded,dict):
        raise ValueError('comparison_context.excluded: expected object')
    normalized_excluded={}
    for side in ('target','baseline'):
        rows=excluded.get(side,[])
        if not isinstance(rows,list):
            raise ValueError('comparison_context.excluded.%s: expected array' % side)
        normalized=[]
        for index,row in enumerate(rows):
            if isinstance(row,str):
                row={'sample_id':row,'reason':'unspecified'}
            if (not isinstance(row,dict) or not isinstance(row.get('sample_id'),str) or
                    not row['sample_id'].strip() or not isinstance(row.get('reason'),str) or
                    not row['reason'].strip()):
                raise ValueError('comparison_context.excluded.%s[%d]: sample_id and reason are required strings' % (side,index))
            normalized.append(dict(row,sample_id=row['sample_id'].strip(),reason=row['reason'].strip()))
        normalized_excluded[side]=normalized
    output['excluded']=normalized_excluded

    conditions=output.get('conditions',{})
    if not isinstance(conditions,dict):
        raise ValueError('comparison_context.conditions: expected object')
    comparable=conditions.get('comparable')
    if comparable is not None and not isinstance(comparable,bool):
        raise ValueError('comparison_context.conditions.comparable: expected boolean or null')
    output['conditions']=conditions
    children=output.get('by_metric_kind',{})
    if not isinstance(children,dict):
        raise ValueError('comparison_context.by_metric_kind: expected object')
    normalized_children={}
    for kind,child in children.items():
        if not isinstance(kind,str) or not kind.strip() or not isinstance(child,dict):
            raise ValueError('comparison_context.by_metric_kind: expected non-empty metric names mapped to objects')
        child=dict(child);child.setdefault('schema',schema)
        normalized_children[kind.strip()]=validate_comparison_context(child)
    output['by_metric_kind']=normalized_children
    return output


@dataclass
class TraceSource:
    source_id: str
    path: str
    sha256: str
    size_bytes: int
    format: str
    side: str = 'target'
    status: str = 'observed'
    error: str = None
    file_identity: dict = None

    def to_dict(self):
        result=asdict(self)
        if self.file_identity is None:result.pop('file_identity')
        return result


def validate_metric(record, index=0):
    path='metrics[%d]' % index
    row=dict(record)
    required=('record_id','metric_kind','metric_definition_id','definition_revision','side')
    for field in required:
        if not isinstance(row.get(field),str) or not row[field].strip():
            raise ValueError(path+'.'+field+': required string')
    if row['metric_kind'] not in ('jank','startup'):
        raise ValueError(path+'.metric_kind: expected jank or startup')
    if row['side'] not in ('target','baseline'):
        raise ValueError(path+'.side: expected target or baseline')
    row.setdefault('source_id','external')
    row.setdefault('snapshot_id','local-import')
    row.setdefault('scope',{})
    row.setdefault('locations',[])
    if row['metric_kind']=='startup':
        measurement=row.get('measurement')
        if not isinstance(measurement,dict) or not isinstance(measurement.get('unit'),str):
            raise ValueError(path+'.measurement: startup requires value and unit')
        finite(measurement.get('value'),path+'.measurement.value')
        if measurement['value']<0:raise ValueError(path+'.measurement.value: must be nonnegative')
        row.setdefault('count',1)
    else:
        row.setdefault('count',1)
        finite(row['count'],path+'.count')
        if row['count']<0: raise ValueError(path+'.count: must be nonnegative')
    for j,location in enumerate(row['locations']):
        if not isinstance(location,dict) or not location.get('trace_id'):
            raise ValueError('%s.locations[%d]: trace_id required' % (path,j))
        if location.get('start') is not None:
            finite(location['start'],path+'.locations.start')
        if location.get('end') is not None:
            finite(location['end'],path+'.locations.end')
            if location.get('start') is None or location['end']<=location['start']:
                raise ValueError(path+'.locations: end must exceed start')
        location.setdefault('unit','us')
        location.setdefault('clock_domain','trace-local')
        if location.get('phase') is not None:
            if not isinstance(location['phase'],str) or not location['phase'].strip():
                raise ValueError('%s.locations[%d].phase: expected non-empty string' % (path,j))
            location['phase']=location['phase'].strip()
        if location.get('thread_id') is not None:
            value=location['thread_id']
            if isinstance(value,bool) or not isinstance(value,(int,str)) or not str(value).isdigit() or int(value)<=0:
                raise ValueError('%s.locations[%d].thread_id: expected positive integer' % (path,j))
            location['thread_id']=int(value)
    if row.get('startup_type') is not None:
        if row['metric_kind']!='startup' or not isinstance(row['startup_type'],str) or not row['startup_type'].strip():
            raise ValueError(path+'.startup_type: expected non-empty string for startup metric')
        row['startup_type']=row['startup_type'].strip()
    row['metric_id']=stable_id('metric',[row['source_id'],row['snapshot_id'],row['record_id'],row.get('revision')])
    return row


def validate_present_signal(record, index=0):
    """Validate an adapter-provided actual display-present fence signal."""
    path='present_fences[%d]' % index
    row=dict(record)
    for field in ('trace_id','side'):
        if not isinstance(row.get(field),str) or not row[field].strip():
            raise ValueError(path+'.'+field+': required string')
    if row['side'] not in ('target','baseline'):
        raise ValueError(path+'.side: expected target or baseline')
    if row.get('fence_kind')!='present':
        raise ValueError(path+'.fence_kind: expected explicit present')
    finite(row.get('signal_ns'),path+'.signal_ns')
    if row['signal_ns']<0:
        raise ValueError(path+'.signal_ns: must be nonnegative')
    row['signal_ns']=int(row['signal_ns'])
    row.setdefault('display_id','default')
    row.setdefault('layer_id',None)
    # An explicitly supplied bundle is itself an asserted valid observation
    # sequence. Trace-extracted signals use ``None`` when the adapter cannot
    # prove an active range, and are therefore not paired across that gap.
    row.setdefault('sequence_id','provided-sequence')
    row.setdefault('active_range_known',row.get('sequence_id') is not None)
    row.setdefault('event_id',stable_id('present',[row['trace_id'],row['side'],row['signal_ns'],row['display_id'],row['layer_id']]))
    row.setdefault('evidence_ref',dict(trace_id=row['trace_id'],signal_ns=row['signal_ns']))
    return row
