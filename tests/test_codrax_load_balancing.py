"""Admission follows live OS-slot load, not executable configuration order."""
from contextlib import ExitStack
import subprocess
import sys

import pytest

from perfsage.codrax_capacity import endpoint_pool_slot,endpoint_slot


def programs(tmp_path):
    return [dict(id=name,path=str(tmp_path/('codrax-'+name))) for name in ('a','b','c')]


def test_pool_spreads_first_wave_before_filling_any_program(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    endpoints=programs(tmp_path)
    with ExitStack() as leases:
        selected=[leases.enter_context(endpoint_pool_slot(endpoints))['id'] for _ in range(6)]
        assert selected==['a','b','c','a','b','c']


@pytest.mark.parametrize('loads,expected',[( (1,0,0),'b'),((2,1,0),'c'),((2,1,2),'b')])
def test_pool_prefers_empty_then_lower_load(tmp_path,monkeypatch,loads,expected):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    endpoints=programs(tmp_path)
    with ExitStack() as leases:
        for endpoint,count in zip(endpoints,loads):
            for _ in range(count):leases.enter_context(endpoint_slot(endpoint,3))
        with endpoint_pool_slot(endpoints) as chosen:
            assert chosen['id']==expected


def test_foreground_dispatch_prefers_idle_program_over_partly_loaded_first(tmp_path):
    from perfsage.workbench.codrax_dispatch import CodraxDispatch
    endpoints=programs(tmp_path)[:2]
    for endpoint in endpoints:
        from pathlib import Path
        Path(endpoint['path']).touch()
    pool=CodraxDispatch(tmp_path/'slots');turn=pool.admit('user')
    pool.ready(turn,endpoints)
    try:
        with endpoint_slot(endpoints[0],2,directory=pool.directory):
            assert pool._poll(turn)==endpoints[1]
    finally:pool.release(turn)


def test_pool_observes_another_process_load(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    endpoints=programs(tmp_path)[:2]
    code=('from perfsage.codrax_capacity import endpoint_slot\n'
          'with endpoint_slot('+repr(endpoints[0])+',3):\n'
          ' print("held",flush=True)\n input()\n')
    process=subprocess.Popen([sys.executable,'-c',code],stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        assert process.stdout.readline().strip()=='held'
        with endpoint_pool_slot(endpoints) as chosen:assert chosen['id']=='b'
        process.communicate('\n',timeout=8)
        assert process.returncode==0
    finally:
        if process.poll() is None:process.kill();process.communicate()


def test_out_of_order_release_does_not_make_busy_program_look_idle(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    a,b=programs(tmp_path)[:2]
    with ExitStack() as early,ExitStack() as late:
        early.enter_context(endpoint_slot(a,3));early.enter_context(endpoint_slot(a,3))
        late.enter_context(endpoint_slot(a,3))
        early.close()  # Slot 2 remains busy while slots 0 and 1 are free.
        with endpoint_pool_slot([a,b]) as chosen:assert chosen['id']=='b'


def test_nonblocking_pool_does_not_leak_probe_slots(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    a=programs(tmp_path)[0]
    with ExitStack() as leases:
        for _ in range(3):leases.enter_context(endpoint_slot(a,3))
        with endpoint_pool_slot([a],blocking=False) as chosen:assert chosen is None
    with endpoint_pool_slot([a]) as chosen,ExitStack() as leases:
        assert chosen==a
        for _ in range(2):assert leases.enter_context(endpoint_slot(a,3,blocking=False))
        with endpoint_slot(a,3,blocking=False) as acquired:assert acquired is False


def test_pool_balances_without_explicit_service_directory(tmp_path,monkeypatch):
    monkeypatch.delenv('PERFSAGE_CODRAX_CAPACITY_DIR',raising=False)
    monkeypatch.setattr('perfsage.codrax_capacity.tempfile.gettempdir',lambda:str(tmp_path))
    with ExitStack() as leases:
        endpoints=programs(tmp_path)[:2]
        assert [leases.enter_context(endpoint_pool_slot(endpoints))['id'] for _ in range(4)]==['a','b','a','b']


def test_startup_invocation_prefers_idle_program_without_double_admission(tmp_path,monkeypatch):
    from perfsage.vnext.startup_agent import _invoke
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    a,b=programs(tmp_path)[:2]
    def invoke(endpoint,directory,packet,timeout,cancelled,**options):
        assert endpoint is b and options['endpoint_admitted'] is True
        assert 0<timeout<=30
        with endpoint_slot(b,2,blocking=False) as acquired:assert acquired
        return {'endpoint_id':endpoint['id']}
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',invoke)
    with endpoint_slot(a,2):
        assert _invoke([a,b],tmp_path,{},30,lambda:False)=={'endpoint_id':'b'}


def test_startup_capacity_wait_retains_timeout_and_releases_admission(tmp_path,monkeypatch):
    from perfsage.vnext.startup_agent import _invoke
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    a=programs(tmp_path)[0]
    with ExitStack() as leases:
        for _ in range(2):leases.enter_context(endpoint_slot(a,2))
        with pytest.raises(TimeoutError,match='capacity wait'):
            _invoke([a],tmp_path,{},.02,lambda:False)
    with endpoint_pool_slot([a],2,blocking=False) as chosen:assert chosen is a


def test_two_slot_caller_observes_third_investigation_slot(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    a,b=programs(tmp_path)[:2]
    with ExitStack() as early,ExitStack() as late:
        for _ in range(2):early.enter_context(endpoint_slot(a,3))
        late.enter_context(endpoint_slot(a,3));early.close()
        with endpoint_pool_slot([a,b],2) as chosen:assert chosen is b
        # The third slot counts as load without closing a legal two-slot slot.
        with endpoint_pool_slot([a],2,blocking=False) as chosen:assert chosen is a
