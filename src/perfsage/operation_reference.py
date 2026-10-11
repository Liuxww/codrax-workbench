"""Bounded, lightweight target-to-baseline frame matching.

The frame branch matches all target janks independently of operation findings.
The older sampled comparison helper remains available to legacy callers only.
"""
from bisect import bisect_left
from collections import Counter, defaultdict
import logging

from .analysis_intervals import locate_frames
from .frame_match_reason import match_reason
from .diagnosis_orchestrator import _frame_key
from .interaction_alignment import InteractionFrameMatcher, scope
from .operation_investigation import representatives
from .function_change import profile, compare_profiles
from .wait_change import dependency_profile, compare_dependencies


def match_references(data, requested, candidate_limit=33):
    requested=set(requested)
    if not requested:
        data.update(matches={},alignments=[],matching_requested_keys=[])
        return dict(requested_frames=0,matched_frames=0,full_target_frames=len(data['target_frames']),
                    scored_pairs=0,unmatched_reasons={})
    matcher=InteractionFrameMatcher()
    groups={side:defaultdict(list) for side in ('target','baseline')}
    for side in groups:
        rows,_=matcher.annotate(data[side+'_frames'],data[side+'_events'])
        events=defaultdict(list)
        for event in data[side+'_events']:
            events[scope(event)].append(event)
        for row in rows:
            groups[side][scope(row)].append(row)
        for key,frames in groups[side].items():
            locations,_=locate_frames(frames,events[key])
            origin=min(r['kernel_time'] for r in frames)
            for row in frames:
                lifecycle=locations.get(_frame_key(row),{}).get('lifecycle')
                if lifecycle:
                    row['_lifecycle_anchor']=(lifecycle['kind'],lifecycle['ordinal'])
                row['_operation_offset']=row['kernel_time']-origin
    matches={}; bundles=[]; scored=0; reasons={}
    for group,targets in sorted(groups['target'].items()):
        chosen=sorted((r for r in targets if _frame_key(r) in requested),key=lambda r:r['kernel_time'])
        if not chosen:
            continue
        baselines=groups['baseline'].get(group,[])
        by_key={_frame_key(r):r for r in baselines}
        time_counts=Counter((str(r.get('process_name') or ''),r['kernel_time']) for r in baselines)
        buckets=defaultdict(list)
        def bucket(row):
            anchor=(row.get('_interaction_v2') or {}).get('anchor')
            return str(row.get('process_name') or ''),tuple(anchor) if anchor else None
        def position(row):
            return (row.get('_interaction_v2') or {}).get('offset_us',row['_operation_offset'])
        for row in baselines:
            buckets[bucket(row)].append(row)
        for key,rows in list(buckets.items()):
            rows.sort(key=lambda r:(position(r),_frame_key(r)))
            buckets[key]=(rows,[position(r) for r in rows])
        used=set(); previous_time=None; local=[]
        for target in chosen:
            tk=_frame_key(target)
            rows,times=buckets.get(bucket(target),([],[]))
            center=bisect_left(times,position(target))
            half=candidate_limit//2
            start=max(0,min(center-half,len(rows)-candidate_limit))
            candidates={_frame_key(r):r for r in rows[start:start+candidate_limit]}
            prior=by_key.get(target.get('_prior_baseline_frame_key'))
            if prior is not None and str(prior.get('process_name') or '')==str(target.get('process_name') or ''):
                candidates[_frame_key(prior)]=prior
            ranked=[]
            for bk,base in candidates.items():
                if bk in used or (previous_time is not None and base['kernel_time']<previous_time):
                    continue
                ta,ba=target.get('_interaction_v2'),base.get('_interaction_v2')
                if ta and ba and ta['anchor']!=ba['anchor']:
                    continue
                fresh=ta and ba and max(ta['offset_us'],ba['offset_us'])<=matcher.expiry_us
                lifecycle=target.get('_lifecycle_anchor') and target.get('_lifecycle_anchor')==base.get('_lifecycle_anchor')
                # Shared display state or frame-name templates are not sufficient.
                if not (fresh or lifecycle or target.get('_prior_baseline_frame_key')==bk):
                    continue
                score,why=matcher.score(target,base,1.0,{})
                scored+=1
                ranked.append((score,bk,why,base))
            ranked.sort(key=lambda r:(-r[0],r[1]))
            if not ranked or ranked[0][0]<2.5:
                reasons[tk]='no_reliable_semantic_reference'
                continue
            if len(ranked)>1 and ranked[0][0]-ranked[1][0]<.25:
                reasons[tk]='ambiguous_reference'
                continue
            score,bk,why,base=ranked[0]
            if time_counts[(str(base.get('process_name') or ''),base['kernel_time'])]>1 and target.get('_prior_baseline_frame_key')!=bk:
                reasons[tk]='ambiguous_reference'
                continue
            match=dict(target_frame_key=tk,baseline_frame_key=bk,quality='high',score=score,reasons=why)
            matches[tk]=match; local.append(match); used.add(bk); previous_time=base['kernel_time']
        bundles.append(dict(operation_key=list(group),alignment=dict(schema_version='operation_reference/1',
            target_frame_count=len(chosen),baseline_frame_count=len(baselines),matches=local,
            unmatched_target_frame_keys=[_frame_key(r) for r in chosen if _frame_key(r) not in matches],
            unmatched_baseline_frame_keys=[],algorithm=dict(name='bounded_semantic_reference',candidate_limit=candidate_limit))))
    data['matches']=matches
    data['alignments']=bundles
    data['matching_requested_keys']=sorted(requested)
    return dict(requested_frames=len(requested),matched_frames=len(matches),
        full_target_frames=len(data['target_frames']),scored_pairs=scored,unmatched_reasons=reasons)


def match_target_janks(data):
    """Frame-level matching of every target jank; never reads Trace facts.

    Operation discovery and interval comparison do not depend on these pairs.
    Baseline candidates include normal frames as well as jank frames.
    """
    requested = set(data['target_jank_keys'])
    audit = match_references(data, requested)
    baseline_janks = {_frame_key(row) for row in data.get('baseline_jank', [])}
    rows = []
    for key in sorted(requested):
        match = data['matches'].get(key)
        baseline_key = match['baseline_frame_key'] if match else None
        status = ('baseline_jank' if baseline_key in baseline_janks else 'baseline_normal') if match else 'unmatched'
        reason = None if match else audit['unmatched_reasons'].get(key, 'no_reliable_semantic_reference')
        if not match and not data['baseline_frames']:
            reason = 'baseline_frames_missing'
        rows.append(dict(target_frame_key=key, baseline_frame_key=baseline_key,
                         status=status, reason=reason, reasons=match.get('reasons', []) if match else []))
    counts = Counter(row['status'] for row in rows)
    audit.update(scope='frame', rows=rows, counts={status:counts[status] for status in
                 ('baseline_jank', 'baseline_normal', 'unmatched')},
                 target_jank_frames=len(requested), all_target_janks_attempted=len(rows)==len(requested))
    logging.getLogger('perfsage.pipeline').info(
        'stage=frame_matching event=completed completed=%d total=%d baseline_jank=%d baseline_normal=%d '
        'unmatched=%d scored_pairs=%d trace_queries=0', len(rows), len(requested), counts['baseline_jank'],
        counts['baseline_normal'], counts['unmatched'], audit['scored_pairs'])
    return audit


def frame_match_fields(match, baseline):
    """Pass the new frame branch's result to existing per-frame handlers."""
    if baseline is None:
        return dict(matched_status='未匹配', matched_trace_path_id=None, matched_function_name=None,
                    matched_function_cost=None, baseline_metrics={}, base_trace_url='',
                    match_reason={'ambiguous_reference':'存在多个相似候选，无法确认唯一基线帧',
                        'baseline_frames_missing':'基线无帧数据'}.get(match.get('reason'),
                            '未找到符合事件与操作范围的相似基线帧'))
    return dict(matched_status='基线丢帧' if match['status']=='baseline_jank' else '基线未丢帧',
        matched_trace_path_id=baseline['trace_path_id'], matched_function_name=baseline['function_name'],
        matched_function_cost=baseline.get('function_cost'),base_trace_url=baseline.get('trace_url',''),
        match_reason=match_reason(match),
        baseline_metrics={field:baseline[field] for field in ('running_time','runnable_time','sleep_time',
            'interrupt_sleep_time','io_cost','mean_supply') if baseline.get(field) is not None})


def compare_references(problems, reader, data):
    planned={}; requests=set()
    for p in problems:
        evidence=p.get('evidence',[])
        if not evidence:
            continue
        by_trial=defaultdict(list)
        for m in evidence:
            known=m.get('observed_profile') or (m.get('wait_change') or {}).get('target')
            if known and m['frame_key'] in data['target_jank_keys']:
                by_trial[scope(data['target_by_key'][m['frame_key']])].append(m['frame_key'])
        keys=[k for members in by_trial.values() for k in representatives(members,data['target_by_key'])]
        planned[p['problem_id']]=keys
        requests.update(keys)
    if not requests or not data['baseline_frames']:
        return problems,dict(requested_frames=0,matched_frames=0,full_target_frames=len(data['target_frames']),scored_pairs=0)
    audit=match_references(data,requests)
    fact_requests=set()
    for p in problems:
        for key in planned.get(p['problem_id'],[]):
            if key in data['matches']:
                fact='frame_call_tree' if p['evidence'][0]['signature'][0]=='call' else 'frame_wakeup_tree'
                fact_requests.add(('baseline',data['matches'][key]['baseline_frame_key'],fact))
    reader._query_many(sorted(fact_requests),data)
    output=[]
    for p in problems:
        keys=planned.get(p['problem_id'],[])
        pairs=[]
        for key in keys:
            match=data['matches'].get(key)
            if not match:
                continue
            signature=p['evidence'][0]['signature']; bk=match['baseline_frame_key']
            kind='frame_call_tree' if signature[0]=='call' else 'frame_wakeup_tree'
            get_profile=profile if signature[0]=='call' else dependency_profile
            target=get_profile(reader._cache.get(('target',key,kind)),signature)
            baseline=get_profile(reader._cache.get(('baseline',bk,kind)),signature)
            if target is None or baseline is None:
                continue
            comparison=compare_profiles(target,baseline) if signature[0]=='call' else compare_dependencies(target,baseline)
            pairs.append(dict(frame_key=key,baseline_frame_key=bk,**comparison))
        item=dict(p)
        if keys:
            item['reference_comparison']=dict(basis='measured_reference_samples',requested_frame_keys=keys,
                pairs=pairs,comparable_frame_count=len(pairs),extrapolated=False)
        output.append(item)
    logging.getLogger('perfsage.pipeline').info(
        'stage=reference_matching event=completed requested=%d matched=%d full_target_frames=%d scored_pairs=%d',
        audit['requested_frames'],audit['matched_frames'],audit['full_target_frames'],audit['scored_pairs'])
    return output,audit
