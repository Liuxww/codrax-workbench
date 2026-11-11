"""Attach saved startup causes to observed presentation phase boundaries."""


def assign_startup_causes(stages,causes):
    """Attach whole causes to intersecting phases without cutting evidence."""
    for index,cause in enumerate(causes):
        cause['cause_id']='startup-cause-%d'%index
        cause['affected_stages']=[p['stage'] for p in stages if any(b>p['start_us'] and a<p['end_us'] for a,b in cause['intervals_us'])]
    for part in stages:
        part['causes']=[dict(c,stage_overlap_ms=sum(max(0,min(b,part['end_us'])-max(a,part['start_us'])) for a,b in c['intervals_us'])/1000)
                        for c in causes if any(b>part['start_us'] and a<part['end_us'] for a,b in c['intervals_us'])]
