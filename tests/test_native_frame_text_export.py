import logging
import re

import pytest

from perfsage.native_trace_text import export_frame_window, export_window


def _event(stamp_ms, name):
    return f'worker-123 (  123) [000] .... {stamp_ms // 1000}.{stamp_ms % 1000:03d}000: tracing_mark_write: B|123|{name}\r\n'


def test_ordered_frame_clip_matches_full_export(tmp_path, caplog):
    source = tmp_path / 'ordered.ftrace'
    rows = [_event(i, f'event{i}') for i in range(1, 12000)]
    rows[5899] += _event(5900, 'same-boundary')
    rows[5999] += '# CPU: 0\r\n'
    rows[6300] += _event(6301, 'outside')
    source.write_bytes(('# tracer: nop\r\n#\r\n' + ''.join(rows)).encode())
    trace = dict(path=source, format='text_ftrace')
    cold, fast, oracle = (tmp_path / name for name in ('cold', 'fast', 'oracle'))
    with caplog.at_level(logging.INFO):
        export_frame_window(trace, cold, 1_000_000_000, 1_100_000_000)
        result = export_frame_window(trace, fast, 6_100_000_000, 6_101_000_000)
    expected = export_window(trace, oracle, 5_900_000_000, 6_301_000_000)
    assert result == expected
    assert fast.read_bytes() == oracle.read_bytes()
    assert b'same-boundary' in fast.read_bytes()
    assert b'outside' not in fast.read_bytes()
    assert 'mode=full_scan order_proven=True' in caplog.text
    assert 'mode=timestamp_seek order_proven=True' in caplog.text
    measured = re.search(r'mode=timestamp_seek .*source_bytes_examined=(\d+)', caplog.text)
    assert int(measured[1]) < source.stat().st_size // 2


@pytest.mark.parametrize('tail', [_event(6000, 'out-of-order'), 'unrecognized record\n'])
def test_a_changed_file_needs_a_new_proof(tmp_path, caplog, tail):
    source = tmp_path / 'replaced.ftrace'
    rows = [_event(i, f'event{i}') for i in range(1, 12000)]
    source.write_bytes(('# tracer: nop\n' + ''.join(rows)).encode())
    trace = dict(path=source, format='text_ftrace')
    with caplog.at_level(logging.INFO):
        export_frame_window(trace, tmp_path / 'initial', 6_000_000_000, 6_001_000_000)
        with source.open('ab') as stream:
            stream.write(tail.encode())
        caplog.clear()
        for name in ('first', 'second'):
            actual = tmp_path / name
            result = export_frame_window(trace, actual, 6_000_000_000, 6_001_000_000)
            expected = tmp_path / 'expected'
            assert result == export_window(trace, expected, 5_800_000_000, 6_201_000_000)
            assert actual.read_bytes() == expected.read_bytes()
    assert caplog.text.count('mode=full_scan order_proven=False') == 2
    assert 'mode=timestamp_seek' not in caplog.text
