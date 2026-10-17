"""Window stage contracts and complete pre-refactor output characterization."""
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from perfsage.vnext.configuration import load_configuration
from test_fact_query_contracts import facts


def row(start=0, end=100, number=2):
    return dict(row=number, local_trace='fixture.trace', start_ms=start, end_ms=end,
                operation_name='scroll', test_case='case')


def window_cases():
    long = facts()
    short = deepcopy(long)
    short['states']['10'] = [(0, 100_000_000, 'running', 1, 2, 0)]
    short['functions']['10'] = [
        dict(id=index + 1, parent_id=None, name='Choreographer#doFrame %d' % (index + 1),
             start_ns=index * 16_000_000, end_ns=index * 16_000_000 + 2_000_000,
             marker_complete=True) for index in range(5)]
    short['functions']['20'] = [
        dict(id=100 + index, parent_id=None, name='DrawFrames %d' % (index + 1),
             start_ns=index * 16_000_000, end_ns=index * 16_000_000 + 4_000_000,
             marker_complete=True) for index in range(5)]
    codec = deepcopy(short)
    codec['functions']['10'].append(dict(id=200, parent_id=None, name='decodeImage',
                                        start_ns=20_000_000, end_ns=35_000_000,
                                        marker_complete=True))
    fence = deepcopy(short)
    fence['thread_names']['30'] = 'fence'
    fence['states']['30'] = [(0, 100_000_000, 'running', 1, 2, 0)]
    fence['functions']['30'] = [dict(id=300 + index, parent_id=None,
        name='Waiting for PresentFence 0 Frame %d' % (index + 1),
        start_ns=start, end_ns=end, marker_complete=True)
        for index, (start, end) in enumerate([(0, 5_000_000), (70_000_000, 75_000_000)])]
    touch = deepcopy(fence)
    touch['functions']['10'].extend([
        dict(id=400, parent_id=None, name='ACTION_DOWN', start_ns=0, end_ns=1_000_000),
        dict(id=401, parent_id=None, name='ACTION_MOVE', start_ns=16_000_000, end_ns=17_000_000),
        dict(id=402, parent_id=None, name='ACTION_MOVE', start_ns=32_000_000, end_ns=33_000_000)])
    no_frames = deepcopy(short)
    no_frames['functions'] = {}
    return {
        'long': (long, 'fence-gap', [row()]),
        'short': (short, 'fence-gap', [row()]),
        'codec_between_frames': (codec, 'fence-gap', [row(16, 64)]),
        'fence_gap': (fence, 'fence-gap', [row(60, 80)]),
        'touch_context': (touch, 'fence-gap', [row(30, 80)]),
        'no_frames': (no_frames, 'fence-gap', [row()]),
        'outside': (short, 'fence-gap', [row(101, 110)]),
        'startup': (long, 'startup', [row()]),
        'startup_threads': (no_frames, 'startup', [row()]),
        'ordered_windows': (short, 'fence-gap', [row(48, 80, 2), row(0, 40, 3)]),
    }




def digests(values):
    return {name: hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                            separators=(',', ':')).encode('utf-8')).hexdigest()
            for name, value in values.items()}














