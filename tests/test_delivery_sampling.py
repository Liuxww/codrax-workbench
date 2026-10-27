"""Delivery checks must not turn memory soft limits into partial reports."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from perfsage.vnext import delivery_control as delivery


@pytest.mark.parametrize('used,available',[(89,1000),(90,1000),(91,1000),(101,1000),(1,0)])
def test_memory_observation_does_not_stop_or_spawn_delivery_sampling(tmp_path,monkeypatch,used,available):
    import perfsage.parse_admission as admission
    monkeypatch.setattr(admission,'settings',lambda *a,**k:dict(memory_bytes=100,root_pid=42))
    samples=[]
    def sample(pid):
        samples.append(pid)
        return used,available
    monkeypatch.setattr(admission,'memory_sample',sample)
    check=delivery.computation_check(lambda:None,tmp_path,31,{})
    try:
        check()
        with ThreadPoolExecutor(max_workers=8) as pool:
            for future in [pool.submit(check) for _ in range(64)]:future.result(timeout=2)
        check.finish()
        assert samples==[]
    finally:check.close()


def test_cancel_and_explicit_deadline_remain_authoritative(tmp_path,monkeypatch):
    from perfsage import native_unit
    wall=[9.];monkeypatch.setattr(delivery,'time',lambda:wall[0])
    cancelled=[False]
    def cancel():
        if cancelled[0]:raise native_unit.NativeUnitCancelled('controlled cancellation')
    check=delivery.computation_check(cancel,tmp_path,31,dict(cutoff=10.))
    try:
        check();wall[0]=11.
        with pytest.raises(delivery.DeliveryCutoffReached) as caught:check.finish()
        assert caught.value.reason=='delivery_deadline'
        cancelled[0]=True
        with pytest.raises(native_unit.NativeUnitCancelled,match='controlled cancellation'):check()
    finally:check.close()


def test_check_owns_no_resource_sampler_to_leave_on_exit(tmp_path):
    calls=[]
    with delivery.computation_check(lambda:calls.append(True),tmp_path,31,{}) as check:
        check();check.finish()
    assert calls
    check.close()
    with pytest.raises(RuntimeError,match='closed'):check()
