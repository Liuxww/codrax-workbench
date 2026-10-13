"""Learned presence prioritizes investigation; it does not prove causality."""
import hashlib
from math import log
from ..frame_behavior_context import anchor_name
from ..trace_markers import is_non_stack_marker
from .rules import exclusive_function_load
from .impact import mechanism_impact_threshold


def rare_marker_work(finding, history, policy=None):
    facts=finding.get('result') or {}
    app=str((finding.get('scope') or {}).get('application') or facts.get('process_name') or '')
    counts=history.get((app,'main')) or {};total=counts.get('',0)
    if total<32:return []
    tid=finding.get('thread_id');start=finding['start_ns'];end=finding['end_ns']
    # Incomplete children still subtract from parents. The shared accountant
    # decides which complete calls have sufficient scheduler coverage.
    functions=[row for row in facts.get('functions') or []
               if str(row.get('thread_id',tid))==str(tid)]
    threshold=mechanism_impact_threshold(start,end,policy);candidates=[]
    functions_by_name=None
    for load in exclusive_function_load(functions,(facts.get('resource_context') or {}).get('target_running_intervals')):
        name=load['name'];template=anchor_name(name)
        if template not in counts:continue
        seen=counts[template];prevalence=seen/total
        if prevalence>.5 or load['running_ns']<threshold:continue
        if functions_by_name is None:
            functions_by_name={}
            for row in functions:functions_by_name.setdefault(row.get('name'),[]).append(row)
        markers=[dict(thread_id=tid,name=name,start_ns=row['start_ns'],end_ns=row['end_ns'])
                 for row in functions_by_name.get(name,()) if row.get('complete')
                 and row.get('marker_complete') is not False and not is_non_stack_marker(row)][:16]
        candidates.append(dict(root_cause=name+'高负载',root_cause_id='rare_work_'+hashlib.sha256(template.encode()).hexdigest()[:12],
            source='trace_mechanism',supplementary=True,impact_duration_ms=load['running_ns']/1e6,
            evidence='%s：独占 Running %.2f ms，调用 %d 次；历史 %d 帧中出现 %d 帧（%.1f%%）。低频仅用于优先调查，影响依据为本帧实际 Running。' %
                (name,load['running_ns']/1e6,load['calls'],total,seen,prevalence*100),
            trace_markers=markers,marker_prevalence=prevalence,
            investigation_priority=load['running_ns']*(1+log((total+1)/(seen+1)))))
    return sorted(candidates,key=lambda row:-row['investigation_priority'])[:2]
