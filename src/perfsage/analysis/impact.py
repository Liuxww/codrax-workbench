"""Shared promotion threshold for measured supplementary mechanisms."""
import math


def conclusion_impact_ms(cause):
    """Unknown impact is not zero; never infer impact from formatted text."""
    for field, scale in (('impact_duration_ms', 1), ('impact_duration_ns', 1e6),
                         ('candidate_impact_ns', 1e6)):
        value = cause.get(field)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            return max(0, value / scale)
    return None


def prioritize_conclusions(causes, *, preserve_primary=True):
    """Keep the fixed primary, omit sub-ms extras, stably sort the remainder."""
    rows = list(causes)
    first = rows[:1] if preserve_primary else []
    others = rows[len(first):]
    measured = [(row, conclusion_impact_ms(row)) for row in others]
    def significant(row, impact):
        if impact is not None:
            return impact >= 1.0
        # A split lock group may lack exact Sleep attribution. Its complete
        # marker union is an upper bound, not an invented impact measurement.
        if row.get('lock_group') and row.get('trace_markers'):
            spans = []
            for marker in row['trace_markers']:
                a, b = marker.get('start_ns'), marker.get('end_ns')
                if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
                    return True
                if b > a:
                    spans.append((a, b))
            merged = []
            for a, b in sorted(spans):
                if merged and a <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
                else:
                    merged.append((a, b))
            return sum(b-a for a, b in merged) >= 1e6
        return True
    measured = [(row, impact) for row, impact in measured if significant(row, impact)]
    measured.sort(key=lambda pair: -(pair[1] if pair[1] is not None else -1))
    return first + [dict(row, rank=index+len(first)+1) for index, (row, _) in enumerate(measured)]


def mechanism_impact_threshold(start,end,policy=None):
    policy=policy or {}
    return max(1,int(float(policy.get('mechanism_min_impact_ms',1))*1e6),
               int(max(0,end-start)*float(policy.get('mechanism_min_impact_ratio',.10))))
