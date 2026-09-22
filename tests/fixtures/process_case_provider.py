"""Tiny real-pipeline fixture for spawn-mode isolation, not performance realism."""
import os
from pathlib import Path
import time

import pandas as pd


class Provider:
    def __init__(self):
        self.owner_pid = os.getpid()

    def list_applications(self):
        return [{'application_name': 'sample-app'}]

    def list_operations(self):
        return {'target': pd.DataFrame([
            dict(test_case_name=name, test_case_execution_id='1', operation_id=name,
                 operation_name='click', operation_type='click', operation_index=1,
                 operation_start_time_us=0, operation_duration_s=1)
            for name in ('case-a', 'case-b')])}

    def _rows(self, test_case_name):
        assert os.getpid() == self.owner_pid
        return pd.DataFrame([dict(trace_id=test_case_name, frame_id='100', application_name='sample-app',
            test_case_name=test_case_name, test_case_execution_id='1', operation_id=test_case_name,
            process_name='sample-app', thread_id=10, frame_start_time_us=1000,
            frame_duration_ms=120, running_time_ms=80, is_display=True, oss_cause='未知')])

    def load_jank_frames(self, *, side, test_case_name, test_case_execution_ids):
        path = os.environ.get('PERFSAGE_TEST_PROCESS_LOG')
        if path:
            root = Path(path)
            root.mkdir(parents=True, exist_ok=True)
            (root / (test_case_name+'.txt')).write_text(str(self.owner_pid), encoding='utf-8')
            deadline = time.monotonic() + 15
            while len(list(root.glob('case-*.txt'))) < 2:
                if time.monotonic() > deadline:
                    raise RuntimeError('second process did not enter case loading')
                time.sleep(.02)
        return self._rows(test_case_name)

    def load_frames(self, *, side, test_case_name, test_case_execution_ids):
        return self._rows(test_case_name)

    def load_events(self, **kwargs):
        return pd.DataFrame(columns=['test_case_name','test_case_execution_id','operation_id',
            'thread_name','thread_id','event_type','event_start_time_us'])

    def load_function_statistics(self, *, side, frames):
        return pd.DataFrame([dict(frame, function_name='work', call_count=1,
            total_time_ms=80, running_time_ms=80) for frame in frames])

    def load_blocking_thread_statistics(self, *, side, frames):
        return pd.DataFrame(columns=['trace_id','frame_id','thread_name','blocked_time_ms'])

    def extract_frame_facts_batch(self, *, side, trace_id, frame_ids):
        return [dict(trace_id=trace_id,frame_id=frame,
            main_thread=dict(thread_id=10,thread_name='sample-app',function_trees=[
                dict(function_name='work',start_time_us=1000,duration_us=80000,running_time_ms=80,children=[])]),
            render_thread=dict(thread_id=11,thread_name='RenderThread',function_trees=[]),
            wakeup_trees=[]) for frame in frame_ids]


def create_provider():
    return Provider()
