"""Investigate missing pre-frame work through the shared facts and root rules."""
from ..analysis.results import _hypothesis_title, wait_evidence_text
from copy import deepcopy


def investigate_pre_frame(raw,previous,selected,analysis_start,*,facts_query,frame_analyzer,
                          chart_projector,policy,backend):
    """Append an independently measured gap; preserve the existing frame cause."""
    left=int(previous['end_ns']);right=int(selected['start_ns'])
    if left>=analysis_start or right<=left:return None
    if not previous.get('marker_complete',True):
        return dict(status='unchecked',reason='前一帧未闭合，无法确定帧前取证起点',explanations=[])
    tid=selected['thread_id']
    def query(end):
        return dict(thread_id=tid,start_time_us=left//1000,end_time_us=(end+999)//1000,
            analysis_depth='deep',max_wakeup_depth=8,max_wakeup_nodes=256,
            include_scheduler_transitions=True,include_frame_trace=True,
            frame_start_ns=left,frame_end_ns=end)
    facts=facts_query(raw,[query(right),query(selected['end_ns'])],backend)
    if len(facts)!=2:
        return dict(status='insufficient',reason='帧前查询未返回完整事实',explanations=[])
    fact,chart_fact=facts
    observation=dict(thread_id=tid,start_ns=left,end_ns=right,result=fact,
        observation_id='pre-frame:%s:%s'%(tid,right),scope=dict(platform=selected.get('platform')))
    hypotheses,_,_=frame_analyzer(observation,fact,policy=policy)
    supported=[h for h in hypotheses if h.get('status')=='supported' and
               h.get('mechanism') not in ('excluded_by_constraint',None)]
    states={key:round(value/1e6,3) for key,value in (fact.get('states_ns') or {}).items()}
    summary='前一帧结束到当前帧开始 %.3f ms；%s；帧前工作不等同于已证明绘帧因果。'%(
        (right-left)/1e6,'；'.join('%s %.3f ms'%(key,value) for key,value in states.items()))
    explanations=[dict(root_cause='帧前线程活动（因果待核实）',root_cause_id='pre_frame_observation',
        evidence=summary,analysis_context='pre_frame',thread_id=tid,evidence_status='observed',
        high_load_threads=[],priority_competitors=[])]
    explanations.extend(dict(root_cause='帧前工作：'+_hypothesis_title(h),
        root_cause_id='pre_frame:'+str(h['mechanism']),evidence=summary+' '+wait_evidence_text(h),
        state_hypothesis=h,
        analysis_context='pre_frame',thread_id=tid,evidence_status='supported',
        high_load_threads=[],priority_competitors=[]) for h in supported)
    chart_observation=dict(observation,end_ns=selected['end_ns'],result=chart_fact)
    chart=chart_projector(chart_observation,supported[0]) if supported else None
    if chart is None:chart=deepcopy(chart_fact.get('frame_trace_window'))
    return dict(status='analyzed',start_ns=left,end_ns=right,previous_frame=previous['name'],
        current_frame=selected['name'],states_ms=states,hypotheses=hypotheses,
        reason=summary,explanations=explanations,
        trace_evidence=dict(title='前一帧结束至当前帧结束的 Trace 证据',target=chart) if chart else None)
