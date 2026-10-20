"""Directory IO concurrency and admission invariants, without real shared data."""
import threading
from pathlib import Path

import pytest

from perfsage.workbench import input_scan
from perfsage.workbench.contracts import WorkbenchError


def test_directory_scan_overlaps_io_and_preserves_order_and_counts(tmp_path,monkeypatch):
    for name in ('a','b'):
        directory=tmp_path/name
        directory.mkdir()
        (directory/'one.sys').write_bytes(b'trace')
        (directory/'notes.txt').write_text('ignored')
    ignored=tmp_path/'outputs'
    ignored.mkdir()
    (ignored/'hidden.sys').write_bytes(b'ignored')
    original=input_scan.os.scandir
    barrier=threading.Barrier(2)
    def overlapping(path):
        if Path(path).name in ('a','b'):barrier.wait(timeout=5)
        return original(path)
    monkeypatch.setattr(input_scan.os,'scandir',overlapping)
    progress=[]
    rows=input_scan.scan_input(tmp_path,2,lambda:False,
        lambda *values:progress.append(values),filter_trace_entries=True)
    assert [str(path.relative_to(tmp_path)) for path,_ in rows]==[
        str(Path('a/one.sys')),str(Path('b/one.sys'))]
    assert progress[-1][:2]==(3,4)
    assert all(a[0]<=b[0] and a[1]<=b[1] for a,b in zip(progress,progress[1:]))


def test_discovery_reuses_direntry_stat(tmp_path,monkeypatch):
    path=tmp_path/'one.sys'
    path.write_bytes(b'trace')
    original_stat,original_lstat=Path.stat,Path.lstat
    def forbidden_stat(self,*args,**kwargs):
        if self==path:raise AssertionError('leaf must reuse DirEntry stat')
        return original_stat(self,*args,**kwargs)
    def forbidden_lstat(self,*args,**kwargs):
        if self==path:raise AssertionError('leaf must reuse DirEntry stat')
        return original_lstat(self,*args,**kwargs)
    monkeypatch.setattr(Path,'stat',forbidden_stat)
    monkeypatch.setattr(Path,'lstat',forbidden_lstat)
    rows=input_scan.scan_input(tmp_path,2,lambda:False,lambda *args:None)
    assert rows[0][0]==path and rows[0][1].st_size==5


def test_scan_rejects_directory_mutation_and_honors_cancellation(tmp_path,monkeypatch):
    original=input_scan.fingerprint
    calls=[]
    def changed(info):
        calls.append(info)
        return [len(calls)]
    monkeypatch.setattr(input_scan,'fingerprint',changed)
    with pytest.raises(WorkbenchError,match='input_changed'):
        input_scan.scan_input(tmp_path,2,lambda:False,lambda *args:None)
    monkeypatch.setattr(input_scan,'fingerprint',original)
    with pytest.raises(WorkbenchError,match='cancelled') as caught:
        input_scan.scan_input(tmp_path,2,lambda:True,lambda *args:None)
    assert caught.value.retryable
