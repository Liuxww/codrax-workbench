"""Shared promotion threshold for measured supplementary mechanisms."""


def mechanism_impact_threshold(start,end,policy=None):
    policy=policy or {}
    return max(1,int(float(policy.get('mechanism_min_impact_ms',1))*1e6),
               int(max(0,end-start)*float(policy.get('mechanism_min_impact_ratio',.10))))
