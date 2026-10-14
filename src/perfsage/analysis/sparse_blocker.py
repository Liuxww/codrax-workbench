"""Scheduler-supported thread explanation when attributed call evidence is sparse."""
from hashlib import sha256

from ..frame_behavior_context import COMMON
from ..trace_markers import is_non_stack_marker
from .rules import exclusive_function_load, normalize_thread_name, _observe_running_supply


def _intervals(top):
    spans=[]
    for row in top.get('intervals') or []:
        a,b=(row['start_ns'],row['end_ns']) if isinstance(row,dict) else row[:2]
        if b>a:spans.append((int(a),int(b)))
    return spans


def _markers(rows,tid,spans):
    markers=[]
    for row in rows:
        bounds=spans or [(row['start_ns'],row['end_ns'])]
        for a,b in bounds:
            left,right=max(a,row['start_ns']),min(b,row['end_ns'])
            if right>left:
                marker=dict(thread_id=tid,name=row['name'],start_ns=left,end_ns=right)
                if marker not in markers:markers.append(marker)
    return markers[:16]


def sparse_blocker_explanations(finding,policy=None):
    """Append measured execution, without deciding the missing function root."""
    policy=policy or {};constraints=finding.get('constraints') or {}
    if 'function_load' in (constraints.get('exclude_mechanisms') or []):return []
    allowed=constraints.get('allowed_thread_ids')
    if allowed is not None and finding.get('thread_id') not in {int(tid) for tid in allowed}:return []
    result=finding.get('result') or {};causes=[];visited={finding.get('thread_id')}
    hypotheses=finding.get('hypotheses') or []
    detail=(hypotheses[0].get('sleep_detail') or {}) if hypotheses else {}
    nested=detail.get('root_cause')
    maximum=max(0,min(8,int(policy.get('explanation_max_depth',3))))
    from .explanations import FUNCTION_RULES
    for _ in range(maximum):
        top=(result.get('sleep_investigation') or {}).get('top_blocker') or {}
        tid=top.get('thread_id');facts=top.get('result') or {}
        if tid is None or tid in visited or not facts:break
        if detail and detail.get('blocker_thread_id')!=tid:nested=None
        visited.add(tid)
        contribution=int(top.get('contribution_ns') or 0)
        states=facts.get('states_ns') or {};running=int(states.get('running') or 0)
        known=sum(int(states.get(state) or 0) for state in ('running','runnable','sleep','d','io'))
        if contribution>0:
            functions=[dict(row,complete=False) if row.get('marker_complete') is False else row
                       for row in facts.get('functions') or [] if not is_non_stack_marker(row)
                       and str(row.get('thread_id',tid))==str(tid)]
            loads=exclusive_function_load(functions,(facts.get('resource_context') or {}).get('target_running_intervals'))
            covered=min(running,sum(row['running_ns'] for row in loads))
            supply=_observe_running_supply(dict(start_ns=0,end_ns=contribution,supply_judgment_scope='sleep_blocker'),
                states,int(facts.get('unknown_ns') or 0),facts.get('resource_context') or {},policy)
            interrupt_ns=sum((facts.get('resource_context') or {}).get('interrupt_totals_ns',{}).values())
            minimum=max(1,int(float(policy.get('explanation_min_duration_ms',1))*1e6))
            ranks={name:rank for rank,name in enumerate(sorted(load['name'] for load in loads))}
            native_clue=(nested or {}).get('running_clue') or {}
            rows=[(int(any(pattern.search(load['name']) for _,_,pattern,_,_ in FUNCTION_RULES) or
                       native_clue.get('marker')==load['name']),load['running_ns'],load['calls'],ranks[load['name']],
                   int(not COMMON.match(load['name']))) for load in loads]
            from .supplementary_decision import select_sparse_blocker
            promoted,position=select_sparse_blocker(rows,contribution,running,known,int(facts.get('unknown_ns') or 0),
                interrupt_ns,minimum,supply['status']=='insufficient',(nested or {}).get('status')=='supported',
                (facts.get('thread_identity') or {}).get('status')!='multiple_incarnations')
            if promoted:
                selected=loads[position] if position>=0 else None
                name=normalize_thread_name(top.get('thread_name')) or '阻塞线程'
                evidence=('阻塞责任区间内 %s 的 Running %.2f ms，占阻塞贡献区间 %.1f%%；'
                    '调用点位覆盖 Running %.2f%%，线程执行占用已确认，未打点区间的具体函数仍待确认。') % (
                        name,running/1e6,running/contribution*100,covered/running*100)
                spans=_intervals(top);markers=[];clue=None
                if selected:
                    rows=[row for row in functions if row.get('name')==selected['name'] and row.get('complete')
                          and row.get('scheduler_coverage_complete',row.get('complete'))]
                    markers=_markers(rows,tid,spans)
                    clue=dict(function=selected['name'],calls=selected['calls'],running_ns=selected['running_ns'],
                              causal_claim=False,unmarked_running_attributed=False)
                    evidence+='；已有点位中 %s 调用 %s 次，独占 Running %.3f ms，仅解释这部分已观测执行。' % (
                        selected['name'],selected['calls'],selected['running_ns']/1e6)
                markers.extend(dict(thread_id=tid,name='Running',marker_type='state',start_ns=a,end_ns=b)
                               for a,b in spans[:16])
                key=sha256(str(tid).encode('utf8')).hexdigest()[:12]
                causes.append(dict(root_cause=name+'高负载',root_cause_id='sparse_blocker_running_'+key,
                    source='trace_mechanism',supplementary=True,thread_id=tid,
                    explanation_of_primary='attributed_blocking_wait',impact_duration_ms=min(running,contribution)/1e6,
                    evidence=evidence,trace_markers=markers,sparse_function_clue=clue,
                    investigation_parent=dict(family='wakeup_dependency',worker_tid=tid),
                    investigation_detail=dict(scope='attributed_blocking_intervals',contribution_ns=contribution,
                        running_ns=running,function_covered_running_ns=covered,function_coverage_ratio=covered/running,
                        intervals=[dict(start_ns=a,end_ns=b) for a,b in spans],
                        specific_function_root_confirmed=False)))
        result=facts
        detail=(nested or {}).get('sleep_detail') or {}
        nested=detail.get('root_cause')
    return causes
