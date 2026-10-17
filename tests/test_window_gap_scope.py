from copy import deepcopy
import pytest

from perfsage.vnext.window_report import _window_finding
from test_window_pipeline import trace_for,row,window_cases


def decision():
    previous=dict(thread_id=10,platform='android',name='doFrame 1',start_ns=0,end_ns=2_000_000)
    current=dict(thread_id=10,platform='android',name='doFrame 2',do_frame_vsync_id=2,
                 start_ns=100_000_000,end_ns=103_000_000,relation='overlap')
    return dict(kind='short_frames',basis='frame_interval',representative=None,threshold_ns=33_333_334,
                refresh_period_ns=16_666_667,interval=dict(previous=previous,current=current,
                    start_ns=0,end_ns=100_000_000,interval_ns=100_000_000,observation_overlap_ns=90_000_000))








