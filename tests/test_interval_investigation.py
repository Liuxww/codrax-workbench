from types import SimpleNamespace

from perfsage.analysis_state import AnalysisState


def data(jank=True, count=1, delta=112):
    result={}
    for side in ('target','baseline'):
        rows=[dict(app_name='app', test_scene_name='case', test_scene_trial_id=str(trial),
            operation_ordinal=1, atom_scene_operation='browse', thread_id=42,
            trace_path_id=side+str(trial), function_name=str(i),
            kernel_time=1000000+i*1000, function_cost=8+(delta if side=='target' else 0))
            for trial in range(count) for i in range(4)]
        result[side+'_frames']=rows
        result[side+'_jank_keys']={r['trace_path_id']+'::'+r['function_name'] for r in rows[:1]} if jank and side=='target' else set()
        result[side+'_jank']=[r for r in rows if r['trace_path_id']+'::'+r['function_name'] in result[side+'_jank_keys']]
        result[side+'_events']=[]
        result[side+'_operations']=[]
    return result


class Provider:
    def __init__(self, fail=False): self.requests=[]; self.fail=fail
    def extract_threads(self, requests):
        self.requests.extend(requests)
        return [dict(error=ValueError('retry') if self.fail else None,
            payload=dict(function_trees=[dict(function_name='decode',start_time_us=r['start_time_us'],
                duration_us=60000 if r['side']=='target' else 4000,children=[])])) for r in requests]






class StateProvider(Provider):
    def __init__(self, mode='sleep'):
        super().__init__()
        self.mode=mode

    def extract_threads(self, requests):
        results=super().extract_threads(requests)
        for request,result in zip(requests,results):
            node=result['payload']['function_trees'][0]
            target=request['side']=='target'
            states=dict(running_time_ms=1,runnable_time_ms=0,sleep_time_ms=59 if target else 3,
                        uninterruptible_sleep_time_ms=0,io_wait_time_ms=0)
            if self.mode=='running':
                states.update(running_time_ms=57 if target else 1,sleep_time_ms=3)
            if self.mode=='partial':
                states=dict(running_time_ms=1)
            if self.mode=='missing_baseline' and not target:
                states={}
            node.update(states)
        return results


