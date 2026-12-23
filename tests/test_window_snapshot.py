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


@pytest.mark.parametrize('window', [200, 500])
def test_sys_snapshot_replays_reordered_pages_without_reopening(tmp_path, window):
    from test_native_window_facts import request
    from test_sys_native_facts import capture, sw

    value = request(tmp_path, False)
    value.update(frame_fact_window_ms=window)
    path = Path(value['input_assets'][0]['path'])
    # More than two 2 MiB lookahead batches. The late physical page at
    # timestamp zero forces a global sort. Equal stamps retain source order.
    events = [(i * 1000, 'cpu_frequency', 2, dict(state=1000000, cpu_id=1))
              for i in range(1, 1050)]
    events.extend([
        (0, 'sched_switch', 1, sw(0, 1)),
        (1_000_000_000, 'print', 1, dict(buf='B|1|Choreographer#doFrame 42')),
        (1_000_000_000, 'print', 1, dict(buf='B|1|Work')),
        (1_079_000_000, 'print', 1, dict(buf='E')),
        (1_080_000_000, 'print', 1, dict(buf='E')),
        (1_200_000_000, 'sched_switch', 1, sw(1, 0, 'S')),
        (3_000_000_000, 'cpu_frequency', 1, dict(state=1000000, cpu_id=0)),
    ])
    capture(path, events, cpus=[i % 2 for i in range(1049)] + [0] * 7,
            names={1: 'com.example.app', 2: 'RenderThread'}, processes={1: 1, 2: 1})
    expected = semantic_analysis(native_unit.execute(value))
    assert expected['status'] == 'succeeded' and expected['findings']
    data = path.read_bytes()
    inputs = native_unit.ConsumableInputs()
    inputs.append(native_unit.Snapshot(BytesIO(data), len(data), lambda: None))
    path.unlink()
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


@pytest.mark.parametrize('local_sys',[False,True])
def test_parallel_snapshot_waits_for_both_reads_and_preserves_order(tmp_path, monkeypatch, local_sys):
    from contextlib import contextmanager
    from threading import Barrier
    from perfsage.source_identity import immutable_identity, fingerprint, KIND, LOCAL_KIND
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
        if local_sys:row['format']='openharmony_sys'
        identity = immutable_identity(path, 'test', fingerprint(path.stat()),kind=LOCAL_KIND if local_sys else KIND)
        row.update(file_identity=identity, sha256=identity['key'], size_bytes=size)
    job['request']['manifest']['sources'] = sources
    owner = WorkingSetPrefetch(run, [job], 2, lambda: None, lambda job: True)
    owner.prefer_buffer(job)
    meet = Barrier(2)
    opened = []
    consumed = {}
    original = owner._open_buffer

    @contextmanager
    def overlapping(row):
        with original(row) as stream:
            opened.append(stream)
            meet.wait(timeout=10)
            yield stream
            consumed[row['source_id']]=stream.tell()

    monkeypatch.setattr(owner, '_open_buffer', overlapping)
    with owner, ExitStack() as lease:
        wait_ready(owner, job)
        rows, inputs = owner.read_buffers(job, reservation=sum(sizes),
                                          max_trace_bytes=max(sizes), cancelled=lambda: False,stream_lease=lease)
        assert [r['source_id'] for r in rows] == [r['source_id'] for r in sources]
        assert all(isinstance(item, native_unit.Snapshot) for item in inputs)
        assert list(map(len, inputs)) == sizes
        assert len(opened) == 2 and all(stream.closed for stream in opened)
        assert consumed=={source['source_id']:source['size_bytes'] for source in sources}
