"""Batch orchestration and real C ABI coverage; all captures are synthetic."""
import copy
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from threading import Barrier, Event, Lock
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from codrax_frame_matcher import match_versions
from codrax_frame_matcher import api
from codrax_frame_matcher.inputs import validate_target_frames
from codrax_frame_matcher.workbook import read_janks


def capture(path, baseline=False, markers=None):
    header, segment = struct.Struct('@HBHI'), struct.Struct('@II')
    page_header, event_header = struct.Struct('@QQB'), struct.Struct('@IH')
    metadata = b'name: print\nID: 100\nformat:\n field:unsigned short common_type; offset:0; size:2; signed:0;\n field:int common_pid; offset:4; size:4; signed:1;\n field:char buf[256]; offset:8; size:256; signed:1;\nprint fmt: ignored\n'
    events = list(markers) if markers is not None else []
    if markers is None:
        for index in range(2):
            frame = (901 if baseline else 41) + index
            start = 10_000_000 + index * 200_000_000
            end = start + (10_000_000 if baseline else 80_000_000)
            events += [(start, 'B|100|Choreographer#doFrame %d' % frame),
                       (start + 1_000_000, 'B|100|BusinessPaint'),
                       (end - 1_000_000, 'E'), (end, 'E')]
    events.sort(key=lambda item:item[0])
    pages, page, cursor = [], bytearray(4096), page_header.size
    for stamp, marker in events:
        payload = bytearray(264)
        struct.pack_into('<H2xi', payload, 0, 100, 100)
        data = marker.encode(); payload[8:8 + len(data)] = data
        if cursor + event_header.size + len(payload) > 4096:
            page_header.pack_into(page, 0, 1_000_000_000, cursor-page_header.size, 0)
            pages.append(bytes(page)); page, cursor = bytearray(4096), page_header.size
        event_header.pack_into(page, cursor, stamp, len(payload)); cursor += event_header.size
        page[cursor:cursor+len(payload)] = payload; cursor += len(payload)
    page_header.pack_into(page, 0, 1_000_000_000, cursor-page_header.size, 0)
    pages.append(bytes(page))
    segments = [(1, metadata), (2, b'100 com.common.app\n'), (3, b'100 100\n'), (4, b''.join(pages))]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header.pack(0x1234, 1, 1, 2) + b''.join(segment.pack(k, len(v))+v for k,v in segments))


@pytest.fixture
def batch(tmp_path):
    target, baseline, tools = [tmp_path / name for name in ('target', 'baseline', 'tools')]
    tools.mkdir()
    # The adapter follows the real external-tool protocol, with synthetic operations.
    (tools / 'scope_catalog.py').write_text("""import argparse,json
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--request-json');p.add_argument('--result-json');a=p.parse_args()
r=json.loads(Path(a.request_json).read_text('utf-8'))
rows=[]
for s in r['sources']:
    case,execution=Path(s['trace_path']).parent.parent.name.rsplit('_',1)
    rows.append(dict(test_case_name=case,execution_id=execution,operation_name='open',start_us=900000,end_us=3000000,time_domain='trace'))
Path(a.result_json).write_text(json.dumps(rows),encoding='utf-8')
""", encoding='utf-8')
    frames = []
    for case, execution in [('case', 'A'), ('case', 'B'), ('other', 'A'), ('tail', 'A')]:
        for root in (target, baseline):
            root.mkdir(exist_ok=True)
            (root / (case + '_stepinfo.txt')).write_text('synthetic operation input', encoding='utf-8')
            for name in ('one', 'two'):
                path = root / (case + '_' + execution) / 'hitrace' / (name + '.sys')
                capture(path, root == baseline)
                if root == target:
                    frames.extend(dict(trace_path=str(path), frame_id=41+i, thread_id=100,
                        start_ns=1_010_000_000+i*200_000_000, end_ns=1_090_000_000+i*200_000_000) for i in range(2))
    # Deliberately reverse input order to check output ordering independently of group completion.
    frames.reverse()
    return dict(target_frames=frames, target_root=target, baseline_root=baseline,
                tool_dir=tools, work_dir=tmp_path/'scratch')


def fake_result(request):
    return dict(rows=[dict(target=row, baseline=dict(trace_path='baseline', frame_id=901,
                      start_ns=10, end_ns=20)) for row in request['target_janks']])


def test_group_overlap_bound_order_and_cleanup(batch, monkeypatch):
    barrier, lock = Barrier(2), Lock()
    active, maximum, calls = 0, 0, []
    def execute(request, library, cancelled):
        nonlocal active, maximum
        sources = request['manifest']['sources']
        identities = {(s['test_case_name'], s['test_case_execution_id']) for s in sources}
        assert len(identities) == 1
        assert len(sources) == 4 and len(request['target_janks']) == 4
        with lock:
            active += 1; maximum = max(maximum, active); calls.append(identities.pop())
        try:
            barrier.wait(timeout=5)
            time.sleep(.02)
            return fake_result(request)
        finally:
            with lock: active -= 1
    monkeypatch.setattr(api, 'execute', execute)
    before = copy.deepcopy(batch['target_frames'])
    diagnostics = []
    result = match_versions(**batch, workers=2, on_diagnostics=diagnostics.append)
    assert maximum == 2 and len(set(calls)) == 4
    assert list(result) == [(r['trace_path'], str(r['frame_id'])) for r in before]
    assert batch['target_frames'] == before
    assert len(diagnostics) == 1 and diagnostics[0]['matched_count'] == 16
    assert not list(batch['work_dir'].iterdir())


@pytest.mark.parametrize('cancel', [False, True])
def test_failure_or_cancel_stops_siblings_and_joins(batch, monkeypatch, cancel):
    barrier, cancelled, stopped = Barrier(2), Event(), Event()
    calls = []
    def execute(request, library, check):
        case = request['manifest']['sources'][0]['test_case_execution_id']
        calls.append(case)
        barrier.wait(timeout=5)
        if case == 'A':
            if cancel:
                cancelled.set()
            else:
                raise ValueError('synthetic native failure')
        deadline = time.monotonic()+5
        while not check() and time.monotonic() < deadline:
            time.sleep(.005)
        assert check(), 'sibling was not cancelled'
        stopped.set()
        raise InterruptedError('cooperative cancellation')
    monkeypatch.setattr(api, 'execute', execute)
    with pytest.raises(InterruptedError if cancel else RuntimeError) as error:
        match_versions(**batch, workers=2, cancelled=cancelled.is_set)
    assert stopped.is_set() and len(calls) == 2
    assert not list(batch['work_dir'].iterdir())
    if not cancel:
        assert 'case=' in str(error.value) and 'execution_id=' in str(error.value)
        assert isinstance(error.value.__cause__, ValueError)


@pytest.mark.parametrize('field,value', [('frame_id', True), ('thread_id', -1),
    ('start_ns', 1.5), ('end_ns', 2**63), ('frame_id', '41')])
def test_invalid_in_memory_values(batch, field, value):
    rows = copy.deepcopy(batch['target_frames']); rows[0][field] = value
    with pytest.raises(ValueError, match=field):
        validate_target_frames(rows, batch['target_root'])


def test_long_ints_relative_path_duplicates_and_escape(batch):
    row = dict(batch['target_frames'][0], start_ns=10**18, end_ns=10**18+1)
    row['trace_path'] = str(Path(row['trace_path']).relative_to(batch['target_root']))
    assert validate_target_frames([row], batch['target_root'])[0]['start_ns'] == 10**18
    with pytest.raises(ValueError, match='duplicate'):
        validate_target_frames([row, row], batch['target_root'])
    with pytest.raises(ValueError, match='escapes'):
        validate_target_frames([dict(row, trace_path='../outside.sys')], batch['target_root'])
    with pytest.raises(ValueError, match='start_ns < end_ns'):
        validate_target_frames([dict(row, end_ns=0)], batch['target_root'])


@pytest.mark.parametrize('workers', [0, -1, True, 1.5, 65])
def test_worker_validation(batch, workers):
    with pytest.raises(ValueError, match='workers'):
        match_versions(**batch, workers=workers)


@pytest.fixture
def library():
    path = os.environ.get('CODRAX_TEST_LIBRARY')
    if not path:
        pytest.skip('set CODRAX_TEST_LIBRARY to a host-built matching library')
    assert Path(path).is_file()
    return path


def test_actual_native_serial_parallel_parity(batch, library, monkeypatch):
    diagnostics = []
    original, spans, lock = api.execute, [], Lock()
    def measured(request, path, cancelled):
        start = time.perf_counter()
        try:
            return original(request, path, cancelled)
        finally:
            with lock:
                spans.append((start, time.perf_counter()))
    monkeypatch.setattr(api, 'execute', measured)
    started = time.perf_counter()
    serial = match_versions(**batch, workers=1, library_path=library)
    serial_s = time.perf_counter()-started
    spans.clear()
    started = time.perf_counter()
    for _ in range(3):
        parallel = match_versions(**batch, workers=3, library_path=library, on_diagnostics=diagnostics.append)
        assert parallel == serial and list(parallel) == list(serial)
    parallel_s = (time.perf_counter()-started)/3
    assert any(a < d and c < b for i,(a,b) in enumerate(spans) for c,d in spans[i+1:])
    print('native batch timings: serial=%.4fs parallel_mean=%.4fs; synthetic small capture only' % (serial_s, parallel_s))
    assert len(serial) == 16 and all(serial.values())
    # No cross-case/execution mapping, including two cases sharing execution A.
    for (target, frame), matched in serial.items():
        assert Path(target).parent.parent.name == Path(matched['trace_path']).parent.parent.name
    assert not list(batch['work_dir'].iterdir())


def test_excel_cli_matches_memory_api(batch, library, tmp_path):
    from openpyxl import Workbook
    book = Workbook(); sheet = book.active; sheet.title = 'target_janks'
    fields = ['trace_path', 'frame_id', 'start_ns', 'end_ns', 'thread_id']
    sheet.append(fields)
    for row in batch['target_frames']:
        sheet.append([str(row[f]) for f in fields])
    excel = tmp_path / 'janks.xlsx'; book.save(excel); book.close()
    frames = read_janks(excel, batch['target_root'])
    options = dict(batch, target_frames=frames)
    expected = match_versions(**options, library_path=library, workers=2)
    command = [sys.executable, '-B', str(Path(__file__).resolve().parents[1]/'run.py'),
        '--input-excel', str(excel), '--target-root', str(batch['target_root']),
        '--baseline-root', str(batch['baseline_root']), '--tool-dir', str(batch['tool_dir']),
        '--work-dir', str(batch['work_dir']), '--library-path', library, '--workers', '2']
    completed = subprocess.run(command, capture_output=True, text=True, check=True)
    observed = {tuple(json.loads(k)):v for k,v in json.loads(completed.stdout).items()}
    assert observed == expected
    assert not list(batch['work_dir'].iterdir())


def test_missing_baseline_is_unmatched(batch, monkeypatch):
    discover = api.discover
    monkeypatch.setattr(api, 'discover', lambda root, side, *args:
                        [] if side == 'baseline' else discover(root, side, *args))
    def unexpected(*args):
        raise AssertionError('native execute must not run without baseline')
    monkeypatch.setattr(api, 'execute', unexpected)
    diagnostics = []
    result = match_versions(**batch, workers=3, on_diagnostics=diagnostics.append)
    assert len(result) == 16 and all(v is None for v in result.values())
    assert all(g['reason'] == 'baseline_execution_not_found' for g in diagnostics[0]['groups'])
    assert not list(batch['work_dir'].iterdir())


def test_actual_native_failure_cleanup(batch, library, monkeypatch):
    original = api.execute
    def broken(request, path, cancelled):
        request = dict(request, target_janks=[dict(request['target_janks'][0], thread_id=-1)])
        return original(request, path, cancelled)
    monkeypatch.setattr(api, 'execute', broken)
    with pytest.raises(RuntimeError, match='case=.*execution_id=') as error:
        match_versions(**batch, workers=2, library_path=library)
    assert 'invalid source/thread/frame' in str(error.value)
    assert error.value.__cause__ is not None
    assert not list(batch['work_dir'].iterdir())


def test_sys_export_remains_available(batch, library, tmp_path):
    from codrax_frame_matcher import export_trace_text
    output = tmp_path / 'selection.ftrace'
    result = export_trace_text(batch['target_frames'][0]['trace_path'],
                               [(1_000_000_000, 1_500_000_000)], output, library_path=library)
    assert result['written_events'] == 8
    assert 'Choreographer#doFrame' in output.read_text('utf-8')
