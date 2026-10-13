"""GC waits and collection work on the observed critical thread or dependency."""
import re

from ..trace_markers import is_non_stack_marker
from .network import _union, _intersections

ART_SOURCE='https://android.googlesource.com/platform/art/+/962cd7adf3d9d2a1dedf0318056a29e9390f1c38/runtime/gc/heap.cc'
GC_COMPLETION_WAIT=re.compile(r'^(?:GC:\s*Wait For Completion(?:\s+\w+)*|(?:art::gc::Heap::)?WaitForGcToComplete(?:Locked)?|WaitForGC)(?:$|[ (])',re.I)
GC_COLLECTION=re.compile(r'^(?:(?:Alloc|Background|Explicit|NativeAlloc|CollectorTransition)\s+)?(?:young\s+)?(?:concurrent copying|concurrent mark sweep|mark sweep|semi-space|mark compact)\s+GC$',re.I)
GC_PHASE=re.compile(r'^(?:ProcessMarkStack|CopyingPhase|ScanImmuneSpaces|VisitConcurrentRoots|ClearFromSpace|SweepArray|ProcessReferences|Suspending mutator threads|Mutator threads suspended(?: for ScopedPause)?|Resuming mutator threads)$')


def needs_gc_intervals(name):
    return bool(GC_COMPLETION_WAIT.search(str(name or '')) or GC_COLLECTION.search(str(name or '')))


def _functions(result,pattern,start,end,tid=None):
    return [function for function in result.get('functions') or []
            if not is_non_stack_marker(function) and function.get('complete') is not False
            and function.get('marker_complete') is not False and pattern.search(str(function.get('name') or ''))
            and (tid is None or function.get('thread_id') is None or str(function['thread_id'])==str(tid))
            and min(end,int(function.get('end_ns') or 0))>max(start,int(function.get('start_ns') or 0))]


def _markers(functions,tid,start,end):
    return [dict(thread_id=tid,name=function['name'],start_ns=max(start,function['start_ns']),
                 end_ns=min(end,function['end_ns'])) for function in functions[:16]]


def gc_explanations(finding):
    from .mechanism_kernel import analyze
    native=analyze(finding,finding.get('result') or {},component='gc')
    return native if native is not None else _gc_explanations_oracle(finding)


def _gc_explanations_oracle(finding):
    result=finding.get('result') or {};start=finding['start_ns'];end=finding['end_ns'];tid=finding.get('thread_id')
    waits=_functions(result,GC_COMPLETION_WAIT,start,end,tid);spans=[];diagnostics=[]
    segments=(result.get('sleep_investigation') or {}).get('segments') or []
    for function in waits:
        bounds=[(max(start,function['start_ns']),min(end,function['end_ns']))]
        exact=(function.get('state_intervals_ns') or {}).get('sleep') or []
        if not exact:
            exact=[(segment['start_ns'],segment['end_ns']) for segment in segments
                   if segment.get('blocked_function')==function['name']]
        measured=_intersections(bounds,exact)
        spans.extend(measured)
        if not measured:
            diagnostics.append(dict(reason='gc_wait_scheduler_evidence_missing',function=function['name'],
                                    explanation='GC完成等待打点缺少对应的Sleep区间，不能把整段调用时长当作GC等待'))
    spans=_union(spans);causes=[]
    if spans:
        duration=sum(b-a for a,b in spans);markers=_markers(waits,tid,start,end);workers=[]
        blockers=result.get('causal_dependency_functions')
        if blockers is None:
            top=(result.get('sleep_investigation') or {}).get('top_blocker') or {}
            blockers=[dict(top,functions=(top.get('result') or {}).get('functions') or [])] if top else []
        for blocker in blockers:
            if int(blocker.get('contribution_ns') or 0)<=0:continue
            functions=blocker.get('functions') or []
            collections=_functions(dict(functions=functions),GC_COLLECTION,start,end,blocker['thread_id'])
            collections=[function for function in collections if _intersections(spans,[(function['start_ns'],function['end_ns'])])]
            if not collections:continue
            phases=_functions(dict(functions=functions),GC_PHASE,start,end,blocker['thread_id'])
            phases=[function for function in phases if any(
                collection['start_ns']<=function['start_ns']<function['end_ns']<=collection['end_ns'] for collection in collections)]
            phases=sorted(phases,key=lambda f:-int((f.get('states_ns') or {}).get('running') or 0))[:3]
            workers.append(dict(thread_id=blocker['thread_id'],collection=collections[0]['name'],
                contribution_ns=min(duration,int(blocker['contribution_ns'])),
                phases=[dict(name=f['name'],running_ns=int((f.get('states_ns') or {}).get('running') or 0),
                             duration_basis='inclusive_running_not_additive') for f in phases]))
            markers.extend(_markers(collections+phases,blocker['thread_id'],start,end))
        evidence='关键线程等待GC完成；Sleep %.2f ms；%d 次等待；等待时长不等于全局Stop-The-World停顿' % (duration/1e6,len(waits))
        for worker in workers:
            evidence+='；关联GC执行线程 TID %s：%s，阻塞贡献 %.2f ms' % (worker['thread_id'],worker['collection'],worker['contribution_ns']/1e6)
        causes.append(dict(root_cause='等待GC完成',root_cause_id='gc_completion_wait',source='deterministic_explanation',
            supplementary=True,thread_id=tid,impact_duration_ms=duration/1e6,evidence=evidence,
            source_url=ART_SOURCE,trace_markers=markers,investigation_detail=dict(
                intervals=[dict(start_ns=a,end_ns=b) for a,b in spans],gc_workers=workers)))
    collections=_functions(result,GC_COLLECTION,start,end,tid)
    cached_running=[(row['start_ns'],row['end_ns']) for row in
                    (result.get('resource_context') or {}).get('target_running_intervals') or []]
    running=_union([(a,b) for f in collections for a,b in _intersections(
        [(max(start,f['start_ns']),min(end,f['end_ns']))],
        (f.get('state_intervals_ns') or {}).get('running') or cached_running)])
    if collections and not running and not spans:
        diagnostics.append(dict(reason='gc_execution_scheduler_evidence_missing',
            explanation='GC回收打点缺少对应的Running区间，保留事实，不把整段回收时长当作执行或全局停顿'))
    if running and not spans:
        duration=sum(b-a for a,b in running)
        causes.append(dict(root_cause='GC执行耗时',root_cause_id='gc_execution',source='deterministic_explanation',
            supplementary=True,thread_id=tid,impact_duration_ms=duration/1e6,
            evidence='关键线程执行GC；Running %.2f ms；并发回收时长不等于全局停顿' % (duration/1e6),
            source_url=ART_SOURCE,trace_markers=_markers(collections,tid,start,end),
            investigation_detail=dict(intervals=[dict(start_ns=a,end_ns=b) for a,b in running])))
    return causes,diagnostics
