"""Independent measured system perspectives; differences are not causal claims."""
from collections import Counter, defaultdict
import logging
import math
from .frame_identity import frame_key
from .operation_normalization import operation_key

LOG=logging.getLogger('perfsage.pipeline')
KINDS={'io_file_data':'io_file','caller_data':'caller','high_load_thread_data':'high_load_threads'}


def numeric(value):
    return isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)


def collect_system_observations(case, session):
    output=[]
    for side,tables in case.items():
        operations={operation_key(r):r for r in tables['operations']}
        details={frame_key(r):r for r in tables['jank_frames']}
        seen=set(); conversion_counts=Counter()
        for frame in list(tables['frames']) + [r for r in tables['jank_frames'] if r.get('full_frame_association')=='unconfirmed']:
            key=frame_key(frame)
            if key in seen: continue
            seen.add(key)
            row=dict(frame); row.update(details.get(key,{}))
            op=operations[operation_key(row)]
            item=dict(side=side,frame_key='::'.join(key),app=row['application_name'],
                is_jank=key in details,
                case=row['test_case_name'],execution=str(row['test_case_execution_id']),
                operation=str(op['operation_index']),values=[],available=[])
            def add(kind,name,value,weight=1):
                if numeric(value) and numeric(weight) and weight>0:
                    item['values'].append(dict(kind=kind,name=name,value=value,weight=weight))
                    if kind not in item['available']: item['available'].append(kind)
            add('supply',row['process_name'],row.get('mean_cpu_supply'),row.get('running_time_ms'))
            add('running',row['process_name'],row.get('running_time_ms'))
            priority=row.get('priority')
            if numeric(priority) and priority<=100: add('priority',row['process_name'],priority)
            for field,kind in KINDS.items():
                if row.get(field) is None: continue
                try:
                    converted=session.convert(kind,row[field])
                    conversion_counts[kind]+=1
                except Exception as exc:
                    LOG.warning('stage=system_perspectives status=unavailable side=%s frame=%s field=%s error_type=%s',side,item['frame_key'],field,type(exc).__name__)
                    continue
                metric={'io_file':'io','caller':'caller','high_load_threads':'load'}[kind]
                item['available'].append(metric)
                for value in converted:
                    if kind=='io_file': add('io',value['file_name'],value['access_count'])
                    elif kind=='caller': add('caller',value['caller_name'],value['duration_us']/1000)
                    else:
                        name=value['process_name']+' / '+value['thread_name']
                        add('load',name,value['cpu_load'])
                        if numeric(value.get('priority')) and value['priority']<=100:
                            add('priority',name,value['priority'])
            output.append(item)
        LOG.info('stage=system_perspectives side=%s status=collected frames=%s conversions=%s',
                 side,len(seen),dict(conversion_counts))
    return output


def compare_jank_thread_loads(observations):
    """Compare recorded high-load threads in jank windows, not all-frame averages.

    Absence from a TOP list is not a zero-load measurement. Each frame contributes
    at most one sample per named thread; counts describe co-occurrence, not cause.
    """
    unique={(o['side'],o['frame_key']):o for o in observations if o.get('is_jank') is True}
    samples=defaultdict(dict)
    names=set()
    for (side,key),obs in unique.items():
        if side not in ('target','baseline'): continue
        per_frame={}
        for value in obs.get('values',[]):
            if value.get('kind')=='load' and numeric(value.get('value')):
                name=value['name']; names.add(name)
                per_frame[name]=max(per_frame.get(name,0),value['value'])
        for name,value in per_frame.items(): samples[(name,side)][key]=value
    output=[]
    for name in names:
        row={'name':name}
        for side in ('target','baseline'):
            values=list(samples[(name,side)].values())
            row[side]=sum(values)/len(values) if values else None
            row[side+'_frames']=len(values)
        row['delta']=row['target']-row['baseline'] if row['target'] is not None and row['baseline'] is not None else None
        row['frame_delta']=row['target_frames']-row['baseline_frames']
        row['status']='两侧均出现' if row['target_frames'] and row['baseline_frames'] else '仅目标有记录' if row['target_frames'] else '仅基线有记录'
        output.append(row)
    return sorted(output,key=lambda r:(-r['target_frames'],-(r['delta'] if r['delta'] is not None else float('-inf')),r['name']))


def compare_system_observations(observations):
    """Measured population summaries; IO accesses retain discrete observed counts.

    Supply is running-weighted. Priorities retain their range. Additive values
    describe sampled windows only, not a deduplicated continuous system timeline.
    """
    unique={(o['side'],o['frame_key']):o for o in observations}
    rows=list(unique.values()); result=[]
    sides=('target','baseline')
    kinds=('supply','running','load','priority','io','caller')
    totals={side:0 for side in sides}
    coverage={kind:{side:0 for side in sides} for kind in kinds}
    names={kind:set() for kind in kinds}
    # One pass replaces the former kind x name x side rescans of every value.
    aggregates=defaultdict(lambda:dict(total=0.0,weighted=0.0,weight=0.0,
                                       minimum=None,maximum=None,distribution=Counter()))
    for observation in rows:
        side=observation['side']
        if side not in totals: continue
        totals[side]+=1
        for kind in set(observation['available']):
            if kind in coverage: coverage[kind][side]+=1
        for value in observation['values']:
            kind=value['kind']
            if kind not in names: continue
            name=value['name']; number=value['value']
            names[kind].add(name)
            bucket=aggregates[(kind,name,side)]
            bucket['total']+=number
            bucket['weighted']+=number*value.get('weight',1)
            bucket['weight']+=value.get('weight',1)
            bucket['minimum']=number if bucket['minimum'] is None else min(bucket['minimum'],number)
            bucket['maximum']=number if bucket['maximum'] is None else max(bucket['maximum'],number)
            if kind=='priority': bucket['distribution'][number]+=1
    for kind in kinds:
        entries=[]
        for name in sorted(names[kind]):
            values={}; counts={}; ranges={}; distributions={}
            for side in sides:
                bucket=aggregates.get((kind,name,side))
                if kind=='priority':
                    values[side]=None
                    ranges[side]=[bucket['minimum'],bucket['maximum']] if bucket else None
                    distributions[side]=dict(sorted(bucket['distribution'].items())) if bucket else {}
                elif kind=='io':
                    # Accesses are discrete observed counts, not fractional rates.
                    values[side]=int(bucket['total']) if bucket and coverage[kind][side] else (0 if coverage[kind][side] else None)
                elif kind=='supply':
                    values[side]=bucket['weighted']/bucket['weight'] if bucket and bucket['weight'] else None
                else:
                    values[side]=bucket['total']/coverage[kind][side] if bucket and coverage[kind][side] else (0 if coverage[kind][side] else None)
                counts[side]=bucket['total'] if bucket and coverage[kind][side] and kind in ('load','io','caller','running') else (0 if coverage[kind][side] and kind in ('load','io','caller','running') else None)
            delta=values['target']-values['baseline'] if all(v is not None for v in values.values()) else None
            entries.append(dict(name=name,target=values['target'],baseline=values['baseline'],delta=delta,ranges=ranges,sample_totals=counts,priority_distributions=distributions))
        entries.sort(key=lambda e:abs(e['delta']) if e['delta'] is not None else -1,reverse=True)
        result.append(dict(kind=kind,coverage=coverage[kind],total_frames=dict(totals),entries=entries))
    return result
