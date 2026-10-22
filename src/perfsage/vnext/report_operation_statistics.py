"""Bind native per-execution inventory to display applications; native aggregation."""
from collections import defaultdict
from math import isfinite
from ..analysis.resource_sample_statistics import operation_statistics,target_fault_groups
from .saved_report_inputs import source_applications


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
