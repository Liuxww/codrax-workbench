"""Deterministic representative-frame selection for iterative investigation."""
from collections import defaultdict
from statistics import median

from .anomaly import normalize_name
from .contracts import stable_id


VERSION='representative-selection/1'
_STATES=('running','runnable','sleep','d','io')
_VOLATILE={'do_frame_vsync_id','vsync_id','frame_vsync_id','frame_number',
           'declared_jank_frames','severity_window_ns','detector_window_start_ns',
           'detector_window_end_ns','do_frame_start_ns','do_frame_end_ns','detector',
           'threshold_ms','refresh_hz','missed_refresh_opportunities','equivalent_refresh_periods',
           'analysis_window_basis','startup_phase'}


def _scope(row):
    return tuple(sorted((str(k),str(v)) for k,v in (row.get('scope') or {}).items()
                        if k not in _VOLATILE and v not in (None,'')))


def _states(row):
    values=(row.get('result') or {}).get('states_ns') or {}
    return {name:max(0,int(values.get(name) or 0)) for name in _STATES}


def _leaf(row):
    functions=(row.get('result') or {}).get('functions') or []
    parents={item.get('parent_id') for item in functions if item.get('parent_id') is not None}
    leaves=[item for item in functions if item.get('id') not in parents]
    if not leaves:return ''
    def load(item):
        states=item.get('states_ns') or {}
        return int(states.get('running') or 0),int(item.get('end_ns') or 0)-int(item.get('start_ns') or 0)
    return normalize_name(max(leaves,key=load).get('name') or '')


def _branch(row):
    values=_states(row)
    return max(values,key=lambda name:(values[name],- _STATES.index(name))) if any(values.values()) else 'unknown'


def _duration(row):return max(0,int(row.get('end_ns') or 0)-int(row.get('start_ns') or 0))


def _vector(row):
    states=_states(row);duration=max(1,_duration(row));total=max(1,sum(states.values()))
    return [duration]+[states[name]/total for name in _STATES]


def _scales(rows):
    columns=list(zip(*(_vector(row) for row in rows)));out=[]
    for values in columns:
        center=median(values);deviations=[abs(value-center) for value in values]
        out.append(max(median(deviations)*2, max(values)-min(values), 1e-9))
    return out


def _distance(left,right,scales):
    a=_vector(left);b=_vector(right)
    return sum(min(1,abs(x-y)/scale) for x,y,scale in zip(a,b,scales))/len(scales)


def _identity(row):return str(row.get('observation_id'))


def _choose_group(rows,all_rows,max_representatives):
    rows=sorted(rows,key=lambda row:(row.get('source_id',''),int(row.get('start_ns') or 0),_identity(row)))
    scales=_scales(rows)
    typical=min(rows,key=lambda row:(sum(_distance(row,other,scales) for other in rows),_identity(row)))
    severe=max(rows,key=lambda row:(_duration(row),-int(row.get('start_ns') or 0),_identity(row)))
    paired=[row for row in rows if (row.get('comparison') or {}).get('status')=='paired']
    contrast=(max(paired,key=lambda row:(int((row.get('comparison') or {}).get('duration_delta_ns') or 0),
                                          _duration(row),_identity(row))) if paired else None)
    candidates=[]
    for role,row in (('typical',typical),('severe',severe),('contrast',contrast)):
        if row is not None and _identity(row) not in {item['observation_id'] for item in candidates}:
            candidates.append(dict(observation_id=_identity(row),role=role,
                reason={'typical':'minimum_robust_group_distance','severe':'maximum_frame_duration',
                        'contrast':'maximum_trusted_baseline_delta'}[role]))
        if len(candidates)>=max_representatives:break
    exemplar=typical;references=[]
    for row in all_rows:
        if _scope(row)!=_scope(exemplar) or (_branch(row),_leaf(row))!=(_branch(exemplar),_leaf(exemplar)):continue
        if row.get('side')=='baseline' or not (row.get('selection') or {}).get('selected'):
            references.append(row)
    if references and len(candidates)<max_representatives:
        scales_ref=_scales(rows+references)
        counter=min(references,key=lambda row:(_distance(typical,row,scales_ref),_identity(row)))
        if _identity(counter) not in {item['observation_id'] for item in candidates}:
            candidates.append(dict(observation_id=_identity(counter),role='counterexample',
                                   reason='nearest_normal_or_baseline_reference'))
    return candidates


def select(observations,max_representatives_per_group=3,eligible_observation_ids=None):
    """Return an order-stable representative plan over selected target jank frames."""
    if isinstance(max_representatives_per_group,bool) or not isinstance(max_representatives_per_group,int) or max_representatives_per_group<1:
        raise ValueError('max_representatives_per_group must be a positive integer')
    eligible=None if eligible_observation_ids is None else {str(value) for value in eligible_observation_ids}
    targets=[row for row in observations if row.get('side')=='target' and row.get('metric_kind')=='jank'
             and (row.get('selection') or {}).get('selected')
             and (eligible is None or _identity(row) in eligible)]
    groups=defaultdict(list)
    for row in targets:groups[(_scope(row),_branch(row),_leaf(row))].append(row)
    output=[]
    for (scope,branch,leaf),rows in sorted(groups.items(),key=lambda item:str(item[0])):
        representatives=_choose_group(rows,observations,max_representatives_per_group)
        members=sorted(_identity(row) for row in rows)
        output.append(dict(id=stable_id('representative-group',[VERSION,scope,branch,leaf,members]),
            scope=dict(scope),clue=dict(branch=branch,leaf_function=leaf or None),
            member_observation_ids=members,representatives=representatives,population_frames=len(members)))
    representative_ids=[]
    for group in output:
        for item in group['representatives']:
            if item['observation_id'] not in representative_ids:representative_ids.append(item['observation_id'])
    return dict(schema=VERSION,groups=output,representative_observation_ids=representative_ids,
                selected_target_frames=len(targets),representative_frames=len(representative_ids))
