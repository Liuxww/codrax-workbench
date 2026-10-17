from copy import deepcopy

import pytest

from test_window_pipeline import row, trace_for, window_cases


def raw_frames():
    raw=deepcopy(window_cases()['short'][0])
    raw['thread_names'].update({'10':'com.example.app','20':'RenderThread'})
    raw['thread_process_ids']={'10':100,'20':100}
    raw['states']['10']=[(0,100_000_000,'sleep',None,1,1)]
    return raw














