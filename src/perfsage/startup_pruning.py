"""Startup investigation thresholds; measured contributions, not call wall time."""
import math


def branch_threshold_ms(row, config):
    settings=config.get('startup_analysis') or {}
    absolute=settings.get('min_branch_impact_ms',5.)
    ratio=settings.get('min_branch_impact_ratio',.001)
    for name,value in (('min_branch_impact_ms',absolute),('min_branch_impact_ratio',ratio)):
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:
            raise ValueError('startup_analysis.%s must be nonnegative and finite'%name)
    if ratio>1:raise ValueError('startup_analysis.min_branch_impact_ratio must be <= 1')
    spans=row.get('time_budget') or []
    start=row.get('start_us',min((s['start_us'] for s in spans),default=0))
    end=row.get('evidence_end_us',row.get('complete_us'))
    if end is None:end=max((s['end_us'] for s in spans),default=start)
    return max(absolute,max(0,end-start)/1000*ratio)
