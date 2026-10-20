import io
from threading import Event

from perfsage.vnext import importer
from perfsage.vnext.scan_progress import ScanProgress


def test_side_progress_counts_failures_and_keeps_active_file():
    stream=io.StringIO()
    with ScanProgress(['target','target','baseline'],stream=stream) as progress:
        progress.begin(0,'slow.ftrace','target')
        progress.begin(1,'fast.ftrace','target')
        progress.finish(1,'target')
        progress.begin(2,'base.ftrace','baseline')
        progress.finish(2,'baseline',failed=True)
        assert '目标 已扫描 1/2' in stream.getvalue()
        assert '基线 已扫描 1/1 | 失败/不支持 1' in stream.getvalue()
        assert 'slow.ftrace' in stream.getvalue()
        progress.finish(0,'target')
    assert progress.stop.is_set() and not progress.thread.is_alive()
    assert '目标 已扫描 2/2' in stream.getvalue()


def test_scan_progress_preserves_input_order_and_source_identity(tmp_path,capsys,monkeypatch):
    target=tmp_path/'target.ftrace';baseline=tmp_path/'base.ftrace'
    line='app-42 [000] .... 1.000000: tracing_mark_write: B|42|draw\n'
    target.write_text(line);baseline.write_text(line)
    original=importer.digest
    baseline_done=Event()
    def digest(path):
        if path==target:assert baseline_done.wait(5)
        else:baseline_done.set()
        return original(path)
    monkeypatch.setattr(importer,'digest',digest)
    rows=importer.scan([target,baseline],sides={str(baseline.resolve()):'baseline'},workers=2)
    assert [r.path for r in rows]==[str(target.resolve()),str(baseline.resolve())]
    assert [r.side for r in rows]==['target','baseline']
    assert rows[0].sha256==rows[1].sha256==original(target)
    output=capsys.readouterr()
    assert output.out==''
    assert '目标 已扫描 1/1' in output.err and '基线 已扫描 1/1' in output.err


def test_heartbeat_without_any_completed_file():
    class Stream(io.StringIO):
        def write(self, text):
            result=super().write(text)
            if self.getvalue().count('扫描中')>=2:heard.set()
            return result
    heard=Event();stream=Stream()
    with ScanProgress(['target'],stream=stream,heartbeat_seconds=.01) as progress:
        progress.begin(0,'large.ftrace','target')
        assert heard.wait(2)
        assert '目标 已扫描 0/1' in stream.getvalue() and 'large.ftrace' in stream.getvalue()


def test_progress_stops_heartbeat_on_failure():
    import pytest
    with pytest.raises(RuntimeError):
        with ScanProgress(['baseline'],stream=io.StringIO()) as progress:
            raise RuntimeError('failed scan')
    assert not progress.thread.is_alive()
