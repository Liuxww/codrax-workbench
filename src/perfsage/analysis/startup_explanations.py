"""Supplement startup evidence without rewriting stages or statistical titles."""
import math
from .pipeline import investigate, analysis_policy, scheduler_state_explanations


def explain_startup(row,facts):
    from ..trace_pipeline_vnext import query_snapshot
    raw=facts.get('_trace_snapshot')
    if raw is None:return
    start=row.get('start_us');end=row.get('evidence_end_us')
    if start is None or end is None or end<=start:
        spans=row.get('time_budget') or []
        if not spans:return
        start=min(span['start_us'] for span in spans);end=max(span['end_us'] for span in spans)
    cfg=facts.get('_startup_wait_config') or {};policy=analysis_policy(cfg,'startup_wait')
    limit=max(0,min(32,int(cfg.get('startup_analysis',{}).get('max_explanation_queries',8)))
              -int(row.get('_startup_pair_queries',0)))
    tids=[row['thread_id']]+[record['thread_id'] for record in row.get('critical_dependencies') or []]
    # A proven render association is another critical execution track.
    tids+= [track['thread_id'] for track in row.get('execution_tracks') or [] if track.get('thread_role')=='render']
    tids=list(dict.fromkeys(tids));causes=[];diagnostics=[];used=0;primary_evidence=[]
    for tid in tids:
        if used>=limit:
            diagnostics.append(dict(thread_id=tid,reason='startup_explanation_query_budget'));break
        try:
            result=query_snapshot(raw,[dict(thread_id=tid,start_time_us=math.floor(start),end_time_us=math.ceil(end),
                analysis_depth='shallow',investigation_profile='none',include_scheduler_transitions=True,max_explanation_queries=max(0,limit-used-1))],
                cfg.get('backend','numpy'))[0]
            investigation=investigate(dict(thread_id=tid,start_ns=int(start*1000),end_ns=int(end*1000),
                scope=dict(platform=row.get('platform')),constraints=cfg.get('constraints') or {},result=result),policy)
            from .evidence_dedup import primary_function_evidence
            for stage in (row.get('flow_analysis') or {}).get('stages') or []:
                for cost in stage.get('causes') or []:
                    if not ((cost.get('thread_name')=='主线程' and tid==row['thread_id']) or
                            (result.get('thread_name') and cost.get('thread_name')==result['thread_name'])):
                        continue
                    for hypothesis in cost.get('wait_root_causes') or []:
                        primary_evidence.append(primary_function_evidence(dict(thread_id=tid,
                            start_ns=int(start*1000),end_ns=int(end*1000),result=result),hypothesis))
        except (ValueError,KeyError,TypeError,OverflowError) as exc:
            used+=1;diagnostics.append(dict(thread_id=tid,reason='startup_explanation_query_failed',
                explanation='启动补充证据查询未完成',detail=str(exc)));continue
        used+=1+investigation['queries'];causes.extend(investigation['causes']);diagnostics.extend(investigation['diagnostics'])
        causes.extend(scheduler_state_explanations(dict(thread_id=tid,result=result,constraints=cfg.get('constraints') or {},
            hypotheses=[dict(scheduler_transitions=result.get('scheduler_transitions'))])))
    if not causes and not diagnostics:return
    from .explanations import append_explanations
    from .evidence_dedup import filter_primary_restatements
    for primary in primary_evidence:causes=filter_primary_restatements(primary,causes)
    row['supplementary_explanations']=append_explanations([],causes,context=dict(thread_id=row['thread_id'],result=dict(
        frame_thread_facts=[dict(thread_id=track['thread_id']) for track in row.get('execution_tracks') or []
                            if track.get('thread_role')=='render'],
        sleep_investigation=dict(blocker_ranking=row.get('critical_dependencies') or []))))
    row['explanation_audit']=dict(queries=used,max_queries=limit,diagnostics=diagnostics)
