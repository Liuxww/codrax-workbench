"""Bounded projection of existing analysis facts for specialist review."""
import json


def _compact(value, depth=0):
    if depth>5:return '[深层证据省略]'
    if isinstance(value,str):return value[:600]
    if isinstance(value,dict):return {str(k):_compact(v,depth+1) for k,v in list(value.items())[:20]}
    if isinstance(value,(list,tuple)):return [_compact(v,depth+1) for v in value[:6]]
    if value is None or isinstance(value,(bool,int,float)):return value
    return str(value)[:200]


def analysis_context(finding, limit=14000):
    """Keep first hypothesis/order; missing facts are not zero observations."""
    result=finding.get('result') or {}
    context=dict(schema='perfsage-preanalysis/1',analysis_depth=finding.get('analysis_depth'),
                 states_ns=_compact(result.get('states_ns')),
                 unknown_ns=result.get('unknown_ns'),
                 evidence_coverage=_compact(result.get('evidence_coverage')),
                 omitted={},interpretation='前置分析是有界抽样，不是完整Trace或最终结论；嵌套列表最多6项、文本最多600字符，缺失不等于零。')
    sections={
        'hypotheses':finding.get('hypotheses') or [],
        'validation_hypotheses':finding.get('validation_hypotheses') or [],
        'functions':result.get('functions') or [],
        'resource_context':[result.get('resource_context')] if result.get('resource_context') else [],
        'evidence_refs':finding.get('evidence_refs') or [],
    }
    for key,rows in sections.items():
        context[key]=[]
        for row in rows[:12]:
            compact=_compact(row)
            if len(json.dumps(compact,ensure_ascii=False))>3500 and isinstance(row,dict):
                compact={k:_compact(row[k]) for k in ('id','name','start_ns','end_ns','parent_id',
                    'states_ns','mechanism','status','reason','function','state','impact_ms','impact_ns',
                    'candidate_impact_ns','thread_id','blocker_thread_id') if k in row}
                compact['detail_omitted']=True
            context[key].append(compact)
            if len(json.dumps(context,ensure_ascii=False))>limit-512:
                context[key].pop();break
        context['omitted'][key]=len(rows)-len(context[key])
    return context
