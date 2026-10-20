"""Default-off business-field parity probe for Fence M2 release review.

Run as a subprocess with PERFSAGE_NATIVE_LIBRARY pointing at one DLL. It prints
only frozen business fields; no ledgers are enabled. The caller compares the two
JSON documents (M1 candidate2 vs Fence snapshot).
"""
import hashlib
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / 'source' / 'tests'))
sys.path.insert(0, str(Path(__file__).resolve().parent / 'source' / 'src'))

from test_native_fence_gap_endpoints import build_trace
from test_native_parallel_1_sources_scopes import _execute, _source
from test_native_presentation import database as frame_timeline_database


def fence_case(tmp):
    path = build_trace(tmp / 'parity.ftrace', with_buffers=True)
    source = _source('ledger', path, platform='guest',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    rows = [dict(row=2, source_id='ledger', kind='fence-gap', start_ms=1060, end_ms=1080,
                 platform='guest', thread_id=100, refresh_hz=60,
                 application_name='com.example.app')]
    return _execute(tmp, [source], kind='fence-gap', rows=rows)


def frame_case(tmp):
    path = frame_timeline_database(tmp / 'parity.db')
    source = _source('perfetto', path, format='trace_streamer_db', platform='aosp',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    return _execute(tmp, [source])


def main():
    case = sys.argv[1]
    output = Path(sys.argv[2])
    tmp = Path(tempfile.mkdtemp(prefix='fence-parity-'))
    analysis = (fence_case(tmp) if case == 'fence' else frame_case(tmp))['analysis']
    selected = {key: analysis.get(key) for key in
                ('frame_decision', 'explanation_coverage', 'details', 'findings',
                 'decisions', 'window_calculations')}
    output.write_text(json.dumps(selected, ensure_ascii=False, sort_keys=True, default=str),
                      encoding='utf-8')


if __name__ == '__main__':
    main()
