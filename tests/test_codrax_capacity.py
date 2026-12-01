import threading
import time
import subprocess
import sys
import pytest
from perfsage.codrax_capacity import endpoint_slot


def test_pool_capacity_uses_admission_identities(tmp_path):
    from perfsage.codrax_capacity import endpoint_pool_capacity
    a=dict(path=str(tmp_path/'a'));b=dict(path=str(tmp_path/'b'))
    assert endpoint_pool_capacity([])==0
    assert endpoint_pool_capacity([a,dict(a,id='alias'),b])==2
    assert endpoint_pool_capacity([dict(a,capacity_key='shared'),dict(b,capacity_key='shared')])==1
    with pytest.raises(ValueError,match='positive integer'):endpoint_pool_capacity([a],0)


def test_dispatch_pause_preserves_held_slot_and_resume_reaches_waiting_process(tmp_path,monkeypatch):
    from perfsage.codrax_capacity import endpoint_key,endpoint_pool_slot,set_endpoint_dispatch
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path))
    endpoint=dict(path='managed')
    alternative=dict(path='alternative')
    key=endpoint_key(endpoint)
    with endpoint_slot(endpoint,1):
        set_endpoint_dispatch(tmp_path,key,False)
        with endpoint_pool_slot([endpoint,alternative],blocking=False) as selected:
            assert selected==alternative
        with endpoint_pool_slot([endpoint],blocking=False) as selected:
            assert selected is None
        with endpoint_slot(endpoint,2,blocking=False) as acquired:
            assert acquired is False
        code=("from perfsage.codrax_capacity import endpoint_pool_slot\n"
              "print('waiting',flush=True)\n"
              "with endpoint_pool_slot([dict(path='managed')], capacity=2): print('resumed',flush=True)")
        with subprocess.Popen([sys.executable,'-c',code],stdout=subprocess.PIPE,stderr=subprocess.PIPE) as process:
            try:
                assert process.stdout.readline().strip()==b'waiting'
                with pytest.raises(subprocess.TimeoutExpired):process.communicate(timeout=.4)
                set_endpoint_dispatch(tmp_path,key,True)
                stdout,stderr=process.communicate(timeout=60)
                assert process.returncode==0,stderr
                assert stdout.strip()==b'resumed'
                with endpoint_slot(endpoint,1,blocking=False) as acquired:
                    assert acquired is False
            finally:
                if process.poll() is None:process.kill();process.communicate()


def test_native_tool_transport_uses_available_alternative(tmp_path,monkeypatch):
    from perfsage.codrax_capacity import endpoint_key,set_endpoint_dispatch
    from perfsage.vnext import codrax_runner
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path))
    monkeypatch.setattr(codrax_runner,'_execute_owned',lambda endpoint,*args:endpoint['id'])
    primary=dict(id='primary',path='primary')
    alternate=dict(id='alternate',path='alternate')
    key=endpoint_key(primary)
    set_endpoint_dispatch(tmp_path,key,False)
    assert codrax_runner._execute(primary,tmp_path,{},10,alternatives=[alternate])=='alternate'
    set_endpoint_dispatch(tmp_path,key,True)
    assert codrax_runner._execute(primary,tmp_path,{},10,alternatives=[alternate])=='primary'


def test_summary_pool_uses_all_executables_one_each_beyond_five(tmp_path,monkeypatch):
    from contextlib import ExitStack
    from perfsage.codrax_capacity import endpoint_pool_slot
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path))
    endpoints=[dict(path=str(tmp_path/('program-'+str(i)))) for i in range(6)]
    with ExitStack() as leases:
        selected=[leases.enter_context(endpoint_pool_slot(endpoints,blocking=False)) for _ in range(6)]
        assert selected==endpoints
        with endpoint_pool_slot(endpoints,blocking=False) as extra:assert extra is None
    with endpoint_pool_slot(endpoints,blocking=False) as extra:assert extra==endpoints[0]


def test_pool_capacity_wait_is_cancelled_without_new_slots(tmp_path,monkeypatch):
    from perfsage.codrax_capacity import endpoint_pool_slot
    from perfsage.vnext.codrax_runner import CodraxCancelled
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path))
    endpoint=dict(path='busy')
    with endpoint_slot(endpoint,1):
        with pytest.raises(CodraxCancelled):
            with endpoint_pool_slot([endpoint],capacity=1,cancel_check=lambda:True):
                raise AssertionError('cancelled task acquired a slot')


def test_concurrent_operations_share_two_internal_deep_slots(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier,Event,Lock
    from perfsage.codrax_capacity import endpoint_pool_slot
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path))
    endpoints=[dict(id=str(i),path=str(tmp_path/str(i))) for i in range(2)]
    operations=Barrier(6);full=Event();release=Event();lock=Lock()
    state=dict(operations=0,deep=0,peak_operations=0,peak_deep=0)
    per_endpoint={}
    def deep():
        with endpoint_pool_slot(endpoints) as endpoint:
            with lock:
                state['deep']+=1;state['peak_deep']=max(state['peak_deep'],state['deep'])
                key=endpoint['id'];per_endpoint[key]=per_endpoint.get(key,0)+1
                assert per_endpoint[key]==1
                if state['deep']==2:full.set()
            try:assert release.wait(10)
            finally:
                with lock:state['deep']-=1;per_endpoint[key]-=1
    def operation():
        with lock:
            state['operations']+=1;state['peak_operations']=max(state['peak_operations'],state['operations'])
        try:
            operations.wait(timeout=10)
            with ThreadPoolExecutor(max_workers=2) as internal:
                tasks=[internal.submit(deep) for _ in range(2)]
                for task in tasks:task.result()
        finally:
            with lock:state['operations']-=1
    with ThreadPoolExecutor(max_workers=5) as outer:
        tasks=[outer.submit(operation) for _ in range(5)]
        try:
            operations.wait(timeout=10)
            assert full.wait(10)
            assert state['operations']==5 and state['deep']==2
        finally:release.set()
        for task in tasks:task.result()
    assert state['peak_operations']==5 and state['peak_deep']==2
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
    with endpoint_slot(dict(path='a'),1,blocking=False) as acquired:assert acquired is True


def test_nonblocking_probe_never_waits_or_unlocks_the_owner(tmp_path):
    endpoint = dict(path='probe')
    with endpoint_slot(endpoint, 1, directory=tmp_path):
        with endpoint_slot(endpoint, 1, directory=tmp_path, blocking=False) as acquired:
            assert acquired is False
        with endpoint_slot(endpoint, 1, directory=tmp_path, blocking=False) as acquired:
            assert acquired is False
    with endpoint_slot(endpoint, 1, directory=tmp_path, blocking=False) as acquired:
        assert acquired is True


def test_additive_directory_api_preserves_existing_analysis_identity(monkeypatch):
    import json
    from pathlib import Path
    from perfsage.vnext import window_tasks
    policy=json.loads(Path(window_tasks.__file__).with_name('resume_compatibility.json').read_text())
    original_hash=policy['sources']['codrax_capacity.py'][0][0]
    before=window_tasks._engine_revisions(canonical_only=True)
    digest=window_tasks.digest
    monkeypatch.setattr(window_tasks,'digest',lambda path:original_hash if path.name=='codrax_capacity.py' else digest(path))
    assert before==window_tasks._engine_revisions(canonical_only=True)


@pytest.mark.parametrize('explicit_directory', [False, True])
def test_slots_are_cross_process(tmp_path,monkeypatch,explicit_directory):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path))
    code="from perfsage.codrax_capacity import endpoint_slot\nwith endpoint_slot(dict(path='shared'),1): print('entered',flush=True)"
    process=None
    try:
        with endpoint_slot(dict(path='shared'),1,directory=tmp_path if explicit_directory else None):
            process=subprocess.Popen([sys.executable,'-c',code],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            with pytest.raises(subprocess.TimeoutExpired):process.communicate(timeout=.4)
        stdout,stderr=process.communicate(timeout=8)
        assert process.returncode==0,stderr
        assert stdout.strip()==b'entered'
    finally:
        if process is not None and process.poll() is None:
            process.kill();process.communicate()
