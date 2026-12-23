"""Private snapshots share the native indexed reader with open-file inputs."""
from contextlib import ExitStack
from io import BytesIO
from pathlib import Path

import pytest

from perfsage import native_unit
from test_shared_working_prefetch import semantic_analysis


@pytest.mark.parametrize('kind', ['sys', 'text'])
@pytest.mark.parametrize('window', [None, 200])
def test_snapshot_mixed_with_open_source_and_consumed_once(tmp_path, kind, window):
    if kind == 'sys':
        from test_native_window_facts import request
        from perfsage.sys_trace import FILE_HEADER, SEGMENT_HEADER
        value = request(tmp_path, True)
    else:
        from test_native_text_window_facts import request
        value = request(tmp_path, True, False)
    value.update(frame_fact_window_ms=window, execution_slots=2)
    target, baseline = (Path(asset['path']) for asset in value['input_assets'])
    data = target.read_bytes()
    if kind == 'text':
        data = (b'#' + b' ' * 8190 + b'\n') * 1024 + data
    else:
        # Evict the first blocks and start a segment across a block boundary.
        gap = 8 * 1024 * 1024 - FILE_HEADER.size - SEGMENT_HEADER.size - 3
        data = (data[:FILE_HEADER.size] + SEGMENT_HEADER.pack(32, gap) +
                bytes(gap) + data[FILE_HEADER.size:])
    target.write_bytes(data)
    expected = semantic_analysis(native_unit.execute(value))
    assert expected['status'] == 'succeeded' and expected['findings']

    class ShortReads(BytesIO):
        def readinto(self, dst):
            return super().readinto(dst[:8191])

    with ExitStack() as lease:
        inputs = native_unit.ConsumableInputs()
        with ShortReads(data) as stream:
            inputs.append(native_unit.Snapshot(stream, len(data), lambda: None))
            assert stream.tell() == len(data)
        target.unlink()
        stream = lease.enter_context(baseline.open('rb', buffering=0))
        inputs.append(native_unit.BlockInput(stream, baseline.stat().st_size))
        assert semantic_analysis(native_unit.execute(value, window_inputs=inputs)) == expected
        assert not inputs


def test_snapshot_short_read_cancel_and_retry():
    data = bytes(8 * 1024 * 1024 + 1)
    with pytest.raises(OSError, match='short staged Trace read'):
        native_unit.Snapshot(BytesIO(data), len(data) + 1, lambda: None)
    stream = BytesIO(data)

    def cancel_after_first_block():
        if stream.tell():
            raise native_unit.NativeUnitCancelled()

    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.Snapshot(stream, len(data), cancel_after_first_block)
    assert stream.tell() == len(data) - 1
    stream.seek(0)
    assert len(native_unit.Snapshot(stream, len(data), lambda: None)) == len(data)


def test_parallel_snapshot_waits_for_both_reads_and_preserves_order(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from threading import Barrier
    from perfsage.source_identity import immutable_identity, fingerprint
    from perfsage.vnext.case_working_set import WorkingSetPrefetch
    from test_shared_working_prefetch import jobs, wait_ready

    run = tmp_path / 'run'
    run.mkdir()
    job, = jobs(tmp_path / 'shared', 1, 2)
    sources = job['batch']['sources']
    job['request']['frame_fact_window_ms'] = 200
    sizes = [9 * 1024 * 1024, 9 * 1024 * 1024 + 1]
    for row, size in zip(sources, sizes):
        path = Path(row['path'])
        with path.open('ab') as stream:
            stream.truncate(size)
        identity = immutable_identity(path, 'shared', fingerprint(path.stat()))
        row.update(file_identity=identity, sha256=identity['key'], size_bytes=size)
    job['request']['manifest']['sources'] = sources
    owner = WorkingSetPrefetch(run, [job], 2, lambda: None, lambda job: True)
    owner.prefer_buffer(job)
    meet = Barrier(2)
    opened = []
    original = owner._open_buffer

    @contextmanager
    def overlapping(row):
        with original(row) as stream:
            opened.append(stream)
            meet.wait(timeout=10)
            yield stream

    monkeypatch.setattr(owner, '_open_buffer', overlapping)
    with owner:
        wait_ready(owner, job)
        rows, inputs = owner.read_buffers(job, reservation=sum(sizes),
                                          max_trace_bytes=max(sizes), cancelled=lambda: False)
        assert [r['source_id'] for r in rows] == [r['source_id'] for r in sources]
        assert all(isinstance(item, native_unit.Snapshot) for item in inputs)
        assert list(map(len, inputs)) == sizes
        assert len(opened) == 2 and all(stream.closed for stream in opened)
