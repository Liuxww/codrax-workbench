"""Project saved exclusive Running measurements through native medians."""
from collections import defaultdict
from math import isfinite
from ..analysis.resource_sample_statistics import medians


def project(report,result, *, by_operation=False,operation_executions=None):
    exact=defaultdict(list);local=defaultdict(list);physical={}
    for finding in result.get('findings',[]):
        scope=finding.get('scope') or {}
        app=scope.get('application') or scope.get('application_name')
        if not app:continue
        if by_operation:
            from .operation_report import _finding_operation
            app=_finding_operation(finding)
            if any(value in (None,'') for value in app):continue
            if operation_executions is not None and str(scope.get('test_case_execution_id')) not in operation_executions.get(app,()):continue
        side=finding.get('side');obs=finding.get('observation_id');source=finding.get('source_id')
        if side not in ('target','baseline') or not obs or not source:continue
        exact[(side,source,obs)].append(app);local[(side,obs)].append((source,app))
        position=tuple(finding.get(field) for field in ('thread_id','start_ns','end_ns'))
        if all(value is not None for value in position):physical[(side,source,obs)]=('physical',*position)
    def saved_measurements():
        yield from (report.get('comparison_work_measurements') or {}).get('measurements',[])
        from ..analysis.model_candidates import is_llm_candidate
        for finding in result.get('findings',[]):
            saved=finding.get('result') or {}
            # Native completeness covers each function's calls, independently of
            # scheduler gaps elsewhere in the observation window.
            role=next((h['thread_role'] for h in finding.get('hypotheses',[]) if h.get('thread_role')), 'frame')
            work=[dict(name=row.get('name'),thread_role=role,exclusive_running_ns=row.get('exclusive_running_ns'))
                  for row in saved.get('functions') or [] if row.get('measurement_complete') is True]
            if work:yield dict(status='complete',frame_ref=dict(side=finding.get('side'),source_id=finding.get('source_id'),observation_id=finding.get('observation_id')),work=work)
            for hypothesis in finding.get('hypotheses',[]):
                if hypothesis.get('status')!='supported' or is_llm_candidate(hypothesis):continue
                if hypothesis.get('source_id') not in (None,finding.get('source_id')):continue
                if hypothesis.get('observation_id') not in (None,finding.get('observation_id')):continue
                role=hypothesis.get('thread_role') or 'frame'
                details=[hypothesis.get('function_detail') or {}]+list(hypothesis.get('other_function_details') or [])
                work=[dict(name=row.get('name'),thread_role=role,exclusive_running_ns=row.get('exclusive_running_ns')) for row in details if row.get('name') and row.get('exclusive_running_ns') is not None]
                if work:yield dict(status='complete',frame_ref=dict(side=finding.get('side'),source_id=finding.get('source_id'),observation_id=finding.get('observation_id')),work=work)
    groups={};samples={}
    for measurement in saved_measurements():
        if measurement.get('status') not in ('complete','observed'):continue
        if measurement.get('status')=='observed' and measurement.get('unknown_ns')!=0:continue
        ref=measurement.get('frame_ref') or {};side=ref.get('side');obs=ref.get('observation_id');source=ref.get('source_id')
        binding=measurement.get('report_scope_binding') or {}
        if (binding.get('schema')=='saved-frame-scope-binding/1' and binding.get('side')==side
                and all(binding.get(field)==ref.get(field) for field in ('source_id','thread_id','start_ns','end_ns'))):
            bound_scope=binding.get('scope') or {}
            app=bound_scope.get('application') or bound_scope.get('application_name')
            if by_operation:
                from .operation_report import _finding_operation
                app=_finding_operation(dict(scope=bound_scope))
                if any(value in (None,'') for value in app):continue
                if operation_executions is not None and str(bound_scope.get('test_case_execution_id')) not in operation_executions.get(app,()):continue
            if not app:continue
            obs=('physical',ref.get('thread_id'),ref.get('start_ns'),ref.get('end_ns'))
        else:
            if source:
                apps=exact.get((side,source,obs),[])
                if len(apps)!=1:continue
                app=apps[0]
            else:
                matches=local.get((side,obs),[])
                if len(matches)!=1:continue
                source,app=matches[0]
        obs=physical.get((side,source,obs),obs)
        for work in measurement.get('work') or []:
            value=work.get('exclusive_running_ns');name=work.get('name');role=work.get('thread_role')
            if not name or not role or type(value) not in (int,float) or not isfinite(value) or value<0:continue
            group=(app,role,name);groups.setdefault(group,len(groups))
            identity=(group,side,source,obs)
            # Conflicting rows do not authorize choosing one or adding stack nodes.
            samples[identity]=None if identity in samples and samples[identity]!=value else value
    if not groups:return {}
    records=[(groups[group],0 if side=='target' else 1,value) for (group,side,_,_),value in samples.items() if value is not None]
    values=medians(records,len(groups));output=defaultdict(list)
    for (app,role,name),index in groups.items():
        target,baseline,delta,tc,bc=values[index]
        output[app].append(dict(name=name,thread_role=role,
            target_ns=target if isfinite(target) else None,baseline_ns=baseline if isfinite(baseline) else None,
            delta_ns=delta if isfinite(delta) else None,target_samples=int(tc),baseline_samples=int(bc)))
    for app,rows in output.items():
        rows.sort(key=lambda row:(row['target_ns'] is None,-(row['target_ns'] or 0),row['name']))
        output[app]=dict(rows=rows[:20],omitted=max(0,len(rows)-20),basis='per_frame_exclusive_running_median')
    return dict(output)
