"""Project explicit radar page identities; never infer pages from call names."""
from collections import defaultdict
import math


def page_distribution(metrics, findings):
    rows=metrics if metrics else findings
    inferred={row.get('metric_id'):row.get('scope') or {} for row in findings
              if row.get('metric_id')}
    totals=defaultdict(lambda:[0,0]);seen=set()
    for row in rows:
        if row.get('metric_kind')!='jank' or row.get('side') not in ('target','baseline'):
            continue
        scope=dict(inferred.get(row.get('metric_id')) or {}, **(row.get('scope') or {}))
        page=scope.get('page_name')
        if not isinstance(page,str) or not page.strip():continue
        count=row.get('count',1)
        if isinstance(count,bool) or not isinstance(count,(int,float)) or not math.isfinite(count) or count<=0:
            continue
        identity=row.get('metric_id') or row.get('observation_id')
        key=(row['side'],identity)
        if identity is not None and key in seen:continue
        if identity is not None:seen.add(key)
        app=next((str(scope[name]) for name in ('application','app','app_name') if scope.get(name)), '')
        totals[(app,page.strip())][0 if row['side']=='target' else 1]+=count
    return [dict(app_name=app,page_name=page,target_count=counts[0],baseline_count=counts[1])
            for (app,page),counts in sorted(totals.items(),key=lambda item:(-item[1][0],-item[1][1],item[0]))]
