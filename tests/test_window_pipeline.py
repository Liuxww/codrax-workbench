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


def test_complete_window_outputs_match_before_refactor(tmp_path):
    expected = json.loads(Path(__file__).with_name('fixtures').joinpath(
        'window_pipeline_refactor_golden.json').read_text(encoding='utf-8'))
    assert digests(output_cases(tmp_path)) == expected


def trace_for(raw, source_format='text_ftrace'):
    return WindowTrace(Path('fixture.trace'), dict(format=source_format), raw, {},
                       TraceBounds(raw['first_ns'], raw['last_ns']))


def test_trace_loader_called_once_and_outside_windows_do_not_query_or_analyze():
    loaded = []

    def load(path, config):
        loaded.append(path)
        return trace_for(facts())

    def unexpected(*args, **kwargs):
        pytest.fail('outside windows must not query facts or infer a root cause')

    result = windows._analyze_one_trace('unused.trace', [row(101, 110), row(111, 120, 3)],
        'fence-gap', {}, 'python', trace_loader=load, facts_query=unexpected,
        frame_analyzer=unexpected)
    assert loaded == ['unused.trace']
    assert [item['status'] for item in result] == ['outside_trace', 'outside_trace']
    assert [item['window']['row'] for item in result] == [2, 3]


def test_physical_bounds_expansion_is_reused_for_later_windows():
    calls = []

    def bounds(path):
        calls.append(path)
        return 0, 200_000_000

    result = windows._analyze_one_trace('unused.sys', [row(101, 110), row(111, 120, 3)],
        'fence-gap', {}, 'python', trace_loader=lambda *args: trace_for(facts(), 'openharmony_sys'),
        bounds_reader=bounds)
    assert len(calls) == 1
    assert [item['status'] for item in result] == ['analyzed', 'analyzed']


def test_falsey_query_capability_is_used_for_all_window_fact_requests():
    queries = []
    original = windows.query_snapshot
    raw = window_cases()['codec_between_frames'][0]
    raw['thread_names']['10'] = 'com.example.app'

    class Query:
        def __bool__(self):
            return False

        def __call__(self, snapshot, requests, backend):
            queries.extend(deepcopy(requests))
            return original(snapshot, requests, backend)

    result, = windows._analyze_one_trace('unused.trace', [row(16, 64)], 'fence-gap', {}, 'python',
        trace_loader=lambda *args: trace_for(deepcopy(raw)), facts_query=Query())
    assert result['interval_work']
    assert len(queries) >= 4  # chart threads and continuous-interval work
    assert min(item['start_time_us'] for item in queries) == 0
    assert max(item['end_time_us'] for item in queries) == 64000


def test_falsey_root_and_chart_capabilities_can_replace_implementations():
    calls = []

    class Analyze:
        def __bool__(self):
            return False

        def __call__(self, observation, result, *, policy):
            calls.append(('analyze', policy['supply_threshold_ms']))
            return [dict(status='insufficient', mechanism='unknown', reason='fixture')], [], None

    class Chart:
        def __bool__(self):
            return False

        def __call__(self, observation, hypothesis):
            calls.append(('chart', hypothesis['reason']))
            return None

    result, = windows._analyze_one_trace('unused.trace', [row()], 'fence-gap', {}, 'python',
        trace_loader=lambda *args: trace_for(facts()), frame_analyzer=Analyze(), chart_projector=Chart())
    assert len([call for call in calls if call[0] == 'analyze']) == len(result['details'])
    assert len([call for call in calls if call[0] == 'chart']) == len(result['details'])
    assert all(item['trace_evidence'] is None for item in result['details'])


def test_window_projection_has_no_query_parser_or_root_inference_dependency():
    from perfsage.vnext import window_projection
    tree = ast.parse(Path(window_projection.__file__).read_text(encoding='utf-8'))
    forbidden = {'query_snapshot', 'analyze_observation', 'investigate', '_parse_source', 'scan'}
    assert not {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} & forbidden


def test_scope_selection_does_not_parse_query_or_analyze():
    import inspect
    tree = ast.parse(inspect.getsource(windows._select_window_scope))
    forbidden = {'query_snapshot', 'facts_query', 'frame_analyzer', 'analyze_observation',
                 '_parse_source', 'scan'}
    assert not {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} & forbidden


def test_candidate_ranking_does_not_query_or_project_charts():
    import inspect
    tree = ast.parse(inspect.getsource(windows._rank_window_candidates))
    forbidden = {'facts_query', 'query_snapshot', '_marked_frame_trace_window',
                 'merge_thread_evidence', 'project_ranked_thread_evidence', 'project_frame_detail'}
    assert not {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} & forbidden
