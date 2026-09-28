"""Generic optional-scope aggregation over one shared finding lineage."""
from collections import defaultdict


def build_scope_views(groups,findings):
    """Aggregate whatever scope dimensions the input actually provides.

    No application/case/operation field is required or invented.  Every row
    keeps group and observation identities so upper views cannot create a
    second, contradictory finding set.
    """
    by_observation={row['observation_id']:row for row in findings}
    buckets=defaultdict(lambda:dict(observations=set(),metrics={},groups=set(),sources=set()))
    for group in groups:
        for identity in group.get('members',[]):
            finding=by_observation.get(identity)
            if not finding:continue
            for dimension,value in sorted((finding.get('scope') or {}).items()):
                if value is None or str(value)=='':continue
                bucket=buckets[(str(dimension),str(value))]
                bucket['observations'].add(identity);bucket['groups'].add(group['id'])
                bucket['sources'].add(finding.get('source_id'))
                if finding.get('metric_id'):
                    bucket['metrics'][finding['metric_id']]=finding.get('count',0)
    rows=[]
    for (dimension,value),bucket in buckets.items():
        rows.append(dict(dimension=dimension,value=value,group_ids=sorted(bucket['groups']),
            observation_ids=sorted(bucket['observations']),independent_observations=len(bucket['observations']),
            independent_sources=len(bucket['sources']),affected_metric_count=sum(bucket['metrics'].values())))
    rows.sort(key=lambda row:(-row['affected_metric_count'],-row['independent_observations'],row['dimension'],row['value']))
    return rows
