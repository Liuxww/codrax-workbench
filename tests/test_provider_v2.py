"""Synthetic boundary tests; these do not certify real-data provenance."""
from copy import deepcopy
import importlib.util
from pathlib import Path

import pandas as pd
import pytest


@pytest.fixture(autouse=True)
def capture_pipeline_logs(monkeypatch):
    # Other integration tests configure CLI logging with propagate=False.
    # Keep caplog assertions independent of suite execution order.
    import logging
    monkeypatch.setattr(logging.getLogger('perfsage.pipeline'), 'propagate', True)

from perfsage.progressive_facts import wakeup_tree_features


def function(name='work', start=1000):
    return dict(function_name=name,start_time_us=start,duration_us=500,children=[],running_time_ms=.4)


class Provider:
    def __init__(self):
        self.calls=[]
        self.opaque=object()
        self.operations=pd.DataFrame([dict(test_case_name='case',test_case_execution_id='one',operation_id='op',
            operation_name='open',operation_index=1,operation_type='click',operation_start_time_us=0,operation_duration_s=2)])
        self.frames=pd.DataFrame([dict(trace_id='t',frame_id=f'f{i}',application_name=app,test_case_name='case',
            test_case_execution_id='one',operation_id='op',process_name=app,thread_id=i+1,
            frame_start_time_us=i*40000,frame_duration_ms=120.0 if i==0 else 10.0,
            running_time_ms=5.0,is_display=True) for i,app in enumerate(['A','B'])])
        self.jank=self.frames.iloc[:1].copy()
        self.jank['oss_cause']='未知'
        self.jank['high_load_thread_data']=[self.opaque]
        self.events=pd.DataFrame([dict(test_case_name='case',test_case_execution_id='one',operation_id='op',
            thread_name='A',thread_id=1,event_type='click',event_start_time_us=0,event_end_time_us=None)])
        self.tree=dict(trace_id='t',frame_id='f0',
            main_thread=dict(thread_id=1,thread_name='A',function_trees=[function()]),
            render_thread=dict(thread_id=2,thread_name='RenderThread',function_trees=[]),
            wakeup_trees=[dict(thread_id=1,thread_name='A',start_time_us=1000,end_time_us=1500,
                sleep_time_ms=.5,children=[dict(thread_id=3,thread_name='worker',start_time_us=1000,
                blocked_duration_us=500,running_time_ms=.4,children=[])])])
    def list_applications(self): return [{'application_name':'A'}]  # B still must survive.
    def list_operations(self): return {'target':self.operations}
    def load_frames(self,**kwargs): self.calls.append(('frames',kwargs)); return self.frames
    def load_jank_frames(self,**kwargs): self.calls.append(('jank',kwargs)); return self.jank
    def load_events(self,**kwargs): self.calls.append(('events',kwargs)); return self.events
    def extract_frame_facts(self,**kwargs): self.calls.append(('extract',kwargs)); return deepcopy(self.tree)
    def extract_thread_interval_facts(self,**kwargs):
        self.calls.append(('thread',kwargs))
        return dict(**{k:v for k,v in kwargs.items() if k!='side'},function_trees=[function(start=kwargs['start_time_us'])])
    def convert_caller_data(self,raw_value):
        assert raw_value is self.opaque
        self.calls.append(('convert',None))
        return pd.DataFrame([dict(caller_name='lock',duration_us=250)])
    def convert_io_file_data(self,raw_value): return pd.DataFrame(columns=['file_name','access_count'])
    def convert_high_load_threads(self,raw_value):
        return pd.DataFrame([dict(process_name='worker',process_id=8,thread_name='worker',thread_id=9,
                                 cgroup='background',priority=101,cpu_load=500.0)])














































def wakeup_example():
    import json
    return json.loads((Path(__file__).resolve().parents[1]/'examples/provider_wakeup_forest_example.json').read_text(encoding='utf-8'))['wakeup_trees']


























