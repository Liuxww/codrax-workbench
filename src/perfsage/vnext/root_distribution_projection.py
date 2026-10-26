"""Encode exact saved root membership for the shared native count projection."""
from ..analysis.decision_kernel import project_counts


def distributions(members, *, include_partial_operations=False):
    groups={};identities={};records=[]
    for member in members:
        scope=member.get('scope') or {}
        source=member.get('source_id');observation=member.get('observation_id')
        if not source or not observation:continue
        def take(*names):return next((scope[name] for name in names if scope.get(name) not in (None,'')),None)
        app=take('application','application_name','app_name') or '应用未确认'
        case=take('test_case_name','test_case','test_scene_name')
        ordinal=take('operation_index','operation_ordinal')
        operation=take('operation_name','operation','atom_scene_operation')
        locations=[('application',app,None,None,None)]
        if include_partial_operations or (case and operation and ordinal is not None):
            locations.append(('operation',app,case,str(ordinal) if ordinal is not None else None,operation))
        for group in locations:
            code=groups.setdefault(group,len(groups))
            for identity,counts in ((('observation',source,observation),(1,0,0)),(('source',source),(0,1,0))):
                ident=identities.setdefault(identity,len(identities))
                records.append((code,ident,*counts))
    if not records:return dict(application_distribution=[],operation_distribution=[])
    output=project_counts(records,len(groups),2)
    if output is None:
        return dict(application_distribution=[],operation_distribution=[],distribution_status='native_unavailable')
    projected=dict(application_distribution=[],operation_distribution=[],distribution_status='complete_for_bound_members')
    for (kind,app,case,ordinal,operation),code in groups.items():
        row=dict(app_name=app,observation_count=int(output[code*3]),source_count=int(output[code*3+1]))
        if kind=='operation':row.update(test_case_name=case,operation_index=ordinal,operation_name=operation)
        projected[kind+'_distribution'].append(row)
    for rows in (projected['application_distribution'],projected['operation_distribution']):
        rows.sort(key=lambda row:-row['observation_count'])
    return projected
