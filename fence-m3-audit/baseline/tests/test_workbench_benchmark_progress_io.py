"""Progress-only retry behavior and actual Windows CRT sharing checks."""
import errno
import importlib.util
import json
import os
from pathlib import Path
import statistics
import threading
import time
from types import SimpleNamespace

import pytest


def module():
    spec=importlib.util.spec_from_file_location('progress_only_staged',Path(__file__).resolve().parents[1]/'scripts/workbench_benchmark.py')
    value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value


def denial(path,code=5,*,replacement=True):
    exc=PermissionError(errno.EACCES,'synthetic replacement denial')
    exc.winerror=code;exc.filename=str(path.with_suffix(path.suffix+'.tmp'))
    exc.filename2=str(path) if replacement else None
    return exc


def test_retry_is_six_windows_exact_progress_replacements_with_155ms_max_backoff(tmp_path,monkeypatch):
    b=module();monkeypatch.setattr(b,'os',SimpleNamespace(name='nt'))
    path=tmp_path/'progress.json';error=denial(path);calls=[];sleeps=[]
    def write(*args):calls.append(args);raise error
    monkeypatch.setattr(b,'_write',write);monkeypatch.setattr(b,'time',SimpleNamespace(sleep=sleeps.append))
    with pytest.raises(PermissionError) as caught:b._write_progress(path,{'phase':'next'})
    assert caught.value is error and len(calls)==6
    assert sleeps==[.005,.01,.02,.04,.08] and sum(sleeps)==.155


@pytest.mark.parametrize('reason',('posix','wrong_code','write_denial','wrong_source','wrong_destination','wrong_output'))
def test_other_permissions_platforms_or_paths_are_not_retried(tmp_path,monkeypatch,reason):
    b=module();monkeypatch.setattr(b,'os',SimpleNamespace(name='nt'))
    path=tmp_path/('result.json' if reason=='wrong_output' else 'progress.json');error=denial(path)
    if reason=='posix':monkeypatch.setattr(b,'os',SimpleNamespace(name='posix'))
    elif reason=='wrong_code':error.winerror=33
    elif reason=='write_denial':error.filename2=None
    elif reason=='wrong_source':error.filename=str(tmp_path/'other.tmp')
    elif reason=='wrong_destination':error.filename2=str(tmp_path/'other.json')
    calls=[];sleeps=[]
    def write(*args):calls.append(args);raise error
    monkeypatch.setattr(b,'_write',write);monkeypatch.setattr(b,'time',SimpleNamespace(sleep=sleeps.append))
    with pytest.raises(PermissionError) as caught:b._write_progress(path,{'phase':'next'})
    assert caught.value is error and len(calls)==1 and not sleeps


@pytest.mark.parametrize('error',(OSError(errno.EIO,'IO failure'),MemoryError('allocation'),KeyboardInterrupt()))
def test_non_target_errors_and_cancellation_propagate(tmp_path,monkeypatch,error):
    b=module();calls=[]
    def write(*args):calls.append(args);raise error
    monkeypatch.setattr(b,'_write',write)
    with pytest.raises(type(error)) as caught:b._write_progress(tmp_path/'progress.json',{})
    assert caught.value is error and len(calls)==1


def test_cancel_during_progress_backoff_is_not_swallowed(tmp_path,monkeypatch):
    b=module();monkeypatch.setattr(b,'os',SimpleNamespace(name='nt'))
    path=tmp_path/'progress.json';calls=[]
    def write(*args):calls.append(args);raise denial(path)
    def cancel(_):raise KeyboardInterrupt('cancel during progress retry')
    monkeypatch.setattr(b,'_write',write);monkeypatch.setattr(b,'time',SimpleNamespace(sleep=cancel))
    with pytest.raises(KeyboardInterrupt,match='cancel during progress retry'):b._write_progress(path,{})
    assert len(calls)==1


@pytest.mark.skipif(os.name!='nt',reason='requires real Windows CRT sharing')
def test_real_crt_reader_reproduces_denial_then_release_allows_progress_publish(tmp_path):
    b=module();path=tmp_path/'progress.json';b._write(path,{'phase':'previous'})
    reader=path.open('r',encoding='utf-8')
    try:
        with pytest.raises(PermissionError) as error:b._write(path,{'phase':'blocked'})
        assert error.value.winerror in (5,32)
        release=threading.Timer(.025,reader.close);release.start()
        start=time.perf_counter();b._write_progress(path,{'phase':'next'});elapsed=time.perf_counter()-start
        release.join(5);assert not release.is_alive()
        assert elapsed>=.015
        assert json.loads(path.read_text(encoding='utf-8'))=={'phase':'next'}
    finally:reader.close()


@pytest.mark.skipif(os.name!='nt',reason='requires real Windows sharing')
def test_persistent_real_held_reader_fails_in_six_attempts_and_keeps_previous_progress(tmp_path,monkeypatch):
    b=module();path=tmp_path/'progress.json';b._write(path,{'phase':'previous'});calls=[];write=b._write
    def observed(*args):calls.append(args);return write(*args)
    monkeypatch.setattr(b,'_write',observed)
    with path.open('r',encoding='utf-8') as reader:
        start=time.perf_counter()
        with pytest.raises(PermissionError) as error:b._write_progress(path,{'phase':'next'})
        elapsed=time.perf_counter()-start
        assert len(calls)==6 and error.value.winerror in (5,32) and elapsed>=.14
        assert json.loads(reader.read())=={'phase':'previous'}


@pytest.mark.skipif(os.name!='nt',reason='requires Windows file attribute denial')
def test_persistent_readonly_file_is_still_a_failure_not_a_race_success(tmp_path):
    import ctypes
    from ctypes import wintypes
    b=module();path=tmp_path/'progress.json';b._write(path,{'phase':'previous'})
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    set_attributes=k.SetFileAttributesW;set_attributes.argtypes=(wintypes.LPCWSTR,wintypes.DWORD);set_attributes.restype=wintypes.BOOL
    assert set_attributes(str(path),1)
    try:
        with pytest.raises(PermissionError) as error:b._write_progress(path,{'phase':'next'})
        assert error.value.winerror==5 and json.loads(path.read_text(encoding='utf-8'))=={'phase':'previous'}
    finally:assert set_attributes(str(path),0x80)


@pytest.mark.skipif(os.name!='nt',reason='requires real Windows 20ms progress stress')
def test_same_20ms_sampler_stress_and_bounded_retry_cost(tmp_path,tmp_path_factory):
    b=module();runs=[]
    for name,write in (('original',b._write),('bounded_progress',b._write_progress)):
        path=tmp_path/name/'progress.json';b._write(path,{'phase':-1})
        stop=threading.Event();started=threading.Event();samples=[];read_errors=[]
        def sample():
            started.set()
            while not stop.is_set():
                phase='startup'
                try:phase=json.loads(path.read_text(encoding='utf-8'))['phase']
                except (OSError,ValueError) as exc:read_errors.append(type(exc).__name__)
                samples.append(phase);time.sleep(.02)
        reader=threading.Thread(target=sample,daemon=True);reader.start();assert started.wait(5)
        failures=[];start=time.perf_counter()
        try:
            for value in range(5000):
                try:write(path,{'phase':value})
                except PermissionError as exc:failures.append(dict(winerror=exc.winerror,index=value))
        finally:stop.set();reader.join(5)
        elapsed=time.perf_counter()-start
        assert not reader.is_alive() and samples
        assert all(value=='startup' or type(value) is int and -1<=value<5000 for value in samples)
        if name=='bounded_progress':
            assert not failures
            assert json.loads(path.read_text(encoding='utf-8'))=={'phase':4999}
        runs.append(dict(writer=name,writes_attempted=5000,replace_failures=failures,read_errors=read_errors,
            samples=len(samples),elapsed_seconds=elapsed,sampler_idle_seconds=.02))
    costs=[]
    for name,write in (('original',b._write),('bounded_progress',b._write_progress)):
        path=tmp_path/('cost-'+name)/'progress.json';durations=[]
        for number in range(500):
            start=time.perf_counter();write(path,{'phase':number});durations.append(time.perf_counter()-start)
        costs.append(dict(writer=name,count=len(durations),median_seconds=statistics.median(durations),
            p95_seconds=sorted(durations)[474],total_seconds=sum(durations)))
    (tmp_path_factory.getbasetemp()/'progress-stress.json').write_text(json.dumps(dict(schema='progress-specific-windows-retry/1',
        stress=runs,no_contention_write_cost=costs,max_backoff_seconds_per_publication=.155,
        attempts=6,native_executions=0,
        timing='Progress writes precede existing phase timers; parent end-to-end time includes any backoff. No parsed stage is renamed or improved by this IO fix.',
        caveat='Random original stress can miss a race; separately held original CRT reader deterministically reproduces it. This does not prove the sole cause of original production WinError5.'),indent=2)+'\n',encoding='utf-8')
