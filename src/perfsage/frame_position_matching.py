"""Independent positional correspondence from two distinctive context frames.

The endpoint's internal behavior is deliberately not used by this route.
Thresholds are conservative explicit priors, not calibrated probabilities.
"""
from .frame_similarity import cosine
from .frame_matching_model import aggregate
from .frame_semantic_events import semantic_compatible


def position_proposals(target, baseline, segments, selected, weights, coefficients, sigma, cadence):
    cache={}
    times=[r['frame'].get('_operation_offset_us',0) for r in baseline]
    def context_score(a,b):
        af,bf=a['frame'],b['frame']
        if not semantic_compatible(af,bf):return None
        if abs(af.get('_matching_offset_us',af.get('_operation_offset_us',0))-bf.get('_matching_offset_us',bf.get('_operation_offset_us',0)))>max(300000,3*sigma):return None
        av,bv=af.get('_lifecycle_anchor'),bf.get('_lifecycle_anchor')
        if av and bv and av[0]!=bv[0]:return None
        features={}
        for name in ('main','render','main_context','render_context'):
            value=cosine(a['vectors'][name],b['vectors'][name])
            if value is not None:features[name]=value
        return aggregate(features,coefficients) if features else None
    def context_anchor(index):
        if index in cache:return cache[index]
        ranked=[]
        for j,b in enumerate(baseline):
            if segments['target_segments'][index]!=segments['baseline_segments'][j]:continue
            score=context_score(target[index],b)
            if score is not None:ranked.append((score,j))
        ranked.sort(reverse=True)
        value=ranked[0][1] if ranked and ranked[0][0]>=.8 and (len(ranked)==1 or ranked[0][0]-ranked[1][0]>=.08) else None
        if value is not None:
            # A repeated target-side context is not a unique correspondence.
            for k,a in enumerate(target):
                if k==index or segments['target_segments'][k]!=segments['baseline_segments'][value]:continue
                score=context_score(a,baseline[value])
                if score is not None and score>ranked[0][0]-.08:
                    value=None;break
        cache[index]=value
        return value
    proposals={};diagnostics={}
    for index in selected:
        segment=segments['target_segments'][index]
        if segment:
            boundary=segments['boundaries'][segment-1]
            identity=boundary.get('event_identity',())
            semantic=boundary.get('semantic_confirmed') and (boundary.get('event_kind')=='input' or (boundary.get('event_kind')=='lifecycle' and identity and identity[0]=='resume'))
            if semantic:
                # Semantic role, not the duration or internal marker overlap.
                # Main-frame and drawing-frame roles are distinct evidence.
                drawing=lambda r:bool(r['frame'].get('_render_behavior_profile')) or any(n in (r['frame'].get('_behavior_profile') or {}) for n in ('draw','layout','measure','traversal','RV OnLayout'))
                for role,predicate in (('first_main_frame',lambda r:True),('first_drawing_frame',drawing)):
                    ta=next((k for k,r in enumerate(target) if segments['target_segments'][k]==segment and predicate(r)),None)
                    bj=next((j for j,r in enumerate(baseline) if segments['baseline_segments'][j]==segment and predicate(r)),None)
                    if ta==index and bj is not None:
                        if sum(segments['target_segments'][k]==segment and predicate(r) and r['frame']['_operation_offset_us']==target[ta]['frame']['_operation_offset_us'] for k,r in enumerate(target))!=1:continue
                        if sum(segments['baseline_segments'][j]==segment and predicate(r) and r['frame']['_operation_offset_us']==times[bj] for j,r in enumerate(baseline))!=1:continue
                        proposals[index]=bj
                        diagnostics[index]=dict(basis=role,event=boundary['name'],target_distance_us=target[index]['frame']['_operation_offset_us']-boundary['target_us'],
                            baseline_distance_us=times[bj]-boundary['baseline_us'],candidate_baseline_indices=[bj])
                        break
                if index in proposals:continue
            distance=target[index]['frame']['_operation_offset_us']-boundary['target_us']
            reliable=boundary['basis']=='paired_event_neighbourhood' or boundary.get('semantic_confirmed')
            if reliable and 0<=distance<=cadence:
                near=sorted((abs((time-boundary['baseline_us'])-distance),j) for j,time in enumerate(times)
                            if segments['baseline_segments'][j]==segment and 0<=time-boundary['baseline_us']<=cadence)
                if near and near[0][0]<=cadence/4 and (len(near)==1 or near[1][0]-near[0][0]>=cadence/2):
                    proposals[index]=near[0][1]
                    diagnostics[index]=dict(basis='near_paired_event',event=boundary['name'],target_distance_us=distance,
                        baseline_distance_us=times[near[0][1]]-boundary['baseline_us'],candidate_baseline_indices=[j for _,j in near[:3]])
                    continue
        before=after=None
        for direction in (-1,1):
            found=None
            for distance in range(1,33):
                k=index+direction*distance
                if not 0<=k<len(target) or segments['target_segments'][k]!=segment:break
                if k in selected:continue
                j=context_anchor(k)
                if j is not None:found=(k,j);break
            if direction<0:before=found
            else:after=found
        if not before or not after or before[1]>=after[1]:continue
        left,right=before[0],after[0]
        a=target[left]['frame']['_operation_offset_us'];z=target[right]['frame']['_operation_offset_us']
        if z<=a:continue
        fraction=(target[index]['frame']['_operation_offset_us']-a)/(z-a)
        predicted=times[before[1]]+fraction*(times[after[1]]-times[before[1]])
        candidates=sorted((abs(times[j]-predicted),j) for j in range(before[1]+1,after[1])
                          if segments['baseline_segments'][j]==segment)
        if not candidates:continue
        diagnostics[index]=dict(basis='bracketed_distinctive_frames',before_target=left,before_baseline=before[1],after_target=right,
            after_baseline=after[1],predicted_baseline_us=predicted,candidate_baseline_indices=[j for _,j in candidates[:3]])
        if candidates[0][0]<=cadence/2 and (len(candidates)==1 or candidates[1][0]-candidates[0][0]>=cadence/2):
            proposals[index]=candidates[0][1]
    return proposals,diagnostics
