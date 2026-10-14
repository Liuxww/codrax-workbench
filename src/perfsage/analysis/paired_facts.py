"""Shared raw paired measurements; no matching or root-cause decisions."""
from statistics import median
from .rules import exclusive_function_load


def _reference_function_summary(result):
    from .statistical_projection import project_integer_groups
    summary = {name:dict(calls=values[0],wall_ns=values[1],running_ns=values[2])
        for name,values in project_integer_groups(
            ((row['name'],None,(1,max(0,row['end_ns']-row['start_ns']),row.get('states_ns',{}).get('running',0)))
             for row in result.get('functions',[])),dedup_scope=0)}
    exclusive=exclusive_function_load(
        result.get('functions',[]),(result.get('resource_context') or {}).get('target_running_intervals'))
    for row in exclusive:
        item=summary.setdefault(row['name'],dict(calls=0,wall_ns=0,running_ns=0))
        item['exclusive_running_ns']=row['running_ns'];item['exclusive_wall_ns']=row['wall_ns']
    return summary


def function_summaries(results):
    from itertools import islice
    from .core import measure_function_scopes
    iterator=iter(results);summaries=[]
    while True:
        # Same bounded preparation size as independent root batches; this is
        # not a sample, investigation budget or Worker limit.
        batch=list(islice(iterator,8))
        if not batch:return summaries
        native=measure_function_scopes(batch)
        summaries.extend(value if value is not None else _reference_function_summary(result)
                         for value,result in zip(native,batch))


def fact_summaries(results):
    """Measure functions and resources together in the existing bounded ABI."""
    from itertools import islice
    from .core import measure_analysis_scopes
    iterator=iter(results);functions=[];resources=[]
    while True:
        batch=list(islice(iterator,8))
        if not batch:return functions,resources
        fn_values,res_values=measure_analysis_scopes(batch)
        for result,fn_value,res_value in zip(batch,fn_values,res_values):
            functions.append(fn_value if fn_value is not None else _reference_function_summary(result))
            resources.append(_resource_summary(result,res_value if res_value is not None else
                _reference_frequency_medians(result)))


def _reference_frequency_medians(result):
    context=result.get('resource_context',{})
    weighted=[]
    for row in context.get('cpu_frequency_intervals',[]):
        frequency=row.get('frequency');duration=max(0,int(row.get('end_ns',0))-int(row.get('start_ns',0)))
        if isinstance(frequency,(int,float)) and duration:weighted.append((frequency,duration))
    if weighted:
        weighted.sort();half=sum(duration for _,duration in weighted)/2;acc=0;frequency_median=None
        for frequency,duration in weighted:
            acc+=duration
            if acc>=half:frequency_median=frequency;break
    else:
        frequencies=[row.get('frequency') for row in context.get('cpu_frequency_points',[])
                     if isinstance(row.get('frequency'),(int,float))]
        frequency_median=median(frequencies) if frequencies else None
    limit_weighted=[]
    for row in context.get('cpu_frequency_limit_intervals',[]):
        maximum=row.get('max_frequency');duration=max(0,int(row.get('end_ns',0))-int(row.get('start_ns',0)))
        if isinstance(maximum,(int,float)) and maximum>0 and duration:limit_weighted.append((maximum,duration))
    if limit_weighted:
        limit_weighted.sort();half=sum(duration for _,duration in limit_weighted)/2;acc=0;max_limit_median=None
        for maximum,duration in limit_weighted:
            acc+=duration
            if acc>=half:max_limit_median=maximum;break
    else:max_limit_median=None
    return frequency_median,max_limit_median


def _resource_summary(result,medians=None):
    if medians is None:
        from .resource_statistics import frequency_medians
        medians=frequency_medians([result])[0]
        if medians is None:medians=_reference_frequency_medians(result)
    frequency_median,max_limit_median=medians
    projected=getattr(medians,'summary',None)
    if projected is not None:
        return dict({name:dict(value) if isinstance(value,dict) else value for name,value in projected.items()},
                    median_cpu_frequency=frequency_median,median_cpu_max_limit=max_limit_median)
    context=result.get('resource_context',{})
    competitors={}
    for row in context.get('top_running_threads',[]):
        key=(row.get('thread_name') or ('tid:'+str(row.get('thread_id')))).strip()
        competitors[key]=competitors.get(key,0)+int(row.get('running_ns') or 0)
    interrupt={str(name):int(value) for name,value in context.get('interrupt_totals_ns',{}).items()}
    cpu_idle={str(name):int(value) for name,value in context.get('cpu_idle_totals_ns',{}).items()}
    waits=result.get('kernel_wait_context',{})
    io_duration=sum(max(0,int(row.get('end_ns',0))-int(row.get('start_ns',0)))
                    for row in waits.get('io_requests',[]))
    callers={}
    for row in waits.get('blocked_reasons',[]):
        caller=str(row.get('caller') or '').strip()
        if caller:callers[caller]=callers.get(caller,0)+1
    return dict(median_cpu_frequency=frequency_median,median_cpu_max_limit=max_limit_median,
                competing_running_ns=competitors,interrupt_ns=interrupt,cpu_idle_ns=cpu_idle,
                io_duration_ns=io_duration,blocked_callers=callers,
                binder_pair_count=len(result.get('binder_context',{}).get('pairs',[])))


def _resource_summary_delta(target,baseline):
    from .paired_kernel import measurement_deltas
    rows,layout=_resource_delta_rows(target,baseline)
    values=measurement_deltas(rows,[])
    if values is None:return _reference_resource_summary_delta(target,baseline)
    return _project_resource_delta(target,baseline,layout,values[0])


def _resource_delta_rows(target,baseline):
    rows=[];layout=[]
    for name,field in (('competing_running_ns','competing_running_delta_ns'),
                       ('interrupt_ns','interrupt_delta_ns'),('cpu_idle_ns','cpu_idle_delta_ns'),
                       ('blocked_callers','blocked_caller_delta')):
        left=target.get(name,{}) or {};right=baseline.get(name,{}) or {}
        for key in sorted(set(left)|set(right)):
            rows.append((left.get(key,0),0,0,0,right.get(key,0),0,0,0));layout.append((field,key))
    for name,field in (('io_duration_ns','io_duration_delta_ns'),('binder_pair_count','binder_pair_count_delta')):
        rows.append((target[name],0,0,0,baseline[name],0,0,0));layout.append((field,None))
    return rows,layout


def _project_resource_delta(target,baseline,layout,deltas):
    tf,bf=target['median_cpu_frequency'],baseline['median_cpu_frequency']
    tl,bl=target.get('median_cpu_max_limit'),baseline.get('median_cpu_max_limit')
    output=dict(target_median_cpu_frequency=tf,baseline_median_cpu_frequency=bf,
        median_cpu_frequency_delta=(tf-bf if tf is not None and bf is not None else None),
        target_median_cpu_max_limit=tl,baseline_median_cpu_max_limit=bl,
        median_cpu_max_limit_delta=(tl-bl if tl is not None and bl is not None else None),
        competing_running_delta_ns={},interrupt_delta_ns={},cpu_idle_delta_ns={},blocked_caller_delta={})
    for (field,key),row in zip(layout,deltas):
        if key is None:output[field]=int(row[0])
        else:output[field][key]=int(row[0])
    return output


def _reference_resource_summary_delta(target,baseline):
    def mapping_delta(name):
        left=target.get(name,{}) or {};right=baseline.get(name,{}) or {}
        return {key:left.get(key,0)-right.get(key,0) for key in sorted(set(left)|set(right))}
    tf,bf=target['median_cpu_frequency'],baseline['median_cpu_frequency']
    tl,bl=target.get('median_cpu_max_limit'),baseline.get('median_cpu_max_limit')
    return dict(target_median_cpu_frequency=tf,baseline_median_cpu_frequency=bf,
                median_cpu_frequency_delta=(tf-bf if tf is not None and bf is not None else None),
                target_median_cpu_max_limit=tl,baseline_median_cpu_max_limit=bl,
                median_cpu_max_limit_delta=(tl-bl if tl is not None and bl is not None else None),
                competing_running_delta_ns=mapping_delta('competing_running_ns'),
                interrupt_delta_ns=mapping_delta('interrupt_ns'),
                cpu_idle_delta_ns=mapping_delta('cpu_idle_ns'),
                io_duration_delta_ns=target['io_duration_ns']-baseline['io_duration_ns'],
                blocked_caller_delta=mapping_delta('blocked_callers'),
                binder_pair_count_delta=target['binder_pair_count']-baseline['binder_pair_count'])


def measure_pair(target,baseline):
    """Measure both raw fact records without reading or mutating conclusions."""
    return measure_pairs([(target,baseline)])[0]


def measure_pairs(pairs,*,metadata=None):
    """Bounded dual-side raw measurements; restore pair and side positions."""
    from itertools import islice
    iterator=iter(pairs);output=[];headers=None if metadata is None else iter(metadata)
    while True:
        batch=list(islice(iterator,8))
        if not batch:
            missing=object()
            if headers is not None and next(headers,missing) is not missing:raise ValueError('pair metadata count mismatch')
            return output
        selected=None if headers is None else list(islice(headers,len(batch)))
        if selected is not None and len(selected)!=len(batch):raise ValueError('pair metadata count mismatch')
        output.extend(_measure_pair_batch(batch,metadata=selected))


def _measure_pair_batch(pairs,*,metadata=None):
    from .core import measure_analysis_scopes
    raw_results=[finding['result'] for pair in pairs for finding in pair]
    function_values,resource_values,columns=measure_analysis_scopes(raw_results,with_columns=True)
    return _project_pair_measurements(pairs,function_values,resource_values,measured_columns=columns,metadata=metadata)


def pair_metadata(target,baseline,*,admission=None):
    """Identity/state projection for admission, without traversing work facts."""
    target_states=target['result'].get('states_ns',{});base_states=baseline['result'].get('states_ns',{})
    return dict(status='paired',baseline_observation_id=baseline['observation_id'],
        duration_delta_ns=(int(admission[13]) if admission is not None else
            (target['end_ns']-target['start_ns'])-(baseline['end_ns']-baseline['start_ns'])),
        metric_delta=((target.get('measurement') or {}).get('value')-(baseline.get('measurement') or {}).get('value')
            if isinstance((target.get('measurement') or {}).get('value'),(int,float)) and
               isinstance((baseline.get('measurement') or {}).get('value'),(int,float))
            else target.get('count',0)-baseline.get('count',0)),
        state_delta_ns={name:(int(admission[14+('running','runnable','sleep','d','io').index(name)])
            if admission is not None and name in ('running','runnable','sleep','d','io') else
            target_states.get(name,0)-base_states.get(name,0))
            for name in sorted(set(target_states)|set(base_states))})


def _project_pair_measurements(pairs,function_values,resource_values,*,measured_columns=None,metadata=None):
    """One bounded projection call for functions and integer resources of all pairs."""
    from .paired_kernel import measurement_deltas
    import numpy as np
    rows=[];ranges=[];packets=[];parts=[];total=0
    for i,(target,baseline) in enumerate(pairs):
        facts=[target['result'],baseline['result']]
        if measured_columns is None:
            tf,bf=[value if value is not None else _reference_function_summary(result)
                   for value,result in zip(function_values[i*2:i*2+2],facts)]
            names=sorted(set(tf)|set(bf))
        else:
            tf=bf=None
            names=sorted(set(measured_columns[i*2][0])|set(measured_columns[i*2+1][0]))
        resources=[_resource_summary(result,value if value is not None else _reference_frequency_medians(result))
                   for value,result in zip(resource_values[i*2:i*2+2],facts)]
        start=total
        if measured_columns is not None:
            fn_rows=np.zeros((len(names),8),dtype=np.int64)
            for side,(labels,groups,_) in enumerate(measured_columns[i*2:i*2+2]):
                codes={name:position for position,name in enumerate(labels)}
                positions=[position for position,name in enumerate(names) if name in codes]
                indices=[codes[names[position]] for position in positions]
                fn_rows[np.asarray(positions,dtype=np.intp),side*4:side*4+4]=groups[indices][:,(0,2,1,3)]
            parts.append(fn_rows)
        else:
            for name in names:
                t=tf.get(name,{});b=bf.get(name,{})
                rows.append((t.get('calls',0),t.get('running_ns',0),t.get('wall_ns',0),t.get('exclusive_running_ns',0),
                    b.get('calls',0),b.get('running_ns',0),b.get('wall_ns',0),b.get('exclusive_running_ns',0)))
        ranges.append((start,len(names)));total+=len(names);resource_start=total
        resource_rows,layout=_resource_delta_rows(*resources)
        if measured_columns is not None:
            raw=np.asarray(resource_rows)
            if raw.dtype.kind not in ('i','u') or (raw.dtype.kind=='u' and int(raw.max())>2**63-1):
                measured_columns=None;break
            parts.append(raw.astype(np.int64,copy=False).reshape(-1,8))
        else:rows.extend(resource_rows)
        total+=len(resource_rows)
        packets.append((target,baseline,tf,bf,resources,names,start,resource_start,layout))
    if parts and measured_columns is None:
        return [_reference_project_pair_measurement(target,baseline,function_values[i*2:i*2+2],resource_values[i*2:i*2+2])
                for i,(target,baseline) in enumerate(pairs)]
    if measured_columns is not None:rows=np.concatenate(parts) if parts else np.empty((0,8),dtype=np.int64)
    numeric=measurement_deltas(rows,ranges)
    if numeric is None:
        return [_reference_project_pair_measurement(target,baseline,function_values[i*2:i*2+2],resource_values[i*2:i*2+2])
                for i,(target,baseline) in enumerate(pairs)]
    deltas,order=numeric;deltas=deltas.tolist();order=order.tolist();output=[]
    raw=rows.tolist() if measured_columns is not None else rows
    for target,baseline,tf,bf,resources,names,start,resource_start,layout in packets:
        functions=_project_function_deltas(names,raw,deltas,order[start:start+len(names)],start)
        output.append(dict(metadata[len(output)] if metadata is not None else pair_metadata(target,baseline),function_deltas=functions,
            resource_delta=_project_resource_delta(*resources,layout,deltas[resource_start:resource_start+len(layout)])))
    return output


def _project_function_deltas(names,rows,deltas,order,offset=0):
    functions=[]
    for position in order:
        name=names[position-offset];d=deltas[position];r=rows[position]
        functions.append(dict(function=name,target_calls=r[0],baseline_calls=r[4],
            call_delta=d[0],target_running_ns=r[1],baseline_running_ns=r[5],
            running_delta_ns=d[1],target_wall_ns=r[2],baseline_wall_ns=r[6],
            wall_delta_ns=d[2],target_exclusive_running_ns=r[3],
            baseline_exclusive_running_ns=r[7],exclusive_running_delta_ns=d[3]))
    return functions


def _project_precomputed_pair_measurements(pairs,columns,resource_values,*,resource_columns,metadata=None):
    """Restore the comparisons already calculated by the combined frame kernel."""
    output=[]
    for i,((target,baseline),(names,raw,deltas,order),(layout,differences)) in enumerate(zip(pairs,columns,resource_columns)):
        resources=[]
        for finding,value in zip((target,baseline),resource_values[i*2:i*2+2]):
            frequency,limit=(value if value is not None else _reference_frequency_medians(finding['result']))
            resources.append(dict(median_cpu_frequency=frequency,median_cpu_max_limit=limit))
        resource_delta=_project_resource_delta(*resources,layout,differences)
        output.append(dict(metadata[i] if metadata is not None else pair_metadata(target,baseline),
            function_deltas=_project_function_deltas(names,raw.tolist(),deltas.tolist(),order.tolist()),
            resource_delta=resource_delta))
    return output


def _reference_project_pair_measurement(target,baseline,function_values,resource_values):
    raw_results=[target['result'],baseline['result']]
    tf,bf=[value if value is not None else _reference_function_summary(result)
           for value,result in zip(function_values,raw_results)]
    resources=[_resource_summary(result,value if value is not None else _reference_frequency_medians(result))
               for value,result in zip(resource_values,raw_results)]
    names=sorted(set(tf)|set(bf));functions=[]
    for name in names:
        t=tf.get(name,{});b=bf.get(name,{})
        functions.append(dict(function=name,target_calls=t.get('calls',0),baseline_calls=b.get('calls',0),
            call_delta=t.get('calls',0)-b.get('calls',0),target_running_ns=t.get('running_ns',0),
            baseline_running_ns=b.get('running_ns',0),running_delta_ns=t.get('running_ns',0)-b.get('running_ns',0),
            target_wall_ns=t.get('wall_ns',0),baseline_wall_ns=b.get('wall_ns',0),
            wall_delta_ns=t.get('wall_ns',0)-b.get('wall_ns',0),
            target_exclusive_running_ns=t.get('exclusive_running_ns',0),
            baseline_exclusive_running_ns=b.get('exclusive_running_ns',0),
            exclusive_running_delta_ns=t.get('exclusive_running_ns',0)-b.get('exclusive_running_ns',0)))
    comparison=dict(pair_metadata(target,baseline),
        function_deltas=sorted(functions,key=lambda x:(-max(x['running_delta_ns'],x['wall_delta_ns']),x['function'])),
        resource_delta=_reference_resource_summary_delta(*resources))
    return comparison


def _attach_pair_comparison(target,baseline):
    comparison=measure_pair(target,baseline)
    target['comparison']=comparison
    baseline['comparison']=dict(status='paired_reference',target_observation_id=target['observation_id'])

