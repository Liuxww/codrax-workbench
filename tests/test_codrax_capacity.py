import threading
import time
import subprocess
import sys
import pytest
from perfsage.codrax_capacity import endpoint_slot
from perfsage.vnext.codrax_runner import CodraxCancelled


def test_endpoint_slots_shared_and_released(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path))
    endpoint=dict(path=str(tmp_path/'codrax'))
    entered=threading.Event();done=threading.Event()
    def waiting():
        with endpoint_slot(endpoint,capacity=1):entered.set()
        done.set()
    with endpoint_slot(endpoint,capacity=1):
        thread=threading.Thread(target=waiting);thread.start()
        assert not entered.wait(.2)
        with pytest.raises(CodraxCancelled):
            with endpoint_slot(endpoint,capacity=1,cancel_check=lambda:True):pass
    assert done.wait(3)
    thread.join()
    assert entered.is_set()


def test_independent_endpoints_and_no_service_scope(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path))
    with endpoint_slot(dict(path='a'),1):
        with endpoint_slot(dict(path='b'),1):pass
    monkeypatch.delenv('PERFSAGE_CODRAX_CAPACITY_DIR')
    with endpoint_slot(dict(path='a'),1):pass


def test_slots_are_cross_process(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path))
    code="from perfsage.codrax_capacity import endpoint_slot\nwith endpoint_slot(dict(path='shared'),1): print('entered',flush=True)"
    process=None
    try:
        with endpoint_slot(dict(path='shared'),1):
            process=subprocess.Popen([sys.executable,'-c',code],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            with pytest.raises(subprocess.TimeoutExpired):process.communicate(timeout=.4)
        stdout,stderr=process.communicate(timeout=8)
        assert process.returncode==0,stderr
        assert stdout.strip()==b'entered'
    finally:
        if process is not None and process.poll() is None:
            process.kill();process.communicate()
