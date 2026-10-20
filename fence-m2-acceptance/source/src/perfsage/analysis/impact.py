"""Shared promotion threshold for measured supplementary mechanisms."""
import math


def conclusion_impact_ms(cause):
    """Unknown impact is not zero; never infer impact from formatted text."""
    for field, scale in (('impact_duration_ms', 1), ('impact_duration_ns', 1e6)):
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
    def lock_upper_bound(row):
        # A split lock group may lack exact Sleep attribution. Its complete
        # marker union is an upper bound, not an invented impact measurement.
        if row.get('lock_group') and row.get('trace_markers'):
            spans = []
            for marker in row['trace_markers']:
                a, b = marker.get('start_ns'), marker.get('end_ns')
                if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
                    return None
                if b > a:
                    spans.append((a, b))
            merged = []
            for a, b in sorted(spans):
                if merged and a <= merged[-1][1]:
                    merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
                else:
                    merged.append((a, b))
            return sum(b-a for a, b in merged) / 1e6
        return None
    from .decision_kernel import prioritize_impacts
    bounds = [lock_upper_bound(row) if impact is None else None for row, impact in measured]
    native = prioritize_impacts([(impact if impact is not None else -1,
                                  bound if bound is not None else -1)
                                 for (_, impact), bound in zip(measured, bounds)], False)
    if native is not None:
        return first + [dict(measured[int(position)][0], rank=index+len(first)+1)
                        for index, position in enumerate(native[1:1+int(native[0])])]
    measured = [(row, impact) for (row, impact), bound in zip(measured, bounds)
                if (impact >= 1.0 if impact is not None else bound is None or bound >= 1.0)]
    measured.sort(key=lambda pair: -(pair[1] if pair[1] is not None else -1))
    return first + [dict(row, rank=index+len(first)+1) for index, (row, _) in enumerate(measured)]


def measured_impact_order(causes, impact=None):
    """Largest measured impact first; unknown impact stays last and keeps order."""
    read = conclusion_impact_ms if impact is None else impact
    def key(cause):
        amount = read(cause)
        return -(amount if amount is not None else -1)
    return sorted(causes, key=key)


def mechanism_impact_threshold(start,end,policy=None):
    # Compatibility callers borrow the same C++ admission policy as production.
    import ctypes
    from ..interval_ops import native_library
    from .decision_kernel import _bound
    result=ctypes.c_int64()
    call=_bound(native_library(),'perfsage_conclusion_impact_threshold',
                (ctypes.c_int64,ctypes.c_int64,ctypes.POINTER(ctypes.c_int64)))
    if call(start,end,ctypes.byref(result)):
        raise ValueError('Invalid conclusion impact scope')
    return result.value
