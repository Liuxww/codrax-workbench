"""Integer group projection, independent of CLI/report and Trace query APIs."""
from .decision_kernel import project_counts


def count_groups(records):
    """Unit observations: compact codes, native counts, first-seen label order."""
    import numpy as np
    labels = {}
    codes = []
    for group in records:
        codes.append(labels.setdefault(group, len(labels)))
    if not codes:
        return []
    counts = np.bincount(np.asarray(codes, dtype=np.intp), minlength=len(labels))
    return [(group, int(counts[code])) for group, code in labels.items()]


def project_integer_groups(records, *, dedup_scope=1):
    """First-owner identity accounting, stable group order, exact integer sums.

    Records contain only (group identity, event identity, three counts). Scope
    1 deduplicates across groups, 2 within groups, 0 counts every record.
    """
    if dedup_scope not in (0,1,2):
        raise ValueError('dedup scope must be none, global or per-group')
    records = list(records)
    groups, identities = {}, {}
    encoded = []
    for group, identity, counts in records:
        group_id = groups.setdefault(group, len(groups))
        identity_id = identities.setdefault(identity, len(identities)) if dedup_scope else 0
        encoded.append((group_id, identity_id, *counts))
    native = project_counts(encoded, len(groups), dedup_scope)
    if native is not None:
        first = len(groups)*3
        retained = native[first+1:first+1+int(native[first])]
        order = groups if not dedup_scope else dict.fromkeys(records[int(i)][0] for i in retained)
        return [(group, tuple(map(int, native[groups[group]*3:groups[group]*3+3]))) for group in order]
    totals, seen = {}, set()
    for group, identity, counts in records:
        key = identity if dedup_scope == 1 else (group, identity)
        if dedup_scope and key in seen:
            continue
        seen.add(key)
        total = totals.setdefault(group, [0, 0, 0])
        for i in range(3):
            total[i] += counts[i]
    return [(group, tuple(values)) for group, values in totals.items()]
