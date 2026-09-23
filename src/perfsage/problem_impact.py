"""Problem membership and ideal threshold-crossing benefit, not measured benefit."""
import math


def _number(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value >= 0


def restrict_to_target_janks(problems, jank_keys, frame_durations=None):
    """Impact is affected target janks; normal frames remain comparison evidence."""
    jank_keys=set(jank_keys)
    output=[]
    for problem in problems:
        impact=problem.get('impact',{})
        if 'affected_frame_keys' not in impact:
            # A legacy aggregate count cannot establish jank membership.
            output.append(dict(problem,impact=dict(impact,affected_frames=None,
                expected_benefit_frames=None)) if impact.get('affected_frames') is not None else problem)
            continue
        members=sorted(set(impact['affected_frame_keys']) & jank_keys)
        member_set=set(members)
        unknown=sorted(member_set & set(impact.get('unestimated_frame_keys',members)))
        solved=sorted(member_set & set(impact.get('benefit_frame_keys',[])))
        known=len(members)-len(unknown)
        updated=dict(impact,affected_frame_keys=members,affected_frames=len(members),
            benefit_frame_keys=solved,expected_benefit_frames=len(solved) if known else None,
            estimated_frame_count=known,unestimated_frame_count=len(unknown),unestimated_frame_keys=unknown,
            estimate_status='unavailable' if not known else 'partial' if unknown else 'complete')
        item=dict(problem,impact=updated,affected_jank_frames=len(members))
        normal=set(impact['affected_frame_keys'])-jank_keys
        durations=frame_durations or {}
        measured=[k for k in sorted(normal) if _number(durations.get(k))]
        if measured and len(measured)==len(normal):
            item['non_jank_effect']=dict(frame_count=len(measured),frame_keys=measured,
                mean_duration_ms=sum(durations[k] for k in measured)/len(measured))
        output.append(item)
    return output


def estimate_impact(members, measurements, mode='difference', threshold_ms=100):
    """measurements is engine-owned data, not an additional upstream frame contract.

    target_ms/baseline_ms must represent critical-path contribution, not CPU sum.
    confirmed_contribution must be explicitly True. Missing facts stay unknown.
    """
    if mode not in {'difference', 'optimization'} or not _number(threshold_ms) or threshold_ms <= 0:
        raise ValueError('invalid benefit mode or threshold')
    members = sorted(set(members))
    by_key = {}
    for row in measurements:
        key = row['frame_key']
        if key in by_key:
            raise ValueError('duplicate frame contribution; resolve overlapping evidence first')
        by_key[key] = row
    solved, known, unknown = [], [], []
    for key in members:
        row = by_key.get(key, {})
        duration, target, baseline = row.get('duration_ms'), row.get('target_ms'), row.get('baseline_ms')
        valid = row.get('confirmed_contribution') is True and _number(duration) and _number(target)
        valid = valid and (mode == 'optimization' or _number(baseline))
        if not valid or target > duration:
            unknown.append(key)
            continue
        saving = target if mode == 'optimization' else max(0, target - baseline)
        known.append(key)
        if duration > threshold_ms and duration - saving <= threshold_ms:
            solved.append(key)
    return dict(affected_frames=len(members), affected_frame_keys=members,
        expected_benefit_frames=len(solved) if known else None,
        benefit_frame_keys=solved, estimated_frame_count=len(known),
        unestimated_frame_count=len(unknown), unestimated_frame_keys=unknown,
        estimate_status='unavailable' if not known else 'partial' if unknown else 'complete',
        threshold_ms=threshold_ms, assumption='ideal_complete_removal', mode=mode)
