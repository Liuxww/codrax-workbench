"""Operation count presentation from saved observations and native integers."""
from ..analysis.decision_kernel import project_counts


def operation_key(row):
    from .legacy_report_adapter import _scope
    scope=_scope(row);card=row.get('frame_card') or {}
    return (scope['app_name'] or card.get('app_name') or '未提供应用',
            scope['test_scene_name'] or card.get('test_scene_name') or '未提供用例',
            scope['atom_scene_operation'] or card.get('atom_scene_operation') or '未提供操作')


def operation_comparison(records, target_total, baseline_total, *, complete=True):
    groups={};identities={};encoded=[]
    unavailable=dict(status='unavailable',rows=[],count_comparison_available=False)
    for row in records:
        side=row.get('side')
        if row.get('metric_kind')!='jank' or side not in ('target','baseline'):continue
        count=row.get('count',1)
        identity=row.get('observation_id')
        if not identity or type(count) is not int or count<0:return unavailable
        if not count:continue
        key=operation_key(row)
        group=groups.setdefault(key,len(groups))
        event=identities.setdefault((side,row.get('source_id'),identity),len(identities))
        encoded.append((group,event,count if side=='target' else 0,
                        count if side=='baseline' else 0,count if side=='target' else -count))
    if not encoded:
        return dict(status='available',rows=[],count_comparison_available=complete and target_total==baseline_total==0)
    values=project_counts(encoded,len(groups),1)
    if values is None:return unavailable
    rows=[]
    for key,index in groups.items():
        target,baseline,delta=map(int,values[index*3:index*3+3])
        if target or baseline:
            rows.append(dict(app_name=key[0],test_scene_name=key[1],atom_scene_operation=key[2],
                             target_count=target,baseline_count=baseline,frame_count_delta=delta))
    # Validate saved observation coverage against the existing overview census
    # using the same native integer projector, without a Python sum fallback.
    totals=project_counts([(0,i,r['target_count'],r['baseline_count'],r['frame_count_delta'])
                           for i,r in enumerate(rows)],1,0)
    if totals is None:return unavailable
    available=complete and int(totals[0])==target_total and int(totals[1])==baseline_total
    rows.sort(key=lambda r:(-r['frame_count_delta'],r['baseline_count'],r['app_name'],r['test_scene_name'],r['atom_scene_operation']))
    return dict(status='available',rows=rows,count_comparison_available=bool(available))


def restore_count_deltas(comparison):
    """Recover old display deltas from saved counts; keep coverage and agent state."""
    rows=comparison.get('rows') or []
    if not any(row.get('frame_count_delta') is None for row in rows):return comparison
    encoded=[]
    for index,row in enumerate(rows):
        target=row.get('target_count');baseline=row.get('baseline_count')
        if any(type(value) is not int or value<0 for value in (target,baseline)):return comparison
        encoded.extend(((index,index*2,target,0,target),(index,index*2+1,0,baseline,-baseline)))
    values=project_counts(encoded,len(rows),1)
    if values is None:return comparison
    return dict(comparison,rows=[dict(row,frame_count_delta=int(values[index*3+2]))
                                for index,row in enumerate(rows)])
