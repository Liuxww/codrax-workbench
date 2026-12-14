"""Project one native resource grid per source into bounded operation evidence."""
from collections import defaultdict

from .operation_resources import _WINDOW_LIMIT_NS


def _ratio(n, d, scale=1):
    return round(n * scale / d, 2) if d else None


def _cpu(cells, span, cores=1):
    busy, observed, app, main, freq, freq_time, cap, cap_time = map(sum, zip(*cells))
    available=span*cores
    return dict(coverage_pct=_ratio(observed,available,100),
                busy_pct=_ratio(busy,observed,100) if observed==available else None,
                app_cpu_ms_s=_ratio(app,span,1000),main_cpu_ms_s=_ratio(main,span,1000),
                MHz=_ratio(freq,freq_time,.001),freq_pct=_ratio(freq_time,available,100),
                cap_MHz=_ratio(cap,cap_time,.001),cap_pct=_ratio(cap_time,available,100))


def _summary(source, index=None):
    grid=source['grid']
    bins=grid['bins']
    cores=grid['cores']
    a,b=source['bounds']
    if index is not None:
        a+=index*grid['step_ns']
        b=min(b,a+grid['step_ns'])
        bins=[bins[index]]
    span=b-a
    totals=[sum(col) for col in list(zip(*bins))[:-1]]
    known,main,ready,io,workers,waiting,reclaim,gc,gc_wait,count,read,write,unknown,device,temp,t_time=totals
    result=dict(source_id=source['sid'],start_ns=a,end_ns=b,duration_ms=round(span/1e6,3),
                main_coverage_pct=_ratio(known,span,100))
    if known==span:
        result['main_ms_s']=dict(cpu=_ratio(main,span,1000),ready=_ratio(ready,span,1000),
                                 io_wait=_ratio(io,span,1000))
    if workers or waiting:
        result['workers_ms_s']=dict(cpu=_ratio(workers,span,1000),ready=_ratio(waiting,span,1000))
    if gc or gc_wait or reclaim:
        result['app_recorded_spans_ms_s']={name:_ratio(ns,span,1000) for name,ns in
            (('gc',gc),('gc_wait',gc_wait),('reclaim',reclaim)) if ns}
    if device or count:
        result['system_block']=dict(completed=count,unknown=unknown,
            recorded_read_KiB_s=_ratio(read,span,1e9/1024),recorded_write_KiB_s=_ratio(write,span,1e9/1024),
            cumulative_request_ms_s=_ratio(device,span,1000))
    if t_time:
        result['shell_C']=_ratio(temp,t_time,.001)
        result['shell_coverage_pct']=_ratio(t_time,span,100)
    if cores:
        cells=[row for core in cores for row in (core['bins'] if index is None else [core['bins'][index]])]
        cpu=_cpu(cells,span,len(cores))
        result['system']=dict(cores=len(cores),coverage_pct=cpu['coverage_pct'],busy_pct=cpu['busy_pct'])
        if index is not None:
            result['cores']=[dict(cpu=c['cpu'],capacity=c['capacity'],**_cpu([c['bins'][index]],span)) for c in cores]
        else:
            clusters=defaultdict(list)
            for c in cores:
                if c['capacity']:
                    clusters[c['capacity']].append(c)
            if len(clusters)<=4 and sum(map(len,clusters.values()))==len(cores):
                result['clusters']=[dict(capacity=cap,cores=[c['cpu'] for c in group],
                    **_cpu([r for c in group for r in c['bins']],span,len(group))) for cap,group in clusters.items()]
            else:
                # Keep per-CPU cap lanes separate when cluster membership is unknown.
                clocks=[]
                for c in cores:
                    lane=_cpu(c['bins'],span)
                    if lane['cap_MHz'] is not None:
                        clocks.append(dict(cpu=c['cpu'],**{k:lane[k] for k in ('MHz','freq_pct','cap_MHz','cap_pct')}))
                if clocks:
                    result['cap_lanes']=clocks[:4]
    other=[]
    for i,p in enumerate(grid['processes']):
        amount=p['running_ns'] if index is None else bins[0][-1][i]
        if amount:
            other.append(dict(name=p['name'],pid=p['pid'],cpu_ms_s=_ratio(amount,span,1000)))
    if other:
        result['other_processes_from_top5']=sorted(other,key=lambda p:-p['cpu_ms_s'])[:2 if index is None else 5]
    if index is not None:
        result['overlapping_jank']=_jank(source,a,b)
    return result


def _jank(source,a,b):
    return sorted({f['vsync'] for f in source['jank'] if f['start_ns']<b and f['end_ns']>a})


def _series(source,metric,limit):
    grid=source['grid']
    lo,hi=source['bounds']
    step=grid['step_ns']
    values=[]
    for i,row in enumerate(grid['bins']):
        a=lo+i*step
        if a+step>hi:
            continue
        if metric=='system_busy':
            cells=[c['bins'][i] for c in grid['cores']]
            if not cells or any(c[1]!=step for c in cells):
                continue
            value=_ratio(sum(c[0] for c in cells),len(cells)*step,100)
        elif metric=='app_cpu':
            value=round((row[1]+row[4])/1e6,3)
        else:
            if metric.startswith('main_') and row[0]!=step:
                continue
            value=round(row[_METRICS[metric]]/1e6,3)
        values.append((i,value))
    points=[]
    for i,value in sorted(values,key=lambda v:-v[1])[:limit]:
        if not value:
            break
        a=lo+i*step
        points.append(dict(index=i,value=value,overlapping_jank=_jank(source,a,a+step)))
    result=dict(peaks=points)
    if limit>1:
        # Retain the temporal order and gaps. Up to eight groups, never compare
        # equal offsets as if they referred to the same input action.
        total=(hi-lo)//step
        width=max(1,(total+7)//8)
        result['bins_per_group']=width
        result['observed_mean_by_group']=[]
        result['overlapping_jank_counts']=[]
        for first in range(0,total,width):
            end=min(total,first+width)
            block=[v for i,v in values if first<=i<end]
            measured=metric in ('system_busy','main_ready','main_io') or any(block)
            result['observed_mean_by_group'].append(round(sum(block)/len(block),3)
                if len(block)==end-first and measured else None)
            result['overlapping_jank_counts'].append(len(_jank(source,lo+first*step,lo+end*step)))
    return result


_METRICS={'main_ready':2,'main_io':3,'worker_ready':5,'reclaim':6,'gc':7,'gc_wait':8,'block':13}

class ResourceTrends:
    """Lifetime is one operation investigation. Never send the local grid to the model."""

    def __init__(self,stages,publish):
        self.stages=stages
        self.publish=publish
        self.records={}

    def attach(self,execution,platform,group,windows,inputs,flow):
        record=dict(execution=execution,platform=platform)
        self.records[execution,platform]=record
        if platform=='guest':
            record['status']='host_guest_identity_unverified'
            return
        if not getattr(inputs,'shared_store',False):
            record['status']='shared_store_unavailable'
            return
        # Only an admitted common stage permits a stage comparison. Otherwise
        # retain separate observed spans and never bridge multiple trace files.
        stages=[(i,s) for (e,i),s in self.stages.items() if e==execution and
                all(sid in windows for sid,_,_ in s.values())]
        if stages:
            stage,bounds=max(stages,key=lambda pair:min(b-a for _,a,b in pair[1].values()))
            record['stage_index']=stage
        elif flow.get('stages') or flow.get('coverage_gaps') or flow.get('status') not in (None,'comparable'):
            record['status']='unverified_coverage'
            return
        else:
            bounds=None
        sources={}
        for side in ('target','baseline'):
            anchors=[f for _,f in group if f['side']==side and f['source_id'] in windows
                     and (not bounds or f['source_id']==bounds[side][0])]
            identities={(f['source_id'],f['thread_id']) for f in anchors}
            if len(identities)!=1:
                record['status']='ambiguous_source_or_thread'
                return
            (sid,tid),=identities
            if bounds:
                _,lo,hi=bounds[side]
            else:
                lo=min(min(f['start_ns'],f.get('marker_start') or f['start_ns']) for f in anchors)
                hi=max(max(f['end_ns'],f.get('marker_end') or f['end_ns']) for f in anchors)
            if not 0<hi-lo<=_WINDOW_LIMIT_NS:
                record['status']='outside_window_budget'
                return
            sources[side]=dict(sid=sid,tid=tid,bounds=(lo,hi),
                               jank=[f for f in anchors if f.get('metric_kind')=='jank'])
        record['sources']=sources
        for s in sources.values():
            a,b=s['bounds']
            windows[s['sid']].append(dict(id='resource/trend',start_ns=a,end_ns=b,
                trend_thread_id=s['tid'],frames=[],evidence_only=1))

    def collect(self,execution,platform,measured,coverage,*,detail):
        record=self.records[execution,platform]
        for side,s in record.get('sources',{}).items():
            sid=s['sid']
            grid=measured.get(sid,{}).get('resource/trend',{}).get('trend',{})
            status=grid.get('status','resource_grid_unavailable')
            if status!='observed' or coverage[sid].get('layer')=='host_or_guest_unresolved':
                record['status']=status if status!='observed' else 'unverified_layer'
                record['side']=side
                break
            s['grid']=grid
        if not detail:
            return dict(execution=execution,platform=platform,status=record.get('status','cached'))
        return self.compare_resource_series(execution,platform)

    def compare_resource_series(self,execution_id: str,platform: str,metric: str=''):
        """Read cached independent 100 ms slices after scan_operation_issues. Optional metric for top 3 full
        windows per side: system_busy (%), app_cpu, main_ready, main_io, worker_ready, reclaim, gc, gc_wait,
        block (ms). Group means follow time order. Null means no positive observation or incomplete
        coverage. Omitted lanes lack evidence. Equal indices do not identify matching behavior."""
        key=execution_id,platform
        record=self.records.get(key)
        if record is None:
            return dict(status='not_scanned')
        if 'status' in record:
            return {k:v for k,v in record.items() if k!='sources'}
        if metric and metric not in (*_METRICS,'app_cpu','system_busy'):
            return dict(status='invalid_metric')
        fact=dict(kind='measurement',scope='operation_resource_trend',comparison='independent',
                  execution=execution_id,platform=platform,step_ms=100,
                  range='common_stage' if 'stage_index' in record else 'saved_anchors_only',
                  stage_index=record.get('stage_index'))
        for side,s in record['sources'].items():
            if metric:
                fact['metric']=metric
                fact[side]=dict(source_id=s['sid'],bounds_ns=s['bounds'],**_series(s,metric,3))
            else:
                busy=_series(s,'system_busy',3)
                del busy['peaks']
                fact[side]=dict(_summary(s),bins=len(s['grid']['bins']),
                                busy_pct_series=busy,
                                peak_main_ready_ms=_series(s,'main_ready',1)['peaks'])
        return self.publish(('resources',*key,metric),fact)

    def inspect_resource_window(self,execution_id: str,platform: str,side: str,index: int):
        """Read one cached target or baseline 100 ms bin by zero-based index. Rates normalized per second.
        Frequencies are time-weighted over recorded coverage. Coincidence alone cannot establish causality."""
        record=self.records.get((execution_id,platform))
        if not record or 'status' in record:
            return dict(status=record['status'] if record else 'not_scanned')
        s=record['sources'].get(side)
        if not s or not 0<=index<len(s['grid']['bins']):
            return dict(status='invalid_window')
        fact=dict(kind='measurement',scope='resource_window',comparison='single_side',execution=execution_id,
                  platform=platform,side=side,index=index,**_summary(s,index))
        return self.publish(('resource_window',execution_id,platform,side,index),fact)
