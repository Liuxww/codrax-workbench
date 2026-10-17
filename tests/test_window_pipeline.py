"""Window stage contracts and complete pre-refactor output characterization."""
import ast
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from perfsage.vnext import window_analysis as windows
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.window_pipeline import WindowTrace, TraceBounds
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


def output_cases(tmp_path, analyze=None):
    analyze = analyze or windows._analyze_one_trace
    config = load_configuration()
    config['_workspace'] = str(tmp_path)
    source = dict(status='observed', format='text_ftrace', sha256='fixture-content')
    original_scan, original_parse = windows.scan, windows._parse_source
    outputs = {}
    try:
        windows.scan = lambda *args, **kwargs: [SimpleNamespace(to_dict=lambda: dict(source))]
        for name, (raw, kind, rows) in window_cases().items():
            snapshot = deepcopy(raw)
            windows._parse_source = lambda task: (source, snapshot, {})
            outputs[name] = analyze(Path('fixture.trace'), rows, kind, config, 'python')
    finally:
        windows.scan, windows._parse_source = original_scan, original_parse
    return outputs


def digests(values):
    return {name: hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                            separators=(',', ':')).encode('utf-8')).hexdigest()
            for name, value in values.items()}




def trace_for(raw, source_format='text_ftrace'):
    return WindowTrace(Path('fixture.trace'), dict(format=source_format), raw, {},
                       TraceBounds(raw['first_ns'], raw['last_ns']))










def test_window_projection_has_no_query_parser_or_root_inference_dependency():
    from perfsage.vnext import window_projection
    tree = ast.parse(Path(window_projection.__file__).read_text(encoding='utf-8'))
    forbidden = {'query_snapshot', 'analyze_observation', 'investigate', '_parse_source', 'scan'}
    assert not {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} & forbidden
