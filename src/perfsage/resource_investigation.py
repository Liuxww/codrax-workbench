"""Measured resource changes drive bounded existing-tree investigations.

Only reliable same-frame comparisons justify differences. Missing resource
coverage is recorded, never supplied by a different trial or imputed as zero.
"""
from collections import defaultdict
from .analysis_state import fingerprint

ROUTES={'io':('frame_call_tree','frame_wakeup_tree'),
        'caller':('frame_call_tree','frame_wakeup_tree'),
        'load':('frame_call_tree','frame_wakeup_tree'),
        'priority':('frame_wakeup_tree',)}
LABELS={'io':'IO访问次数增加','caller':'Caller耗时增加','load':'高负载线程负载增加','priority':'线程优先级下降'}


def resource_hypotheses(observations, data):
    index={(r['side'],r['frame_key']):r for r in observations}
    groups=defaultdict(list); audit=[]
    for key in sorted(data['target_jank_keys']):
        t=index.get(('target',key)); match=data['matches'].get(key)
        b=index.get(('baseline',match['baseline_frame_key'])) if match else None
        for kind in ROUTES:
            if not t or not b or kind not in t['available'] or kind not in b['available']:
                audit.append(dict(frame_key=key,metric=kind,status='unknown',reason='reliable_baseline_missing' if not match else 'resource_not_collected'))
                continue
            def values(row):
                out=defaultdict(list)
                for v in row['values']:
                    if v['kind']==kind: out[v['name']].append(v['value'])
                return out
            tv,bv=values(t),values(b)
            observed=False
            incomplete=False
            for name in sorted(set(tv)|set(bv)):
                if kind=='priority':
                    # A range of priorities cannot be collapsed to one number.
                    if name not in tv or name not in bv or len(set(tv[name]))!=1 or len(set(bv[name]))!=1:
                        incomplete=True
                        audit.append(dict(frame_key=key,metric=kind,object=name,status='unknown',reason='priority_not_uniquely_comparable'))
                        continue
                    target,baseline=tv[name][0],bv[name][0]
                    delta=baseline-target
                else:
                    target,baseline=sum(tv[name]),sum(bv[name]); delta=target-baseline
                # Deterministic screening thresholds, not significance claims.
                threshold=1 if kind in ('io','priority') else max(1,abs(baseline)*.2)
                if delta < threshold: continue
                observed=True
                row=data['target_by_key'][key]
                scope={f:row.get(f) for f in ('app_name','test_scene_name','test_scene_trial_id','operation_ordinal')}
                group=fingerprint([scope,kind,name])
                groups[group].append(dict(frame_key=key,metric=kind,object=name,target=target,baseline=baseline,scope=scope))
            audit.append(dict(frame_key=key,metric=kind,
                status='observed' if observed else ('unknown' if incomplete else 'not_observed'),
                reason='paired_resource_screen'))
    hypotheses=[]
    for group,measurements in groups.items():
        first=measurements[0]; keys=sorted({m['frame_key'] for m in measurements})
        for fact_type in ROUTES[first['metric']]:
            hypotheses.append(dict(hypothesis_id=fingerprint([group,fact_type]),kind='resource_change',
                statement=first['object']+' '+LABELS[first['metric']],scope=first['scope'],
                impact_candidate_frame_keys=keys,query_frame_keys=keys,location={},
                evidence_plan={'fact_type':fact_type},resource_evidence=measurements))
    return hypotheses,audit


def inspect_unpaired_targets(reader,data,frame_keys=None):
    """Still inspect target facts when baseline pairing fails; never call them deltas."""
    results=[]
    candidates=data['target_jank_keys'] if frame_keys is None else data['target_jank_keys'] & set(frame_keys)
    keys=sorted(candidates-set(data['matches']))
    if hasattr(reader,'_query_many'):
        reader._query_many([('target',key,kind) for kind in ('frame_call_tree','frame_wakeup_tree') for key in keys],data)
    for key in keys:
        reader._trace(reader._events,'unpaired_investigation','核查未可靠配对的目标帧',
            '仅描述目标侧函数与等待事实，不声称相对基线增加。',frame_key=key,next_step='保存目标事实与停止原因')
        facts=[]
        for kind in ('frame_call_tree','frame_wakeup_tree'):
            record=reader._query('target',key,kind,data)
            features=reader._features(record) if record.get('status')=='available' else {}
            facts.append(dict(fact_type=kind,status=record.get('status'),complete=record.get('complete',False),
                features=[dict(signature=list(signature),duration_us=value[0],count=value[1]) for signature,value in features.items()]))
        results.append(dict(frame_key=key,basis='target_only',facts=facts,causal_claim=False,
            stop_reason='reliable_baseline_missing' if all(f['complete'] for f in facts) else 'target_facts_incomplete'))
    return results
