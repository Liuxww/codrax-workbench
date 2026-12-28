"""Project existing operation identities into an authorized comparison handoff.

This consumes saved native assignments and the shared operation-key contract;
it does not match frames, infer operation names or borrow another execution.
"""
from collections import defaultdict
from pathlib import Path

from .target_admission import operation_key
from .summary_statistics import frame_totals

POLICY = 'summary-same-execution-operation/1'
MISSING = '基线没有对应的 Trace'


def row_key(row, source, operation):
    scope = dict(row.get('scope') or {})
    for key,value in (('test_case_name',row.get('test_case') or source.get('test_case_name')),
        ('test_case_execution_id',source.get('test_case_execution_id')),
        ('operation_name',row.get('operation') or operation.get('atom_scene_operation'))):
        if scope.get(key) in (None,''):scope[key]=value
    key=operation_key(scope)
    if key is None:return None
    if source.get('test_case_name') not in (None,'',key[0]):return None
    if source.get('test_case_execution_id') not in (None,'',key[1]):return None
    return key


def _window(scope):
    a,b=scope.get('operation_start_us'),scope.get('operation_end_us')
    if type(a) is int and type(b) is int and 0<=a<b:return (a*1000,b*1000)
    if scope.get('time_domain')=='trace':
        a,b=scope.get('start_us'),scope.get('end_us')
        if isinstance(a,(int,float)) and isinstance(b,(int,float)) and 0<=a<b:
            return (round(a*1000),round(b*1000))
    return None


def select_scope(operations, rows, sources, catalog, check):
    ops={op['operation_id']:op for op in operations}
    source_map={s['source_id']:s for s in sources}
    aliases={key:s['source_id'] for s in sources for key in (s['source_id'],s.get('prepared_source_id')) if key}
    entries=defaultdict(dict);keys={};windows=defaultdict(set)
    def register(oid,sid,key,window):
        if key is None or sid not in source_map:return
        source=source_map[sid]
        if source.get('side') not in ('target','baseline'):return
        if source.get('test_case_name') not in (None,'',key[0]):return
        if source.get('test_case_execution_id') not in (None,'',key[1]):return
        if not Path(source['path']).is_file():return
        entries[(oid,key)][sid]=source['side']
        if window:windows[(oid,key,sid)].add(window)
    for row in rows:
        check();sid=row.get('source_id');oid=row.get('operation_id')
        if oid not in ops or sid not in source_map:continue
        key=row_key(row,source_map[sid],ops[oid])
        if (row.get('operation_alignment') or {}).get('status')=='unmatched':key=None
        keys[row['observation_id']]=key
        register(oid,sid,key,_window(row.get('scope') or {}))
    # Saved operation catalogs also cover baseline operations with zero jank.
    for scope in catalog:
        check();sid=aliases.get(scope.get('source_id'))
        key=operation_key(scope)
        if sid is None or key is None:continue
        for oid,op in ops.items():
            if scope.get('test_case_name')!=op['test_scene_name'] or key[3]!=op['atom_scene_operation'].rstrip():continue
            register(oid,sid,key,_window(scope))
    for oid,op in ops.items():
        for record in (op.get('startup_state_comparison') or {}).get('executions') or []:
            check();sid=aliases.get(record.get('source_id'));scope=record.get('scope') or {}
            register(oid,sid,operation_key(scope),_window(scope))
    physical_keys={(r.get('source_id'),r.get('thread_id'),r.get('start_ns'),r.get('end_ns')):keys.get(r.get('observation_id')) for r in rows}
    def reference_key(row):
        base=row.get('baseline') or {};sid=base.get('source_id')
        if sid not in source_map:return None
        if base.get('scope'):return row_key(base,source_map[sid],ops[row['operation_id']])
        if base.get('observation_id') in keys:return keys[base['observation_id']]
        return physical_keys.get((sid,base.get('thread_id'),base.get('start_ns'),base.get('end_ns')))
    # An explicit saved native frame reference proves the baseline operation
    # even when no anomalous baseline frame was published. Never accept a
    # reference from a different registered execution.
    for row in rows:
        check();oid=row.get('operation_id');key=keys.get(row.get('observation_id'))
        base=row.get('baseline') or {};sid=base.get('source_id');comparison=row.get('comparison') or {}
        if key is None or sid not in source_map or source_map[sid].get('side')!='baseline':continue
        if not (comparison.get('matched') or comparison.get('reference_only')):continue
        if (row.get('baseline_operation_alignment') or {}).get('status')=='unmatched':continue
        if source_map[sid].get('test_case_name')!=key[0] or source_map[sid].get('test_case_execution_id')!=key[1]:continue
        known=reference_key(row)
        if known is not None and known!=key:continue
        a,b=base.get('start_ns'),base.get('end_ns')
        window=(a,b) if type(a) is int and type(b) is int and 0<=a<b else None
        register(oid,sid,key,None if windows.get((oid,key,sid)) else window)
    paired={identity for identity,members in entries.items() if set(members.values())=={'target','baseline'}}
    # Only deliver pairs for which both sides have a saved query range.
    paired={identity for identity in paired if all(any(windows.get((*identity,sid))
        for sid,side in entries[identity].items() if side==wanted) for wanted in ('target','baseline'))}
    allowed=[];excluded=[]
    for row in rows:
        check();oid=row.get('operation_id');sid=row.get('source_id');key=keys.get(row.get('observation_id'))
        identity=(oid,key)
        if identity not in paired or not windows.get((oid,key,sid)):
            excluded.append(row);continue
        value=dict(row)
        baseline=value.get('baseline') or {};bsid=baseline.get('source_id')
        known=reference_key(row)
        if bsid and (bsid not in entries[identity] or not windows.get((oid,key,bsid)) or (known is not None and known!=key)):
            for field in ('baseline','comparison','difference_results','difference_investigation'):value.pop(field,None)
        allowed.append(value)
    allowed_windows=defaultdict(set)
    for identity in paired:
        for sid in entries[identity]:allowed_windows[sid].update(windows.get((*identity,sid)) or ())
    selected=[s for s in sources if allowed_windows.get(s['source_id'])]
    partitions=[];allowed_operations=[]
    for oid,op in ops.items():
        matched=[r for r in allowed if r.get('operation_id')==oid]
        missing=[r for r in excluded if r.get('operation_id')==oid and r.get('side')=='target']
        admitted=frame_totals(matched,check)
        rejected=frame_totals(missing,check)
        missing_groups=defaultdict(list)
        for row in missing:missing_groups[keys.get(row.get('observation_id'))].append(row)
        details=[]
        for key,values in missing_groups.items():
            counts=frame_totals(values,check)
            details.append(dict(execution_id=key[1] if key else None,operation_index=key[2] if key else None,
                target_frames=counts['target_frames'],reason=MISSING if key else '未保存可核验的操作身份，未调用 LLM'))
        count=len([identity for identity in paired if identity[0]==oid])
        partitions.append(dict(operation_id=oid,app_name=op.get('app_name','未提供应用'),test_scene_name=op['test_scene_name'],
            atom_scene_operation=op['atom_scene_operation'],matched=dict(operation_executions=count,**admitted),
            unmatched=dict(operation_executions=len(missing_groups),target_frames=rejected['target_frames'],reason=MISSING,executions=details)))
        if count:
            clean={k:op[k] for k in ('operation_id','app_name','test_scene_name','atom_scene_operation','has_baseline') if k in op}
            clean.update(target_count=admitted['target_frames'],baseline_count=admitted['baseline_frames'],frame_count_delta=admitted['frame_delta'])
            allowed_operations.append(clean)
    public=dict(schema=POLICY,partitions=partitions,has_corresponding_trace=bool(paired),
        note='仅同执行ID、同操作的对应范围进入agent；无对应范围由宿主直接说明，不进入LLM。')
    return dict(operations=allowed_operations,rows=allowed,sources=selected,windows=dict(allowed_windows),
        allowed_keys={oid:{key for opid,key in paired if opid==oid} for oid in ops},public=public)
