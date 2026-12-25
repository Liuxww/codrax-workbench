"""Historical agent performance, live OS-slot load and admission constraints."""
from contextlib import ExitStack
import subprocess
import sys

import pytest

from perfsage.codrax_capacity import endpoint_pool_slot,endpoint_slot


def programs(tmp_path):
    return [dict(id=name,path=str(tmp_path/('codrax-'+name))) for name in ('a','b','c')]


@pytest.mark.parametrize('deep',[False,True])
def test_history_beats_cold_start_and_load_but_never_capacity(tmp_path,deep):
    from perfsage import codrax_capacity as capacity
    cold,slow,fast=programs(tmp_path)
    for agent,seconds in ((slow,20),(fast,2)):
        capacity._record_outcome(tmp_path/(capacity.endpoint_key(agent)+'.deep-health.json'),'succeeded',seconds)
    with ExitStack() as held:
        held.enter_context(endpoint_slot(fast,2,directory=tmp_path))
        with endpoint_pool_slot([cold,slow,fast],1 if deep else 2,directory=tmp_path,deep=deep) as choice:
            assert choice is (slow if deep else fast)
        held.enter_context(endpoint_slot(fast,2,directory=tmp_path))
        held.enter_context(endpoint_slot(slow,2,directory=tmp_path))
        held.enter_context(endpoint_slot(slow,2,directory=tmp_path))
        with endpoint_pool_slot([cold,slow,fast],directory=tmp_path,deep=deep) as choice:
            assert choice is cold


def test_success_rate_counts_errors_and_timeouts_and_history_expires(tmp_path,monkeypatch):
    from perfsage import codrax_capacity as capacity
    now=2_000_000
    monkeypatch.setattr(capacity.time,'time',lambda:now)
    fast,reliable,cold=programs(tmp_path)
    for agent,outcomes,seconds in ((fast,['succeeded','failed'],1),(reliable,['succeeded']*4+['timeout'],8)):
        for outcome in outcomes:
            capacity._record_outcome(tmp_path/(capacity.endpoint_key(agent)+'.deep-health.json'),outcome,seconds)
    now+=24*3600
    with endpoint_pool_slot([cold,fast,reliable],directory=tmp_path) as choice:
        assert choice is reliable
    now+=6*24*3600+1
    with endpoint_pool_slot([cold,fast,reliable],directory=tmp_path) as choice:
        assert choice is cold


def test_foreground_and_startup_share_history_with_deep(tmp_path,monkeypatch):
    from pathlib import Path
    from perfsage.workbench.codrax_dispatch import CodraxDispatch
    from perfsage.vnext.startup_agent import _invoke
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path))
    a,b=programs(tmp_path)[:2]
    for endpoint in (a,b):Path(endpoint['path']).touch()
    monkeypatch.setattr('perfsage.vnext.agent_report.invoke_report',lambda endpoint,*a,**k:endpoint)
    assert _invoke([b],tmp_path,{},30,lambda:False) is b
    pool=CodraxDispatch(tmp_path);turn=pool.admit('user')
    pool.ready(turn,[a,b])
    try:assert pool._poll(turn) is b
    finally:pool.release(turn)
    assert _invoke([a,b],tmp_path,{},30,lambda:False) is b
    with endpoint_pool_slot([a,b],directory=tmp_path,deep=True) as choice:
        assert choice is b


def test_parallel_completion_keeps_both_samples_and_cancellation_is_neutral(tmp_path,monkeypatch):
    from perfsage import codrax_capacity as capacity
    from perfsage.vnext.codrax_runner import CodraxCancelled
    import json
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path))
    agent=programs(tmp_path)[0]
    code=('from perfsage.codrax_capacity import record_agent_outcome\n'
          'print("ready",flush=True)\ninput()\n'
          'record_agent_outcome('+repr(agent)+',"succeeded",2)')
    with subprocess.Popen([sys.executable,'-c',code],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as child:
        assert child.stdout.readline().strip()=='ready'
        child.stdin.write('\n');child.stdin.flush()
        capacity.record_agent_outcome(agent,'failed',3)
        assert child.wait(timeout=10)==0
    with pytest.raises(CodraxCancelled):
        with capacity.agent_call(agent):raise CodraxCancelled()
    path,=tmp_path.glob('*.agent-health.json')
    assert sorted(row[1] for row in json.loads(path.read_bytes()))==['failed','succeeded']


def test_only_latest_128_calls_rank_and_only_recent_deep_timeouts_trip_circuit(tmp_path,monkeypatch):
    from perfsage import codrax_capacity as capacity
    import json
    now=2_000_000
    monkeypatch.setattr(capacity.time,'time',lambda:now)
    a,b=programs(tmp_path)[:2]
    key=capacity.endpoint_key(a)
    path=tmp_path/(key+'.deep-health.json')
    path.write_text(json.dumps([[now-86400,'timeout',3]]*3+[[now-1,'timeout',1]]))
    capacity.record_agent_outcome(a,'timeout',1)
    with endpoint_pool_slot([a],deep=True,directory=tmp_path) as chosen:assert chosen is a
    path.write_text(json.dumps([[now-10,'failed',1]]+[[now-5,'succeeded',2]]*64))
    (tmp_path/(key+'.agent-health.json')).write_text(json.dumps([[now,'succeeded',2]]*64))
    capacity.record_agent_outcome(b,'succeeded',4)
    with endpoint_pool_slot([b,a],directory=tmp_path) as chosen:assert chosen is a


def test_two_slot_pool_spreads_first_wave_before_filling_any_program(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    endpoints=programs(tmp_path)
    with ExitStack() as leases:
        selected=[leases.enter_context(endpoint_pool_slot(endpoints,2))['id'] for _ in range(6)]
        assert selected==['a','b','c','a','b','c']


@pytest.mark.parametrize('loads,expected',[( (1,0,0),'b'),((2,1,0),'c'),((2,1,2),'b')])
def test_pool_prefers_empty_then_lower_load(tmp_path,monkeypatch,loads,expected):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    endpoints=programs(tmp_path)
    with ExitStack() as leases:
        for endpoint,count in zip(endpoints,loads):
            for _ in range(count):leases.enter_context(endpoint_slot(endpoint))
        with endpoint_pool_slot(endpoints,2) as chosen:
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
          'with endpoint_slot('+repr(endpoints[0])+'):\n'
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
        early.enter_context(endpoint_slot(a))
        late.enter_context(endpoint_slot(a))
        early.close()  # Slot 1 remains busy while slot 0 is free.
        with endpoint_pool_slot([a,b]) as chosen:assert chosen['id']=='b'


def test_nonblocking_pool_does_not_leak_probe_slots(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    a=programs(tmp_path)[0]
    with ExitStack() as leases:
        for _ in range(2):leases.enter_context(endpoint_slot(a))
        with endpoint_pool_slot([a],blocking=False) as chosen:assert chosen is None
    with endpoint_pool_slot([a]) as chosen,ExitStack() as leases:
        assert chosen==a
        assert leases.enter_context(endpoint_slot(a,blocking=False))
        with endpoint_slot(a,blocking=False) as acquired:assert acquired is False


def test_pool_balances_without_explicit_service_directory(tmp_path,monkeypatch):
    monkeypatch.delenv('PERFSAGE_CODRAX_CAPACITY_DIR',raising=False)
    monkeypatch.setattr('perfsage.codrax_capacity.tempfile.gettempdir',lambda:str(tmp_path))
    with ExitStack() as leases:
        endpoints=programs(tmp_path)[:2]
        assert [leases.enter_context(endpoint_pool_slot(endpoints))['id'] for _ in range(2)]==['a','b']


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


def test_summary_shares_first_slot_with_foreground(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_CODRAX_CAPACITY_DIR',str(tmp_path/'slots'))
    a,b=programs(tmp_path)[:2]
    with endpoint_pool_slot([a]) as chosen:
        assert chosen is a
        with endpoint_pool_slot([a],blocking=False) as extra:assert extra is None
        with endpoint_pool_slot([a],2,blocking=False) as foreground:
            assert foreground is a
            with endpoint_pool_slot([a,b],2,blocking=False) as extra:assert extra is b


def test_deep_pool_prefers_lower_p95_and_penalizes_recent_timeout(tmp_path,monkeypatch):
    from perfsage import codrax_capacity as capacity
    from perfsage.vnext.agent_report import CodraxExecutionTimeout
    a,b=programs(tmp_path)[:2]
    now=100_000
    monkeypatch.setattr(capacity.time,'time',lambda:now)
    for endpoint,seconds in ((a,20),(b,2)):
        path=tmp_path/(capacity.endpoint_key(endpoint)+'.deep-health.json')
        capacity._record_outcome(path,'succeeded',seconds)
    with endpoint_pool_slot([a,b],directory=tmp_path,deep=True) as chosen:
        assert chosen==b
    with pytest.raises(TimeoutError):
        with endpoint_pool_slot([b],directory=tmp_path,deep=True):
            raise CodraxExecutionTimeout
    with endpoint_pool_slot([b,a],directory=tmp_path,deep=True) as chosen:
        assert chosen==a


@pytest.mark.parametrize('local_write',[True,False])
def test_prelaunch_timeout_does_not_affect_deep_health(tmp_path,monkeypatch,local_write):
    from perfsage.vnext import agent_report
    from perfsage.workbench import processes
    endpoint=programs(tmp_path)[0]
    def fail_write(*args,**kwargs):raise TimeoutError('local write')
    if local_write:monkeypatch.setattr(agent_report,'atomic_json',fail_write)
    monkeypatch.setattr(processes,'ProcessTree',lambda *a,**kw:pytest.fail('unexpected launch'))
    for _ in range(3):
        with pytest.raises(TimeoutError,match='local write' if local_write else 'before launch'):
            with endpoint_pool_slot([endpoint],directory=tmp_path,deep=True) as chosen:
                agent_report.invoke_report(chosen,tmp_path,{},60 if local_write else 0,lambda:False,
                    argument_builder=lambda *a:[],task_name='test',endpoint_admitted=True)
    assert not list(tmp_path.glob('*.deep-health.json'))
    with endpoint_pool_slot([endpoint],directory=tmp_path,deep=True) as chosen:
        assert chosen is endpoint


def test_deep_timeout_circuit_skips_program_and_allows_recovery(tmp_path,monkeypatch):
    from perfsage import codrax_capacity as capacity
    from perfsage.vnext.agent_report import CodraxStalledError
    a,b=programs(tmp_path)[:2]
    now=100_000
    monkeypatch.setattr(capacity.time,'time',lambda:now)
    for _ in range(3):
        with pytest.raises(TimeoutError):
            with endpoint_pool_slot([a],directory=tmp_path,deep=True):
                raise CodraxStalledError('no progress')
    with pytest.raises(capacity.CodraxCircuitOpen):
        with endpoint_pool_slot([a],directory=tmp_path,deep=True):
            pytest.fail('circuit admitted another deep call')
    with endpoint_pool_slot([a,b],directory=tmp_path,deep=True) as chosen:
        assert chosen==b
    with endpoint_pool_slot([a],2,directory=tmp_path,blocking=False) as chosen:
        assert chosen==a
    now+=capacity._TIMEOUT_COOLDOWN_SECONDS
    with endpoint_pool_slot([a],directory=tmp_path,deep=True) as chosen:
        assert chosen==a
    with endpoint_pool_slot([a],directory=tmp_path,deep=True) as chosen:
        assert chosen==a
