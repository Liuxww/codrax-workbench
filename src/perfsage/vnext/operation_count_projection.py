"""Operation count presentation from saved observations and native integers."""
from ..analysis.decision_kernel import project_counts
from .operation_coverage import unbound_operation


def business_step_key(row):
    scope = row.get('scope') or {}
    return (row.get('source_id'), scope.get('test_case_name'), str(scope.get('test_case_execution_id')),
            scope.get('application'), str(scope.get('operation_index')), (scope.get('operation_name') or '').rstrip())


def business_step_keys(steps):
    """Index the original occurrences of the two paired steps."""
    bound = set()
    for step in steps:
        scene, execution, app = step['test_scene_name'], str(step['execution_id']), step['app_name']
        name, index = step['atom_scene_operation'].rstrip(), str(step['operation_index'])
        peer_name = step.get('peer_atom_scene_operation', name).rstrip()
        peer_index = str(step.get('peer_operation_index', index))
        bound.add((step['source_id'], scene, execution, app, index, name))
        bound.add((step['peer_source_id'], scene, execution, app, peer_index, peer_name))
    return bound


def application_aliases(comparison):
    """Reuse the native decision for this partition, case and operation only."""
    return {(alias,row['test_scene_name'],row['atom_scene_operation']):
            (row['app_name'],row['test_scene_name'],row['atom_scene_operation'])
            for row in (comparison or {}).get('rows',()) for alias in row.get('app_aliases',())}


def numbered_step_aliases(steps):
    """Only remap the exact baseline occurrence paired by the native catalogue."""
    return {(p['peer_source_id'], str(p['execution_id']), str(p['peer_operation_index']),
             p['app_name'], p['test_scene_name'], p['peer_atom_scene_operation'].rstrip()):
            p['atom_scene_operation'].rstrip() for p in steps if 'peer_operation_index' in p}


def operation_key(row,aliases=None,numbered_steps=None):
    from .legacy_report_adapter import _scope
    scope=_scope(row);card=row.get('frame_card') or {}
    key=(scope['app_name'] or card.get('app_name') or '未提供应用',
         scope['test_scene_name'] or card.get('test_scene_name') or '未提供用例',
         scope['atom_scene_operation'] or (card.get('atom_scene_operation') or '').rstrip() or '未提供操作')
    if numbered_steps and row.get('side')=='baseline':
        source=row.get('scope') or {}
        recorded=(row.get('source_id'),str(source.get('test_case_execution_id')),str(source.get('operation_index')),*key)
        if recorded in numbered_steps:key=(*key[:2],numbered_steps[recorded])
    return aliases.get(key,key) if aliases else key


def operation_comparison(records, target_total, baseline_total, *, complete=True, threshold_counts=(), executions=None,
                         alignment=(),application_keys=(),has_baseline=True,numbered_steps=None):
    groups={};identities={};encoded=[];excluded={}
    executions=executions or {}
    unbound={};contexts={}
    unavailable=dict(status='unavailable',rows=[],count_comparison_available=False)
    for row in records:
        side=row.get('side')
        if row.get('metric_kind')!='jank' or side not in ('target','baseline'):continue
        count=row.get('count',1)
        identity=row.get('observation_id')
        if not identity or type(count) is not int or count<0:
            excluded[operation_key(row)]='invalid_observation_count'
            continue
        if not count:continue
        key=operation_key(row,numbered_steps=numbered_steps)
        group=groups.setdefault(key,len(groups))
        event=identities.setdefault((side,row.get('source_id'),identity),len(identities))
        if key[2]=='未提供操作':
            scope=row.get('scope') or {}
            execution=executions.get((side,row.get('source_id')))
            # Captures of a single execution share the same directory inventory.
            owner=execution['source_ids'][0] if execution else row.get('source_id')
            context=(group,side,owner,scope.get('test_case_execution_id'),scope.get('operation_binding_reason'))
            if context not in contexts:
                contexts[context]=unbound_operation(row,execution)
            unbound.setdefault((group,event),context)
        encoded.append((group,event,count if side=='target' else 0,
                        count if side=='baseline' else 0,count if side=='target' else -count))
    if has_baseline and not groups and not excluded:
        return dict(status='available',rows=[],count_comparison_available=complete and target_total==baseline_total==0)
    # Reconcile distinct keys once, before projecting counts. The native port
    # never receives event arrays, cards or the underlying trace.
    alignment=list(alignment)
    for i,lane in enumerate(alignment):
        name=lane['atom_scene_operation'].rstrip()
        if name!=lane['atom_scene_operation']:
            alignment[i]=dict(lane,atom_scene_operation=name)
    threshold_counts=list(threshold_counts)
    keys=dict.fromkeys(groups)
    keys.update(dict.fromkeys(excluded))
    keys.update(dict.fromkeys((x['app_name'],x['test_scene_name'],x['atom_scene_operation']) for x in alignment))
    keys.update(dict.fromkeys(operation_key({'scope':x}) for x in threshold_counts))
    keys.update(dict.fromkeys((app,scene,name.rstrip()) for app,scene,name in application_keys))
    aliases={}
    ambiguous=set()
    if len(keys)>1 and any(len(k[0] or '')==15 for k in keys):
        from .. import native_unit
        contexts_by_name={}
        request=[dict(app=app,group=str(contexts_by_name.setdefault((scene,name),len(contexts_by_name))))
                 for app,scene,name in keys]
        names=native_unit.execute(dict(schema='native-operation-applications/1',keys=request))['names']
        for key,app in zip(keys,names,strict=True):
            if not app:ambiguous.add(key)
            elif app!=key[0]:aliases[key]=(app,*key[1:])
    if aliases:
        previous=groups
        groups={}
        remap=[groups.setdefault(aliases.get(k,k),len(groups)) for k in previous]
        encoded=[(remap[g],*rest) for g,*rest in encoded]
        unbound={(remap[g],event):key for (g,event),key in unbound.items()}
        excluded={aliases.get(k,k):reason for k,reason in excluded.items()}
    gaps=[dict(app_name=key[0],test_scene_name=key[1],atom_scene_operation=key[2],reason=reason)
          for key,reason in excluded.items()]
    if excluded:
        excluded_groups={groups[key] for key in excluded if key in groups}
        encoded=[item for item in encoded if item[0] not in excluded_groups]
    if not encoded and gaps:
        return dict(unavailable,count_exclusions=gaps)
    if not encoded and not alignment:
        return dict(status='available',rows=[],count_comparison_available=complete and target_total==baseline_total==0)
    values=project_counts(encoded,len(groups),1) if encoded else ()
    if values is None:return unavailable
    # Use only positions retained by the native global observation deduplicator.
    breakdown={}
    if unbound:
        detail_groups={};details=[];counts=[]
        offset=len(groups)*3
        for position in values[offset+1:offset+1+int(values[offset])]:
            group,event,target,baseline,delta=encoded[position]
            key=unbound.get((group,event))
            if key is None:continue
            if key not in detail_groups:
                detail=contexts[key]
                detail_groups[key]=len(details)
                details.append(detail)
                breakdown.setdefault(group,[]).append(detail)
            counts.append((detail_groups[key],event,target,baseline,delta))
        if counts:
            projected=project_counts(counts,len(details),0)
            if projected is None:return unavailable
            for index,detail in enumerate(details):
                column=0 if detail['side']=='target' else 1
                detail['frame_count']=int(projected[index*3+column])
    rows=[]
    for key,index in groups.items():
        target,baseline,delta=map(int,values[index*3:index*3+3])
        if target or baseline:
            rows.append(dict(app_name=key[0],test_scene_name=key[1],atom_scene_operation=key[2],
                             target_count=target,baseline_count=baseline,frame_count_delta=delta))
            if index in breakdown:
                rows[-1]['unbound_executions']=breakdown[index]
    # Only native counts admit comparison rows. Alignment is evidence for those
    # rows, including normal captures on the opposite side of a detected jank.
    admitted={(r['app_name'],r['test_scene_name'],r['atom_scene_operation']):r for r in rows}
    seen={}
    for lane in alignment:
        original=lane['app_name'],lane['test_scene_name'],lane['atom_scene_operation']
        key=aliases.get(original,original)
        row=admitted.get(key)
        if row is None:
            if has_baseline or not all(key) or key in excluded or key in ambiguous:continue
            row=admitted[key]=dict(app_name=key[0],test_scene_name=key[1],atom_scene_operation=key[2],
                                   target_count=0,baseline_count=0,frame_count_delta=0)
            rows.append(row)
        if key!=original:lane=dict(lane,app_name=key[0])
        # Compare payloads only on repeated clocks. A different peer, time,
        # stage or thread is evidence worth keeping.
        clock=tuple((lane.get(side) or {}).get(field) for side in ('target','baseline')
                    for field in ('source_id','thread_id','start_ns','end_ns'))
        bucket=seen.setdefault((key,lane.get('execution_id'),lane.get('operation_ordinal'),clock),[])
        if lane in bucket:continue
        bucket.append(lane)
        row.setdefault('operation_alignment',[]).append(lane)
    from .operation_behavior_report import drawing_observations
    observed={}
    for original,canonical in aliases.items():
        observed.setdefault(canonical,[]).append(original[0])
    for row in rows:
        if names:=observed.get((row['app_name'],row['test_scene_name'],row['atom_scene_operation'])):
            row['app_aliases']=names
        if lanes:=row.get('operation_alignment'):
            row['drawing_observations']=list(drawing_observations(lanes))
    # Validate saved observation coverage against the existing overview census
    # using the same native integer projector, without a Python sum fallback.
    totals=project_counts([(0,i,r['target_count'],r['baseline_count'],r['frame_count_delta'])
                           for i,r in enumerate(rows)],1,0)
    if totals is None:return unavailable
    available=complete and not gaps and int(totals[0])==target_total and int(totals[1])==baseline_total
    _attach_threshold_counts(admitted, threshold_counts, aliases)
    rows.sort(key=lambda r:(-r['frame_count_delta'],r['baseline_count'],r['app_name'],r['test_scene_name'],r['atom_scene_operation']))
    result=dict(status='available',rows=rows,count_comparison_available=bool(available))
    if gaps:result['count_exclusions']=gaps
    return result


def _attach_threshold_counts(admitted, counts, aliases):
    groups={}
    near_frames={}
    definitions={}
    encoded=[]
    for identity, receipt in enumerate(counts):
        side=receipt['side']
        key=operation_key({'scope':receipt})
        key=aliases.get(key,key)
        if key not in admitted:continue
        detector=receipt.get('detector','radar_count')
        near_frames.setdefault(key,[]).extend(dict(frame,side=side) for frame in receipt.get('near_normal_frames',()))
        threshold=receipt['threshold']
        definitions.setdefault(key,{})[detector,threshold]=None
        group=groups.setdefault((key,detector,threshold),len(groups))*3
        for offset, field in enumerate(('sample_count','near_jank_count','near_normal_count')):
            count=receipt[field]
            target,baseline=(count,0) if side=='target' else (0,count)
            encoded.append((group+offset,identity,target,baseline,target-baseline))
    if not encoded:
        return
    values=project_counts(encoded,len(groups)*3,0)
    if values is None:
        return
    for key,row in admitted.items():
        if near_frames.get(key):
            row['near_normal_frames']=near_frames[key]
        bands=[]
        for detector,threshold in definitions.get(key,()):
            start=groups[key,detector,threshold]*9
            target_samples,baseline_samples,_,target_jank,baseline_jank,delta,target_normal,baseline_normal,_=map(
                int,values[start:start+9])
            if target_jank or baseline_jank:
                bands.append(dict(detector=detector,threshold=threshold,
                    target_samples=target_samples,baseline_samples=baseline_samples,
                    target_near_jank=target_jank,baseline_near_jank=baseline_jank,
                    target_near_normal=target_normal,baseline_near_normal=baseline_normal,
                    near_jank_delta=delta if target_samples and baseline_samples else None))
        if bands:
            deltas=[band['near_jank_delta'] for band in bands]
            # This is a bound on the observed increase, with a same-threshold
            # baseline near-normal count available to support each component.
            candidates=sum(min(band['near_jank_delta'],band['baseline_near_normal'])
                           for band in bands if (band['near_jank_delta'] or 0)>0)
            row['threshold_sensitivity']=dict(bands=bands,
                near_jank_delta=None if None in deltas else sum(deltas),
                possible_fluctuation_frames=min(candidates,max(0,row['frame_count_delta'])))


def restore_count_deltas(comparison):
    """Recover old display deltas from saved counts; keep coverage and agent state."""
    rows=comparison.get('rows') or []
    if not any(row.get('frame_count_delta') is None for row in rows):return comparison
    encoded=[]
    for index,row in enumerate(rows):
        target=row.get('target_count');baseline=row.get('baseline_count')
        if any(type(value) is not int or value<0 for value in (target,baseline)):return comparison
        encoded.extend(((index,index*2,target,0,target),(index,index*2+1,0,baseline,-baseline)))
    values=project_counts(encoded,len(rows),1)
    if values is None:return comparison
    return dict(comparison,rows=[dict(row,frame_count_delta=int(values[index*3+2]))
                                for index,row in enumerate(rows)])
