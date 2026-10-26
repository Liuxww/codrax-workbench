"""Bind native per-execution inventory to display applications; native aggregation."""
from collections import defaultdict
from math import isfinite
from ..analysis.resource_sample_statistics import operation_statistics,target_fault_groups
from .saved_report_inputs import source_applications


def overview_distribution(result, statistics):
    """Keep saved unmatched frames visible without inventing operation scope."""
    output=[dict(app_name=row['business_identity']['application_name'],
        test_scene_name=row['business_identity']['test_case_name'],
        operation_ordinal=row['business_identity']['operation_index'],
        operation_name=row['business_identity']['operation_name'],
        target_count=row['target_anomaly_frames'] if row['target_execution_count'] else None,
        baseline_count=row['baseline_anomaly_frames'] if row['baseline_execution_count'] else None)
        for row in statistics]
    inventory=result.get('operation_frame_inventory') or {}
    observations=result.get('operation_frame_observations') or {}
    sources={row['source_id']:row for row in result.get('sources',[])}
    apps=source_applications(result)
    def identity(row):
        return tuple(row.get(field) for field in ('source_id','thread_id','start_ns','end_ns'))
    # Timeline rows retain known case/application coordinates; the compact
    # unassigned inventory remains usable when timeline rows were omitted.
    annotations={identity(row):row for row in observations.get('rows',[])
        if (row.get('operation_alignment') or {}).get('status')=='unmatched'}
    candidates=list(inventory.get('unassigned_frame_observations') or [])
    candidates.extend(annotations.values())
    groups={};intervals={};physical={};records=[]
    for raw in candidates:
        key=identity(raw)
        if any(value is None for value in key):continue
        row=annotations.get(key,raw);source=sources.get(key[0],{})
        side=row.get('side') or source.get('side') or source.get('role')
        if side not in ('target','baseline'):continue
        state=row.get('detection_state',raw.get('detection_state'))
        if type(state) is not int or state<=0:continue
        scope=row.get('scope') or {}
        app=scope.get('application_name') or scope.get('application') or apps.get(key[0]) or '未知应用'
        case=scope.get('test_case_name') or source.get('test_case_name') or '未知用例'
        group=groups.setdefault((app,case),len(groups))
        interval=intervals.setdefault((side,*key),len(intervals))
        execution=physical.setdefault(source.get('physical_execution_identity') or key[0],len(physical))
        # The existing native statistics kernel deduplicates exact saved frame
        # intervals and sums integer detector counts. No Trace query or detector.
        records.append((group,0 if side=='target' else 1,execution,interval,1,0,1,0,-1,-1))
    if records:
        values=operation_statistics(records,len(groups))
        for (app,case),group in groups.items():
            value=values[group]
            output.append(dict(app_name=app,test_scene_name=case,operation_ordinal=None,
                operation_name='未匹配到操作',operation_alignment='unmatched',
                target_count=int(value[6]) if value[0] else None,
                baseline_count=int(value[7]) if value[1] else None))
    return output


def project(result):
    from .operation_report import _display_ordinal
    sources={row['source_id']:row for row in result.get('sources',[])}
    apps=source_applications(result);groups={};physical={};intervals={};records=[];members=defaultdict(dict)
    admission_groups={};record_admissions=[]
    for row in (result.get('operation_frame_inventory') or {}).get('operations',[]):
        scope=row.get('scope') or {};source=row.get('source_id');side=row.get('side')
        app=scope.get('application_name') or scope.get('application') or apps.get(source)
        case=scope.get('test_case_name');ordinal=_display_ordinal(scope.get('operation_index'));name=scope.get('operation_name')
        execution=scope.get('test_case_execution_id')
        if side not in ('target','baseline') or any(v in (None,'') for v in (app,case,ordinal,name,execution)):continue
        if row.get('status') not in ('observed','truncated'):continue
        descriptor=sources.get(source,{})
        if descriptor.get('status') not in (None,'observed','discovered','partial'):continue
        identity=descriptor.get('physical_execution_identity')
        if not isinstance(identity,str) or not identity:continue
        counts=[row.get(field) for field in ('frame_count','normal_frames','anomaly_frames','unmeasured_frames')]
        if any(type(v) is not int or v<0 for v in counts):continue
        key=(app,case,ordinal,name);group=groups.setdefault(key,len(groups))
        admission=admission_groups.setdefault((key,str(execution)),len(admission_groups))
        pid=physical.setdefault(identity,len(physical))
        start=row.get('start_ns');end=row.get('end_ns')
        if type(start) is not int or type(end) is not int:start=end=-1
        interval=(side,source,execution,start,end)
        iid=intervals.setdefault(interval,len(intervals))
        records.append((group,0 if side=='target' else 1,pid,iid,*counts,start,end))
        record_admissions.append(admission)
        members[key].setdefault(interval,dict(row,test_case_execution_id=execution))
    if not groups:return []
    admitted=target_fault_groups([(admission,*row[1:]) for row,admission in zip(records,record_admissions)],len(admission_groups))
    records=[row for row,admission in zip(records,record_admissions) if admitted[admission]]
    active={row[0] for row in records};retained={}
    for group in range(len(groups)):
        if group in active:retained[group]=len(retained)
    if not retained:return []
    records=[(retained[row[0]],*row[1:]) for row in records if row[0] in retained]
    values=operation_statistics(records,len(retained));output=[]
    fields=('execution_count','frame_count','normal_frames','anomaly_frames','unmeasured_frames')
    for (app,case,ordinal,name),index in groups.items():
        if index not in retained:continue
        value=values[retained[index]];item=dict(business_identity=dict(application_name=app,test_case_name=case,
            operation_index=ordinal,operation_name=name),executions=[row for row in members[(app,case,ordinal,name)].values()
                if admitted[admission_groups[((app,case,ordinal,name),str(row['test_case_execution_id']))]]])
        for offset,field in enumerate(fields):
            for side_index,side in enumerate(('target','baseline')):item[side+'_'+field]=int(value[offset*2+side_index])
        for field,position in (('target_median_duration_ns',10),('baseline_median_duration_ns',11),
                ('median_duration_delta_ns',12),('target_anomaly_rate',13),('baseline_anomaly_rate',14),('anomaly_rate_delta',15)):
            item[field]=value[position] if isfinite(value[position]) else None
        output.append(item)
    return output
