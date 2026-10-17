from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import pytest



class StatisticsProvider:
    def __init__(self):
        self.calls = []
        self.failed_frames = set()
        self.empty_frames = set()
        self.fail_batches = False
        self.invalid_frames = set()

    def _query(self, kind, side, frames):
        self.calls.append((kind, side, [dict(frame) for frame in frames]))
        if self.fail_batches and len(frames) > 1:
            raise RuntimeError('batch failed')
        if any(frame['frame_id'] in self.failed_frames for frame in frames):
            raise RuntimeError('frame query failed')
        fields = (['function_name', 'call_count', 'total_time_ms', 'running_time_ms']
                  if kind == 'function' else ['thread_name', 'blocked_time_ms'])
        output = []
        for frame in frames:
            if frame['frame_id'] in self.empty_frames:
                continue
            values = (dict(function_name='measure', call_count=3, total_time_ms=8, running_time_ms=5)
                      if kind == 'function' else dict(thread_name='worker', blocked_time_ms=8))
            if frame['frame_id'] in self.invalid_frames:
                values['call_count' if kind == 'function' else 'blocked_time_ms'] = -1
            output.append(dict(frame, **values))
        return pd.DataFrame(output, columns=['trace_id', 'frame_id'] + fields)

    def load_function_statistics(self, *, side, frames):
        return self._query('function', side, frames)

    def load_blocking_thread_statistics(self, *, side, frames):
        return self._query('blocking', side, frames)


def frames(*frame_ids, trace_id='trace'):
    return [dict(trace_id=trace_id, frame_id=frame_id) for frame_id in frame_ids]
























