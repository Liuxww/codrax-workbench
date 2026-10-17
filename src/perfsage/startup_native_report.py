"""Adapt saved native facts to the unchanged startup report template.

No queries, statistical aggregation, milestone inference or root decisions.
Whole-scope impacts stay whole when native sub-stage attribution is absent.
"""
from .vnext.native_preview_projection import preview_window
from .analysis.results import _hypothesis_title
from .vnext.native_supplementary_projection import append_native_supplementary
import json


def _scope_key(source, observation):
    return source,json.dumps(observation,sort_keys=True,separators=(',',':'))


def _boundary(name):
    return {'application_start':'应用启动','application_lifecycle':'应用生命周期',
        'application_frame_endpoint':'应用首帧边界',
        'launcher_DispatchTouchEvent_UP_bundle_link':'桌面点击抬手',
        'launcher_UP':'桌面点击抬手'}.get(name,name)


def project(result):
    findings={}
    for finding in result['findings']:
        key=_scope_key(finding.get('source_id'),(finding.get('scope_identity') or {}).get('observation'))
        findings.setdefault(key,[]).append(finding)
    rows=[]
    for row in result['startups']:
        observation=row['observation']
        start=row['start_ns'];end=row['end_ns']
        owned=findings.get(_scope_key(row.get('source_id'),observation),[])
        costs=[];supplements=[];optimization_proposals=[]
        for finding in owned:
            optimization_proposals.extend(finding.get('native_optimization_proposals') or [])
            primary=finding.get('primary_conclusion') or {}
            if primary.get('status')=='supported' and primary.get('impact_duration_ns') is not None:
                detail=primary.get('function_detail') or {}
                name=primary.get('function') or detail.get('name') or _hypothesis_title(primary)
                costs.append(dict(cause_id=primary.get('id') or finding['observation_id'],
                    title=_hypothesis_title(primary),function_name=name,path=[name],
                    thread_name='主线程' if finding.get('thread_id')==observation.get('main_thread_id',observation.get('thread_id'))
                        else finding.get('thread_name') or str(finding.get('thread_id')),
                    state=primary.get('scheduler_state') or primary.get('state') or '未确认',
                    duration_ms=primary['impact_duration_ns']/1e6,impact_ms=primary['impact_duration_ns']/1e6,
                    count=detail.get('calls','—'),intervals_us=[[finding['start_ns']/1000,finding['end_ns']/1000]],
                    wait_root_causes=[primary],function_load_projection='exclusive_running/1'))
            supplements.extend(finding.get('native_frame_explanations') or [])
            seed=([dict(root_cause_id=primary.get('root_cause_id') or primary.get('mechanism'),
                root_cause=_hypothesis_title(primary),thread_id=finding.get('thread_id'))]
                if primary.get('status')=='supported' else [])
            supplements.extend(append_native_supplementary(seed,finding)[len(seed):])
        stages=[dict(group='启动过程',stage=_boundary(stage['start_boundary'])+' → '+_boundary(stage['end_boundary']),
            start_us=stage['start_ns']/1000,end_us=stage['end_ns']/1000,
            duration_ms=stage['duration_ns']/1e6,causes=[],render_work=[])
            for stage in row['stages'] if 'start_ns' in stage and 'end_ns' in stage]
        if costs:
            stages.append(dict(group='启动过程',stage='启动区间整体取证（未按阶段分摊）',
                start_us=start/1000,end_us=end/1000,duration_ms=(end-start)/1e6,
                causes=costs,render_work=[]))
        endpoint=row.get('first_frame_endpoint') or {}
        first=endpoint.get('timestamp_ns') if endpoint.get('status')=='observed' else None
        durations={key:value/1e6 for key,value in (row.get('report_measurements') or {}).items()}
        # Older saved native results have an explicit endpoint but no report
        # measurements. Converting its coordinate does not discover a boundary.
        if first is not None:durations.setdefault('first_frame',(first-start)/1e6)
        complete=observation.get('complete_ns')
        if complete is None and row.get('complete_basis')=='external_Excel_interval_end':complete=end
        views=[preview_window(f['frame_trace_window']) for f in owned if f.get('frame_trace_window')]
        if len(views)>1:raise ValueError('startup report requires a composed native preview')
        view=views[0] if views else None
        if view is not None:
            view=dict(view,overview_stages=[dict(label=p['stage'],start_ms=(p['start_us']-start/1000)/1000,
                end_ms=(p['end_us']-start/1000)/1000) for p in stages if not p['causes']])
        converted=dict(row,trace_id=observation.get('trace_id') or row.get('source_id'),
            trace_path=observation.get('trace_path',''),platform=row.get('startup_platform') or 'aosp',
            process_id=observation.get('main_thread_id',observation.get('thread_id')),
            thread_id=observation.get('main_thread_id',observation.get('thread_id')),
            startup_type=observation.get('startup_type') or 'unknown',
            start_us=start/1000,evidence_end_us=end/1000,first_frame_us=None if first is None else first/1000,
            response_us=None if observation.get('response_ns') is None else observation['response_ns']/1000,
            complete_us=None if complete is None else complete/1000,durations_ms=durations,
            milestone_evidence=dict(start=row.get('start_evidence'),response=row.get('response_evidence','not_observed'),
                first_frame=endpoint.get('kind') if first is not None else 'not_observed',
                complete=row.get('completion_evidence','not_observed')),
            flow_analysis=dict(stages=stages,completion_observed='content' in durations),
            startup_causes=costs,supplementary_explanations=supplements,trace_view=view,
            optimization_proposals=optimization_proposals,
            slices=[],execution_tracks=[],startup_comparison=dict(status=row.get('comparison_status','unpaired')))
        rows.append(converted)
    applications=[]
    for app in result['applications']:
        applications.append(dict(application_name=(app.get('business_identity') or {}).get('application_name','未知应用'),
            target_count=app['target_startup_count'],baseline_count=app['baseline_startup_count'],
            types=app.get('report_types') or {side:dict(cold=0,warm=0,hot=0,unknown=app[side+'_startup_count']) for side in ('target','baseline')},
            metrics=app.get('report_metrics') or {metric:dict(target=None,baseline=None) for metric in ('response','present','content','first_frame','complete')}))
    return dict(result,startups=rows,applications=applications,findings=[],
        errors=[dict(item,error=item.get('error') or item.get('reason') or '分析证据未完整') for item in result.get('errors',[])])


def render(result):
    from .startup_report import render_startup_report
    return render_startup_report(dict(result,native_startup_schema='native-startup-calculations/1'))
