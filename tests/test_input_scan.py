"""Directory IO concurrency and admission invariants, without real shared data."""
import threading
from pathlib import Path

import pytest

from perfsage.workbench import input_scan
from perfsage.workbench.contracts import WorkbenchError


@pytest.mark.parametrize('filtered,shared,names',[
    (False,False,['notes.txt','plain.ftrace','inode.txt','case_stepinfo.txt','hitrace/a.sys','outputs/hitrace/hidden.sys']),
    (False,True,['inode.txt','case_stepinfo.txt','hitrace/a.sys','outputs/hitrace/hidden.sys']),
    (True,False,['plain.ftrace','inode.txt','hitrace/a.sys']),
    (True,True,['inode.txt','case_stepinfo.txt','hitrace/a.sys']),
])
def test_workbench_scan_flag_combinations_keep_master_semantics(tmp_path,filtered,shared,names):
    for name in ('notes.txt','plain.ftrace','inode.txt','case_stepinfo.txt','hitrace/a.sys','outputs/hitrace/hidden.sys'):
        path=tmp_path/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'fixture')
    rows=input_scan.scan_input(tmp_path,1,lambda:False,lambda *args:None,
        filter_trace_entries=filtered,shared_trace_directory=shared)
    assert [path for path,_ in rows]==sorted([tmp_path/name for name in names],key=lambda path:path.parts)


@pytest.mark.parametrize('trace_names', [None, {'upper.FTRACE'}])
def test_shared_scan_collects_direct_ftrace_with_selection_and_auxiliaries(tmp_path,trace_names):
    traces={'case/hitrace/one.sys','case/hitrace/two.ftrace','other/HITRACE/upper.FTRACE'}
    auxiliary={'case/inode/map.txt','case/case_stepinfo.txt'}
    excluded={'case/other.ftrace','case/hitrace/nested/deep.ftrace',
              'case/hitrace/other.trace','report/hitrace/noise.ftrace'}
    for name in traces|auxiliary|excluded:
        path=tmp_path/name
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(b'fixture')
    rows=input_scan.scan_input(tmp_path,2,lambda:False,lambda *args:None,
        filter_trace_entries=True,shared_trace_directory=True,trace_names=trace_names)
    expected=auxiliary|{name for name in traces if trace_names is None or Path(name).name in trace_names}
    assert {path.relative_to(tmp_path).as_posix() for path,_ in rows}==expected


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


def test_shared_scan_prunes_capture_noise_before_descent_or_leaf_stat(tmp_path,monkeypatch):
    from perfsage import directory_scan
    ignored={'eventlog','static','details','log','tmp','components','failjs','pid_info','report',
             'hilogs','record','result','jankbd'}
    pruned={tmp_path/name.upper() for name in ignored}|{tmp_path/'case'/'HiTrace'/'nested'}
    for directory in pruned:
        path=directory/'deep'/'hitrace'/'hidden.sys'
        path.parent.mkdir(parents=True);path.write_bytes(b'noise')
    kept=['case/HiTrace/one.sys','case/HiTrace/two.ftrace','case/inode.txt',
          'case/inode/log','case/inode/Record','case/CaseStepTime/case_stepinfo.txt']
    for name in kept:
        path=tmp_path/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(b'x')
    original_scandir,original_stat=directory_scan.os.scandir,directory_scan.os.stat
    original_lstat=Path.lstat
    def check(path):
        path=Path(path)
        assert path not in pruned and pruned.isdisjoint(path.parents)
    def scandir(path):check(path);return original_scandir(path)
    def stat(path,*args,**kwargs):check(path);return original_stat(path,*args,**kwargs)
    def lstat(path,*args,**kwargs):check(path);return original_lstat(path,*args,**kwargs)
    monkeypatch.setattr(directory_scan.os,'scandir',scandir)
    monkeypatch.setattr(directory_scan.os,'stat',stat)
    monkeypatch.setattr(Path,'lstat',lstat)
    diagnostics={}
    rows=input_scan.scan_input(tmp_path,4,lambda:False,lambda *args:None,
        filter_trace_entries=True,shared_trace_directory=True,diagnostics=diagnostics)
    assert {path.relative_to(tmp_path).as_posix() for path,_ in rows}==set(kept)
    assert diagnostics['ignored_names']==len(pruned)


def test_noise_pruning_does_not_change_explicit_or_legacy_scans(tmp_path):
    path=tmp_path/'report'/'hitrace'/'one.sys'
    path.parent.mkdir(parents=True);path.write_bytes(b'x')
    assert input_scan.scan_input(tmp_path,1,lambda:False,lambda *args:None,
        filter_trace_entries=True)[0][0]==path
    assert input_scan.scan_input(path,1,lambda:False,lambda *args:None,
        shared_trace_directory=True)[0][0]==path
