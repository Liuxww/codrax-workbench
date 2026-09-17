"""Explicit historical references at identical trial/operation scope, not causation."""
from collections import defaultdict
from statistics import median
from .analysis_directions import valid
from .analysis_state import fingerprint
from .diagnosis_orchestrator import _frame_key
from .problem_impact import estimate_impact


def records(rows):
    return rows.to_dict('records') if hasattr(rows,'to_dict') else list(rows)


def groups(snapshot):
    grouped = defaultdict(list)
    for row in records(snapshot.get('frames', [])):
        key = tuple(str(row.get(k,'')) for k in ('app_name','test_scene_name','test_scene_trial_id',
                    'operation_ordinal','atom_scene_operation','operation_type'))
        grouped[key].append(row)
    return grouped


def metrics(rows, jank):
    costs = [r['function_cost'] for r in rows if valid(r.get('function_cost'))]
    displays = [r['is_display'] for r in rows if isinstance(r.get('is_display'),bool)]
    return {'median_cost_ms': median(costs) if costs and len(costs)==len(rows) else None,
            'jank_count': sum(_frame_key(r) in jank for r in rows),
            'not_displayed_count': sum(not d for d in displays) if len(displays)==len(rows) else None}


class CaseHistoryReference:
    def __init__(self, store, selected_ids):
        self.store, self.ids = store, list(selected_ids)
        if len(self.ids)!=len(set(self.ids)):
            raise ValueError('historical dataset IDs must be unique and manually ordered')

    def analyze(self, context):
        current = context['target']
        current_groups = groups(current)
        scopes = {(k[0],k[1]) for k in current_groups}
        if len(scopes)!=1:
            raise ValueError('historical comparison requires exactly one application/test case')
        app, scene = next(iter(scopes))
        history=[]
        for dataset in self.ids:
            snapshot=self.store.load_snapshot(dataset,app_name=app,test_scene_name=scene)
            known_jank = 'jank_frames' in snapshot
            keys={_frame_key(r) for r in records(snapshot.get('jank_frames',[]))}
            values={k: metrics(rows,keys) for k,rows in groups(snapshot).items()}
            if not known_jank:
                for value in values.values(): value['jank_count']=None
            history.append((dataset,values))
        jank={_frame_key(r) for r in records(current.get('jank_frames',[]))}
        output, comparisons = [], []
        for scope, rows in current_groups.items():
            now=metrics(rows,jank)
            if 'jank_frames' not in current: now['jank_count']=None
            for metric,label,floor in [('median_cost_ms','帧耗时中位数',1.0),
                                       ('jank_count','丢帧数',1),('not_displayed_count','未送显帧数',1)]:
                series=[{'dataset_id':dataset,'value':values.get(scope,{}).get(metric)}
                        for dataset,values in history]
                values=[s['value'] for s in series if s['value'] is not None]
                entry=dict(scope=list(scope), metric=metric,label=label,current=now[metric],history=series,
                           status='insufficient_history', reference_count=len(values))
                comparisons.append(entry)
                if len(values)<3 or now[metric] is None:
                    continue
                center=median(values)
                mad=median(abs(v-center) for v in values)
                tolerance=max(floor,3*1.4826*mad)
                # An outlier-resistant center alone does not prove stable history.
                stable=max(values)-min(values)<=max(floor, abs(center)*0.2)
                entry.update(history_median=center,upper_limit=center+tolerance,
                             status='stable_reference' if stable else 'variable_history')
                if not stable or now[metric]<=center+tolerance:
                    continue
                entry['status']='historical_increase'
                members=[_frame_key(r) for r in rows if _frame_key(r) in jank and (
                    metric=='jank_count' or (metric=='not_displayed_count' and r.get('is_display') is False) or
                    (metric=='median_cost_ms' and valid(r.get('function_cost')) and r['function_cost']>entry['upper_limit']))]
                output.append(dict(problem_id=fingerprint(['history_reference_v1',scope,metric,self.ids]),
                    result_type='phenomenon',title=label+'高于所选历史数据的稳定范围',
                    scope=dict(zip(('app_name','test_scene_name','test_scene_trial_id','operation_ordinal',
                                   'atom_scene_operation','operation_type'),scope)),
                    history_evidence=entry, impact=estimate_impact(members,[]), evidence=[],root_causes=[],action=None))
        return dict(selected_dataset_ids=self.ids, comparisons=comparisons, problems=output)
