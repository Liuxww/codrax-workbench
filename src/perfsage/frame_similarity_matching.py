"""Composition of mathematical similarities and partial monotone assignment."""
from collections import defaultdict
import hashlib
import json

from .frame_alignment import _frame_key
from .frame_similarity import prepare, similarity, time_scale, ordered_pairs
from .frame_matching_model import fit_population, aggregate
from .frame_anchor_time import anchor_time, decay_scale, combine, paired_event_catalog
from .frame_event_segments import segment_operations
from .frame_event_sequence import attach_event_sequences, path_consistency
from .frame_position_matching import position_proposals
from .frame_semantic_events import semantic_compatible


def match_population(target,baseline,selected_keys,history):
    fields=('app_name','test_scene_name','test_scene_trial_id','operation_ordinal')
    groups=[defaultdict(list),defaultdict(list)]
    for group,rows in zip(groups,(target,baseline)):
        for r in rows:group[tuple(str(r[k]) for k in fields)].append(r)
    snapshot=hashlib.sha256(json.dumps(sorted((app,role,sorted(v.items())) for (app,role),v in history.items()),ensure_ascii=False).encode('utf-8')).hexdigest()
    output=[]
    for key in sorted(groups[0].keys() | groups[1].keys()):
        ts=sorted(groups[0][key],key=lambda r:r['kernel_time'])
        bs=sorted(groups[1][key],key=lambda r:r['kernel_time'])
        segments=segment_operations(ts,bs)
        prepared,weights=prepare(ts+bs,history)
        at,bt=prepared[:len(ts)],prepared[len(ts):]
        # Keep unilateral business/performance markers in the identity view.
        # Positional correspondence supplies an independent route when they differ.
        attach_event_sequences(at,segments['target_segments'],weights)
        attach_event_sequences(bt,segments['baseline_segments'],weights)
        # Candidate time ranges restart at each paired event, not at a distant
        # operation start. Shallow projections keep caller facts unchanged.
        for side,rows,locations in (('target',at,segments['target_segments']),('baseline',bt,segments['baseline_segments'])):
            for row,segment in zip(rows,locations):
                origin=segments['boundaries'][segment-1][side+'_us'] if segment else 0
                row['frame']=dict(row['frame'],_matching_offset_us=row['frame'].get('_operation_offset_us',0)-origin)
        sigma,basis=time_scale(at,bt,weights)
        model=fit_population(at,bt,weights,sigma)
        coefficients=model['coefficients'];minimum=model['minimum_similarity']
        tau=decay_scale(ts+bs)
        paired_events=paired_event_catalog(ts,bs)
        operation=bool(ts and bs and all(f.get('_exact_operation_population') for f in ts+bs))
        if operation:
            from .operation_frame_matching import operation_anchors,rank_candidates
            operation_events=operation_anchors(ts,bs,segments['boundaries'],paired_events)
            for row in at+bt:
                row['frame']=dict(row['frame'],_matching_has_shared_anchors=bool(operation_events))
        indices=[i for i,r in enumerate(ts) if _frame_key(r) in selected_keys]
        positions,position_evidence=position_proposals(at,bt,segments,set(indices),weights,coefficients,sigma,tau/8)
        matrix=[];temporal=[];facts=[];candidates=[]
        for i in indices:
            gate=None
            if operation:
                compatible=[segments['target_segments'][i]==segments['baseline_segments'][j] and semantic_compatible(ts[i],b) for j,b in enumerate(bs)]
                for j,b in enumerate(bs):
                    phase_a,phase_b=ts[i].get('_lifecycle_anchor'),b.get('_lifecycle_anchor')
                    if phase_a and phase_b and phase_a[0]!=phase_b[0]:compatible[j]=False
                    input_a,input_b=ts[i].get('_interaction_v2'),b.get('_interaction_v2')
                    if input_a and input_b and input_a['anchor']!=input_b['anchor'] and 'gesture' not in (input_a['anchor'][0],input_b['anchor'][0]):
                        compatible[j]=False
                gate,_=rank_candidates(ts[i],bs,[None]*len(bs),[True]*len(bs),compatible,sigma,operation_events)
            row=[similarity(at[i],b,weights,sigma) if (gate[j][1] if gate is not None else
                segments['target_segments'][i]==segments['baseline_segments'][j] and semantic_compatible(ts[i],bs[j])) else None for j,b in enumerate(bt)]
            calibrated=[]
            for j,v in enumerate(row):
                if v is None:calibrated.append(None);continue
                identity=aggregate(v[2],coefficients)
                timing=anchor_time(ts[i],bs[j],sigma,tau,paired_events)
                score=combine(identity,timing)
                # Positive context only; never admits a candidate on its own or
                # rejects a frame containing newly introduced animation logic.
                if identity > 0 and v[2].get('animation_context') is not None:
                    score += .05 * (1.-score) * v[2]['animation_context']
                components=dict(v[2],identity_score=identity,anchor_time_similarity=timing['similarity'],anchor_time_confidence=timing['confidence'])
                segment=segments['target_segments'][i]
                path=v[2].get('event_sequence') if segment else None
                coverage=min(at[i]['event_sequence_coverage'],bt[j]['event_sequence_coverage'])
                score,confidence=path_consistency(score,path,coverage)
                components['event_path_confidence']=confidence
                reasons=['行为身份 %.3f；时间及事件链融合 %.3f（非准确率）'%(identity,score)]+v[1][1:]
                if timing['anchor']:
                    reasons.append('时间参照 %s：目标距事件 %.2f ms，基线 %.2f ms，衰减置信度 %.3f'%(timing['anchor'],timing['target_distance_us']/1000,timing['baseline_distance_us']/1000,timing['confidence']))
                if 'event_sequence' in components:
                    reasons.append('事件后前序行为加权LCS %.3f；序列约束权重 %.3f，允许短帧增删，不按事件后第几帧硬配'%(components['event_sequence'],confidence))
                calibrated.append((score,reasons,components))
            row=calibrated
            position=positions.get(i)
            if position is not None and semantic_compatible(ts[i],bs[position]):
                existing=row[position]
                evidence=position_evidence[i]
                position_reason={'near_paired_event':'紧邻双侧可信事件且事件时间偏移接近、候选明确',
                    'first_main_frame':'对应同一输入／resume事件后的首个主线程帧（非送显判定）',
                    'first_drawing_frame':'对应同一输入／resume事件后的首个有绘制证据帧（非送显判定）'}.get(evidence['basis'],'前后独特行为帧夹定位置对应')
                reasons=(list(existing[1]) if existing else [])+[position_reason+'；允许当前帧新增逻辑，不要求帧内相似']
                components=dict(existing[2]) if existing else dict(identity_score=0.,time=0.)
                components['position_correspondence']=1.
                row[position]=(max(.45,existing[0]) if existing else .45,reasons,components)
            native_admission=None
            if operation:
                admission=[bool(v and (v[2]['identity_score']>=minimum or v[2].get('position_correspondence'))) for v in row]
                decisions,anchor_names=rank_candidates(ts[i],bs,row,admission,compatible,sigma,operation_events)
                native_admission=[bool(value[1]) for value in decisions]
                for j,value in enumerate(decisions):
                    if row[j] is None and not native_admission[j]:continue
                    existing=row[j];components=dict(existing[2]) if existing else dict(identity_score=0.,time=0.)
                    components.update(operation_anchor_similarity=value[3],duration_similarity=value[2],baseline_risk_prior=value[4])
                    reasons=(list(existing[1]) if existing else [])+[
                        '同用例、执行和操作内跨 Trace 汇总；前后锚点：'+('、'.join(anchor_names) or '未提供'),
                        '帧长相似度 %.3f；基线丢帧／较长帧仅作辅助，不能单独建立对应关系'%value[2]]
                    row[j]=(value[0],reasons,components)
            ranked=sorted(((v[0],j,v) for j,v in enumerate(row) if v is not None),key=lambda v:(-v[0],-v[2][2].get('time',0),v[1]))
            segment=segments['target_segments'][i]
            boundary=segments['boundaries'][segment-1] if segment else None
            candidates.append(dict(target_frame_key=_frame_key(ts[i]),event_segment=segment,segment_anchor=boundary['name'] if boundary else None,candidates=[dict(score=round(s,4),baseline_frame_key=_frame_key(bs[j]),reasons=v[1],components=v[2]) for s,j,v in ranked[:5]]))
            # Identical non-rendering candidates have no distinguishing evidence.
            ambiguous=len(ranked)>1 and ranked[0][0]-ranked[1][0]<1e-8 and abs(ranked[0][2][2].get('time',0)-ranked[1][2][2].get('time',0))<1e-8 and not ts[i].get('_render_behavior_profile')
            matrix.append([v[0] if v and ((not ambiguous and native_admission[j]) if native_admission is not None else
                ((not ambiguous and v[2]['identity_score']>=minimum) or v[2].get('position_correspondence'))) else None for j,v in enumerate(row)]);facts.append(row)
            temporal.append([v[2].get('time',0) if v else 0 for v in row])
        matches=[]
        for k,j in ordered_pairs(matrix,0,temporal):
            i=indices[k];value=facts[k][j]
            alternatives=[_frame_key(bs[c]) for c,v in enumerate(facts[k]) if v and abs(v[0]-value[0])<=.03 and (bs[c].get('_render_behavior_profile') or bs[c].get('_frame_platform')=='harmony')]
            reasons=list(value[1])
            segment=segments['target_segments'][i]
            if segment:reasons.append('同一事件时间片：'+segments['boundaries'][segment-1]['name'])
            if len(alternatives)>1:reasons.append('存在近似绘制候选，不声称唯一对应帧')
            quality='low' if model['diagnostics']['background_count']>=64 and not model['diagnostics']['separable'] else 'medium'
            match=dict(target_index=i,baseline_index=j,target_frame_key=_frame_key(ts[i]),baseline_frame_key=_frame_key(bs[j]),score=round(value[0],4),quality=quality,reasons=reasons,similarity_components=value[2],event_segment=segment)
            from .frame_pair_difference import paired_difference
            match['pair_difference']=paired_difference(ts[i],bs[j])
            match['match_basis']='position_and_behavior' if value[2].get('position_correspondence') and value[2]['identity_score']>=minimum else ('position' if value[2].get('position_correspondence') else 'behavior')
            if operation and value[2]['identity_score']<minimum and not value[2].get('position_correspondence'):
                match['match_basis']='operation_anchors'
            if i in position_evidence:match['position_evidence']=position_evidence[i]
            if i in positions and positions[i]!=j:
                match['position_conflict_baseline_frame_key']=_frame_key(bs[positions[i]])
                match['quality']='low'
                match['reasons'].append('位置路径与行为路径存在分歧，保留候选供核对，不声称唯一对应')
            match['event_sequence_evidence']=dict(target_frames=at[i]['event_sequence_frames'],baseline_frames=bt[j]['event_sequence_frames'],
                target_truncated=at[i]['event_sequence_truncated'],baseline_truncated=bt[j]['event_sequence_truncated'],
                target_coverage=at[i]['event_sequence_coverage'],baseline_coverage=bt[j]['event_sequence_coverage'])
            if len(alternatives)>1:match['equivalent_baseline_frame_keys']=alternatives
            if segment:
                match['event_anchor']=dict(segments['boundaries'][segment-1])
            from .frame_match_reason import match_reason
            match['reason_summary']=match_reason(match)
            matches.append(match)
        used={m['target_frame_key'] for m in matches}
        unmatched=[]
        for k,i in enumerate(indices):
            if _frame_key(ts[i]) in used:continue
            ranked=candidates[k]['candidates']
            reason=('baseline_population_empty' if not bs else 'no_compatible_candidates' if not ranked else
                    'order_or_candidate_ambiguity' if any(v is not None for v in matrix[k]) else
                    'insufficient_identity_or_position_evidence')
            unmatched.append(dict(target_frame_key=_frame_key(ts[i]),reason=reason,
                candidates=ranked[:3],position_evidence=position_evidence.get(i),
                statement='未确认帧级对应关系，不代表目标新增逻辑不存在；保留候选及操作级差异'))
        model['diagnostics']['weighted_marker_count']=sum(v>0 for v in weights.values())
        model['diagnostics']['unilateral_markers_policy']='retained_for_identity_and_difference'
        model['diagnostics']['positional_proposal_count']=len(positions)
        model['diagnostics']['event_sequence_policy']='weighted_LCS_after_boundary_max32_frames_64_tokens'
        model['diagnostics']['time_policy']='fixed_target_anchor_gaussian_decay_ranking_identity_gate'
        output.append(dict(operation_key=list(key),alignment=dict(matches=matches,candidates=candidates,target_frame_count=len(ts),baseline_frame_count=len(bs),unmatched_target_frame_keys=[_frame_key(ts[i]) for i in indices if _frame_key(ts[i]) not in used],unmatched_evidence=unmatched,algorithm=dict(name='dual_route_frame_correspondence/2',event_segments=segments,marker_history_snapshot=snapshot,time_sigma_us=sigma,time_scale_basis=basis,time_decay_us=tau,maximum_anchor_time_weight=.2,minimum_similarity=minimum,component_weights=coefficients,population_model=model['diagnostics']))))
    return output
