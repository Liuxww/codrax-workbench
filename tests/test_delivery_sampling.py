"""Slow resource observation must not multiply inside native cancellation polls."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock

import pytest

from perfsage.vnext import delivery_control as delivery


@pytest.fixture(autouse=True)
def close_observers(monkeypatch):
    created=[];factory=delivery.computation_check
    def tracked(*args,**kwargs):
        value=factory(*args,**kwargs);created.append(value);return value
    monkeypatch.setattr(delivery,'computation_check',tracked)
    yield
    for value in created:
        if hasattr(value,'close'):value.close()


def configured(monkeypatch, tmp_path, sample, clock, cancel=lambda: None, policy=None):
    import perfsage.parse_admission as admission
    monkeypatch.setattr(admission, 'settings', lambda *a, **k: dict(memory_bytes=100, root_pid=42))
    monkeypatch.setattr(admission, 'memory_sample', sample)
    monkeypatch.setattr(delivery, 'monotonic', lambda: clock[0])
    return delivery.computation_check(cancel, tmp_path, 31, policy or {})


def test_slow_sampling_never_overlaps_across_native_pollers(tmp_path, monkeypatch):
    clock=[0.0];entered=Event();release=Event();guard=Lock()
    state=dict(calls=0,active=0,peak=0)
    def sample(pid):
        assert pid==42
        with guard:
            state['calls']+=1;call=state['calls'];state['active']+=1
            state['peak']=max(state['peak'],state['active'])
        try:
            if call==2:
                entered.set();assert release.wait(5)
            return 10, 1000
        finally:
            with guard:state['active']-=1
    check=configured(monkeypatch,tmp_path,sample,clock)
    check()  # The initial admission gets a real budget observation.
    clock[0]=0.6
    with ThreadPoolExecutor(max_workers=8) as pool:
        owner=pool.submit(check)
        try:
            assert entered.wait(2)
            clock[0]=1.2  # The existing 0.5-second deadline has expired mid-scan.
            for future in [pool.submit(check) for _ in range(7)]:future.result(timeout=2)
            assert state['calls']==2
            assert state['peak']==1
        finally:
            release.set();owner.result(timeout=2)


def test_next_sample_interval_begins_when_slow_scan_finishes(tmp_path, monkeypatch):
    clock=[0.0];calls=[]
    def sample(pid):
        calls.append(pid);clock[0]+=2.0
        return 10,1000
    check=configured(monkeypatch,tmp_path,sample,clock)
    check();assert len(calls)==1
    clock[0]=2.1;check();assert len(calls)==1
    clock[0]=2.5;check();check.finish();assert len(calls)==2


def test_cancel_is_not_blocked_by_another_threads_resource_scan(tmp_path, monkeypatch):
    from perfsage import native_unit
    clock=[0.0];entered=Event();release=Event();cancelled=Event();calls=[]
    def sample(pid):
        calls.append(pid)
        if len(calls)==2:entered.set();assert release.wait(5)
        return 10,1000
    def cancel():
        if cancelled.is_set():raise native_unit.NativeUnitCancelled('controlled user cancellation')
    check=configured(monkeypatch,tmp_path,sample,clock,cancel)
    check();clock[0]=0.6
    with ThreadPoolExecutor(max_workers=1) as pool:
        owner=pool.submit(check)
        try:
            assert entered.wait(2);cancelled.set();clock[0]=1.2
            with pytest.raises(native_unit.NativeUnitCancelled):check()
            assert len(calls)==2
        finally:
            cancelled.clear();release.set();owner.result(timeout=2)


@pytest.mark.parametrize('used,available,stop',[(89,1000,False),(90,1000,True),(91,1000,True),(1,0,True)])
def test_memory_limit_and_headroom_metric_are_unchanged(tmp_path,monkeypatch,used,available,stop):
    check=configured(monkeypatch,tmp_path,lambda pid:(used,available),[0.0])
    if stop:
        with pytest.raises(delivery.DeliveryCutoffReached) as error:check()
        assert error.value.reason=='memory_pressure'
    else:check()


def test_sampling_error_releases_ownership_and_preserves_cause(tmp_path,monkeypatch):
    calls=[]
    def sample(pid):
        calls.append(pid)
        if len(calls)==1:raise OSError('controlled USS observation failure')
        return 10,1000
    check=configured(monkeypatch,tmp_path,sample,[0.0])
    with pytest.raises(OSError,match='controlled USS'):check()
    check();assert len(calls)==2


def test_poll_without_memory_budget_still_checks_cancel_and_deadline(tmp_path,monkeypatch):
    import perfsage.parse_admission as admission
    monkeypatch.setattr(admission,'settings',lambda *a,**k:{})
    def unexpected(*args):raise AssertionError('no configured budget requires no USS walk')
    monkeypatch.setattr(admission,'memory_sample',unexpected)
    calls=[];check=delivery.computation_check(lambda:calls.append(True),tmp_path,31,{})
    check();assert calls


def test_cancel_during_slow_scan_is_checked_before_return(tmp_path,monkeypatch):
    from perfsage import native_unit
    cancelled=Event()
    def cancel():
        if cancelled.is_set():raise native_unit.NativeUnitCancelled('cancelled during USS walk')
    def sample(pid):
        cancelled.set();return 10,1000
    check=configured(monkeypatch,tmp_path,sample,[0.0],cancel)
    with pytest.raises(native_unit.NativeUnitCancelled,match='during USS'):check()


def test_deadline_during_slow_scan_is_checked_before_return(tmp_path,monkeypatch):
    wall=[9.0]
    monkeypatch.setattr(delivery,'time',lambda:wall[0])
    def sample(pid):
        wall[0]=11.0;return 10,1000
    check=configured(monkeypatch,tmp_path,sample,[0.0],policy=dict(cutoff=10.0))
    with pytest.raises(delivery.DeliveryCutoffReached) as error:check()
    assert error.value.reason=='delivery_deadline'


def test_poll_starting_periodic_walk_does_not_wait_for_it(tmp_path,monkeypatch):
    clock=[0.];entered=Event();release=Event();finished=Event();calls=[]
    def sample(pid):
        calls.append(pid)
        if len(calls)==2:
            entered.set();assert release.wait(5);finished.set()
        return 10,1000
    check=configured(monkeypatch,tmp_path,sample,clock);check();clock[0]=.6
    with ThreadPoolExecutor(max_workers=1) as callback:
        caller=callback.submit(check)
        try:
            assert entered.wait(2)
            caller.result(timeout=.25)
            assert not finished.is_set()
            for _ in range(32):check()
            assert calls==[42,42]
        finally:release.set();caller.result(timeout=2)
    check.finish()


def test_pending_memory_pressure_is_authoritative_before_reduction(tmp_path,monkeypatch,caplog):
    clock=[0.];entered=Event();release=Event();calls=[]
    def sample(pid):
        calls.append(pid)
        if len(calls)==2:
            entered.set();assert release.wait(5);return 90,1000
        return 10,1000
    check=configured(monkeypatch,tmp_path,sample,clock);check();clock[0]=.6;check()
    try:
        assert entered.wait(2);check()  # No replacement sample or optimistic metric.
    finally:release.set()
    with pytest.raises(delivery.DeliveryCutoffReached) as caught:check.finish()
    assert caught.value.reason=='memory_pressure'
    assert 'cutoff_bytes=90' in str(caught.value)
    assert any('stage=delivery_memory_settle status=failed' in message for message in caplog.messages)
    for _ in range(8):
        with pytest.raises(delivery.DeliveryCutoffReached):check()
    assert calls==[42,42]


def test_async_sampler_failure_preserves_original_error_and_can_retry(tmp_path,monkeypatch):
    clock=[0.];calls=[]
    def sample(pid):
        calls.append(pid)
        if len(calls)==2:raise OSError('periodic USS failed')
        return 10,1000
    check=configured(monkeypatch,tmp_path,sample,clock);check();clock[0]=.6;check()
    with pytest.raises(OSError,match='periodic USS failed'):check.finish()
    check();check.finish();assert len(calls)==3


def test_close_joins_the_single_owned_walk(tmp_path,monkeypatch):
    clock=[0.];entered=Event();release=Event();finished=Event();calls=[]
    def sample(pid):
        calls.append(pid)
        if len(calls)==2:
            entered.set();assert release.wait(5);finished.set()
        return 10,1000
    check=configured(monkeypatch,tmp_path,sample,clock);check();clock[0]=.6;check()
    with ThreadPoolExecutor(max_workers=1) as cleanup:
        try:
            assert entered.wait(2);closed=cleanup.submit(check.close)
            assert not closed.done()
        finally:release.set()
        closed.result(timeout=2)
    assert finished.is_set()
    assert not any(thread.is_alive() for thread in check.pool._threads)
    with pytest.raises(RuntimeError,match='closed'):check()


def test_deadline_remains_responsive_while_periodic_walk_is_pending(tmp_path,monkeypatch):
    wall=[1.];clock=[0.];entered=Event();release=Event();calls=[]
    monkeypatch.setattr(delivery,'time',lambda:wall[0])
    def sample(pid):
        calls.append(pid)
        if len(calls)==2:entered.set();assert release.wait(5)
        return 10,1000
    check=configured(monkeypatch,tmp_path,sample,clock,policy=dict(cutoff=10.))
    check();clock[0]=.6;check()
    try:
        assert entered.wait(2);wall[0]=11.
        with pytest.raises(delivery.DeliveryCutoffReached) as caught:check()
        assert caught.value.reason=='delivery_deadline'
    finally:release.set()


def test_finish_does_not_launch_an_extra_memory_observation(tmp_path,monkeypatch):
    calls=[];clock=[0.]
    def sample(pid):calls.append(pid);return 10,1000
    check=configured(monkeypatch,tmp_path,sample,clock)
    check();clock[0]=10.;check.finish()
    assert calls==[42] and check.pool is None


def test_timeout_from_sampler_is_not_treated_as_a_future_wait_timeout(tmp_path,monkeypatch):
    calls=[];clock=[0.]
    def sample(pid):
        calls.append(pid)
        if len(calls)==2:raise TimeoutError('OS USS observation timed out')
        return 10,1000
    check=configured(monkeypatch,tmp_path,sample,clock)
    check();clock[0]=.6;check()
    with pytest.raises(TimeoutError,match='OS USS'):check.finish()


def test_run_without_budget_never_creates_an_observer_thread(tmp_path,monkeypatch):
    import perfsage.parse_admission as admission
    monkeypatch.setattr(admission,'settings',lambda *args,**kwargs:{})
    check=delivery.computation_check(lambda:None,tmp_path,31,{})
    with check:
        for _ in range(32):check()
        check.finish()
    assert check.pool is None and check.closed
