from copy import deepcopy
import logging

from examples.progressive_trace_provider import DemoProgressiveTraceProvider
from perfsage.analysis_state import AnalysisState


def dataset(count=240, janks=12, baseline=True):
    data={}
    for side in ('target','baseline'):
        start=100000 if side=='target' else 9000000
        rows=[dict(app_name='Reader',process_name='reader',test_scene_name='Browse',test_scene_trial_id=1,
            operation_ordinal=1,atom_scene_operation='scroll',operation_type='swipe',thread_id=100,
            trace_path_id=side,function_name='frame-'+str(i),kernel_time=start+i*20000,
            function_cost=120+i if side=='target' and i<janks else 8,
            running_time=85 if side=='target' and i<janks else 4,is_display=True) for i in range(count)]
        data[side]=dict(frames=rows,jank_frames=deepcopy(rows[:janks]) if side=='target' else [],
            events=[dict(app_name='Reader',test_scene_name='Browse',test_scene_trial_id=1,operation_ordinal=1,
                timestamp=start-1000,status='input',type='swipe',thread_name='reader')],operations=[])
    if not baseline: data['baseline']={}
    return data


class Recording(DemoProgressiveTraceProvider):
    def __init__(self,data):
        super().__init__(data); self.calls=[]

    def query_batch(self,queries):
        self.calls.extend((q.side,q.frame_key['trace_path_id']+'::'+q.frame_key['function_name'],q.fact_type) for q in queries)
        return super().query_batch(queries)








