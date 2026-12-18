"""The dispatcher and actual worker processes share one compute allowance."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, nullcontext
from hashlib import sha256
import json
import re
from select import select
from socket import create_connection
import sys
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from perfsage.workbench.compute_pool import ComputeClient, ComputePool
from perfsage.workbench.scheduler import Scheduler
from perfsage.workbench.shared_directories import configure
from test_startup_agent_handoff import agent_config
from test_workbench_version_flow import TRACE, group, internal_tool, run_prepare, service
from test_workbench_scheduler import job, store


@pytest.mark.parametrize('reason', ['owner_retired', 'pool_stopping', 'unexpected_eof', 'cancelled'])
def test_compute_wait_close_reason(reason, caplog):
    from perfsage.native_unit import NativeUnitCancelled
    from perfsage.workbench.contracts import WorkbenchError
    pool = ComputePool(1)
    pool.start()
    pool.register('waiting', (1, 'job'))
    pool.update_unowned(1)
    stop = Event()

    def check():
        if stop.is_set():
            raise NativeUnitCancelled('task stopped')

    def wait():
        with ComputeClient(pool.address, 'waiting', 1).acquire(1, check):
            pytest.fail('unexpected admission')

    with ThreadPoolExecutor(1) as threads:
        try:
            future = threads.submit(wait)
            deadline = monotonic() + 5
            while not pool._call(lambda: 'waiting' in pool.compute.ready):
                assert monotonic() < deadline
                sleep(.01)
            if reason == 'pool_stopping':
                pool.close()
            elif reason == 'unexpected_eof':
                pool._call(lambda: pool.compute.ready['waiting'][0].writer.close())
            else:
                if reason == 'cancelled':
                    stop.set()
                pool.retire('waiting')
            if reason == 'cancelled':
                with pytest.raises(NativeUnitCancelled, match='task stopped'):
                    future.result(5)
            else:
                with pytest.raises(WorkbenchError, match='reason=' + reason) as error:
                    future.result(5)
                assert error.value.code == 'compute_pool_' + (
                    'disconnected' if reason == 'unexpected_eof' else reason.removeprefix('pool_'))
                if reason != 'unexpected_eof':
                    assert 'reason=' + reason in caplog.text
        finally:
            if pool.thread.is_alive():
                pool.close()


@pytest.mark.skipif(sys.platform != 'linux', reason='Linux TCP_DEFER_ACCEPT')
def test_worker_descheduled_after_connect_does_not_start_header_deadline(monkeypatch, caplog):
    from perfsage.workbench import compute_pool
    pool = ComputePool(1)
    pool.start()
    pool.register('slow', (1, 'first'))

    def descheduled(address, timeout):
        connection = create_connection(address, timeout=timeout)
        # A connected worker can lose the CPU before sendall.
        sleep(5.45)
        assert pool._call(lambda: not pool.writers)
        return connection

    try:
        monkeypatch.setattr(compute_pool, 'create_connection', descheduled)
        with ComputeClient(pool.address, 'slow', 1).acquire(1, lambda: None) as slots:
            assert slots == 1
        assert 'status=slow_send' in caplog.text
        assert pool._call(lambda: pool.compute.used) == 0
    finally:
        pool.close()


def test_incomplete_header_keeps_original_deadline(caplog):
    pool = ComputePool(1)
    pool.start()
    pool.register('ready', (1, 'job'))
    try:
        with create_connection(pool.address, timeout=8) as slow:
            slow.sendall(b'["slow",')
            with ComputeClient(pool.address, 'ready', 1).acquire(1, lambda: None) as slots:
                assert slots == 1
                with slow.makefile('rb') as reply:
                    assert reply.readline() == b'request_timeout\n'
            assert 'reason=request_timeout' in caplog.text
            assert str(slow.getsockname()[1]) in caplog.text
            assert pool._call(lambda: pool.compute.used) == 0
    finally:
        pool.close()


def test_pressure_drains_compute_and_limits_new_buffers_without_stalling_downloads():
    pool = ComputePool(4, input_capacity=100, download_capacity=1)
    pool.start()
    pool.register('a', (1, 'first'))
    pool.register('b', (2, 'second'))
    first = ComputeClient(pool.address, 'a', 4)
    second = ComputeClient(pool.address, 'b', 4)
    try:
        with create_connection(pool.address, timeout=5) as waiting:
            with first.acquire(1, lambda: None), first.reserve_input(20, lambda: None):
                pool.update_unowned(0, parallel_bytes=0)
                waiting.sendall(b'["b", 2]\n')
                with second.reserve_input(1, lambda: None) as grant:
                    assert grant == 0
                with second.acquire_download(lambda: None) as grant:
                    assert grant == 1
                assert not select([waiting], [], [], .1)[0]
                assert pool._call(lambda: pool.input_used) == 20
            assert waiting.recv(16) == b'2\n'
            pool.update_unowned(0, parallel_bytes=40)
            with first.acquire(2, lambda: None), first.reserve_input(21, lambda: None) as grant:
                assert grant == 0
            with first.reserve_input(20, lambda: None) as grant:
                assert grant == 20
            waiting.sendall(b'\n')
            assert waiting.recv(1) == b'\n'
        assert pool._call(lambda: (pool.input_used, pool.compute.used)) == (0, 0)
    finally:
        pool.close()


def test_compute_rejections_are_diagnostic(caplog):
    from perfsage.workbench.contracts import WorkbenchError
    pool = ComputePool(1)
    pool.start()
    pool.register('known', (1, 'job'))
    try:
        for token, width, reason in [('unknown', 1, 'unknown_owner'), ('known', 2, 'over_capacity'),
                                     ('known', 0, 'invalid_required')]:
            with pytest.raises(WorkbenchError, match='reason=' + reason):
                with ComputeClient(pool.address, token, 1).acquire(width, lambda: None):
                    pytest.fail('unexpected admission')
            assert 'reason=' + reason in caplog.text
        assert pool.compute.used == 0
    finally:
        pool.close()


def test_shared_compute_returns_pending_and_disconnected_permits():
    pool = ComputePool(2)
    pool.start()
    pool.register('owner-one', (1, 'first'))
    pool.register('owner-two', (2, 'second'))
    first = ComputeClient(pool.address, 'owner-one', 2)
    second = ComputeClient(pool.address, 'owner-two', 2)
    stopped = Event()
    entered = Event()

    def check():
        entered.set()
        if stopped.is_set():
            raise ValueError('cancelled')

    def acquire_when_busy():
        with second.acquire(1, check):
            pytest.fail('cancelled request acquired a slot')

    try:
        with ThreadPoolExecutor(max_workers=1) as threads:
            with first.acquire(2, lambda: None) as slots:
                assert slots == 2
                pending = threads.submit(acquire_when_busy)
                assert entered.wait(5)
                stopped.set()
                with pytest.raises(ValueError, match='cancelled'):
                    pending.result(timeout=5)
            pool.update_unowned(1)
            with second.acquire(1, lambda: None) as slots:
                assert slots == 1
            pool.update_unowned(0)

        with create_connection(pool.address, timeout=5) as crashed:
            crashed.sendall(b'["owner-one", 2]\n')
            assert crashed.recv(16) == b'2\n'
        assert pool._call(lambda: pool.compute.used) == 2
        pool.retire('owner-one')  # Dispatcher calls this only after the process tree exits.
        with second.acquire(2, lambda: None) as slots:
            assert slots == 2
    finally:
        pool.close()


def test_shared_compute_grants_oldest_ready_attempt_first():
    pool = ComputePool(2)
    pool.start()
    pool.update_unowned(2)
    pool.register('older', (1, 'first'))
    pool.register('later', (2, 'second'))
    try:
        with ExitStack() as connections:
            sockets = []
            for index, token in enumerate(('later', 'older', 'older'), start=1):
                connection = connections.enter_context(create_connection(pool.address, timeout=5))
                connection.sendall(json.dumps([token, 1]).encode('ascii') + b'\n')
                sockets.append(connection)
                deadline = monotonic() + 5
                while pool._call(lambda: sum(map(len, pool.compute.ready.values()))) != index:
                    assert monotonic() < deadline
                    sleep(.01)
            other_task, head, following = sockets
            pool.update_unowned(0)
            assert head.recv(16) == following.recv(16) == b'1\n'
            assert not select([other_task], [], [], 0)[0]
            head.sendall(b'\n')
            assert head.recv(16) == b'\n'
            assert other_task.recv(16) == b'1\n'
            for connection in (following, other_task):
                connection.sendall(b'\n')
                assert connection.recv(16) == b'\n'
    finally:
        pool.close()


def test_downloads_prioritize_waiting_older_task_without_preempting_or_holding_compute():
    pool = ComputePool(1, download_capacity=2)
    pool.start()
    pool.register('older', (1, 'a'))
    pool.register('later', (2, 'b'))
    later = ComputeClient(pool.address, 'later', 1)
    try:
        with ExitStack() as stack:
            stack.enter_context(later.acquire(1, lambda: None))
            stack.enter_context(later.acquire_download(lambda: None))
            with later.acquire_download(lambda: None):
                waiting = []
                for token in ('later', 'older'):
                    conn = stack.enter_context(create_connection(pool.address, timeout=5))
                    conn.sendall(json.dumps([token, 1, 'download']).encode() + b'\n')
                    waiting.append(conn)
                    deadline = monotonic() + 5
                    while not pool._call(lambda: token in pool.downloads.ready):
                        assert monotonic() < deadline
                        sleep(.01)
                assert not select(waiting, [], [], 0)[0]
            tail, head = waiting
            assert head.recv(16) == b'1\n'
            assert not select([tail], [], [], 0)[0]
            assert pool._call(lambda: pool.downloads.used) == 2
            head.sendall(b'\n')
            assert tail.recv(16) == b'1\n'
            tail.sendall(b'\n')
            assert tail.recv(16) == b'\n'
        assert pool._call(lambda: (pool.compute.used, pool.downloads.used)) == (0, 0)
    finally:
        pool.close()


def test_waiting_download_cancels_and_disconnected_transfer_waits_for_exit():
    from perfsage.workbench.version_transfer import download_slot
    from perfsage.workbench.contracts import WorkbenchError
    pool = ComputePool(1, download_capacity=1)
    pool.start()
    pool.register('owner', (1, 'a'))
    pool.register('waiting', (2, 'b'))
    client = ComputeClient(pool.address, 'waiting', 1)
    stop = Event()
    def attempt():
        with download_slot(client.acquire_download, stop.is_set):
            pytest.fail('cancelled download was granted')
    try:
        with create_connection(pool.address, timeout=5) as crashed:
            crashed.sendall(b'["owner", 1, "download"]\n')
            assert crashed.recv(16) == b'1\n'
        with ThreadPoolExecutor(max_workers=1) as threads:
            future = threads.submit(attempt)
            try:
                deadline = monotonic() + 5
                while not pool._call(lambda: 'waiting' in pool.downloads.ready):
                    assert monotonic() < deadline
                    sleep(.01)
            finally:
                stop.set()
            with pytest.raises(WorkbenchError, match='cancelled'):
                future.result(timeout=5)
        assert pool._call(lambda: pool.downloads.used) == 1
        pool.retire('owner')
        with client.acquire_download(lambda: None) as slots:
            assert slots == 1
        assert pool._call(lambda: pool.downloads.used) == 0
    finally:
        pool.close()


def test_shared_compute_waits_for_full_oldest_request():
    pool = ComputePool(5)
    pool.start()
    pool.update_unowned(4)
    pool.register('older', (1, 'first'))
    pool.register('later', (2, 'second'))
    try:
        with create_connection(pool.address, timeout=5) as older, create_connection(pool.address, timeout=5) as later:
            older.sendall(b'["older", 5]\n')
            deadline = monotonic() + 5
            while not pool._call(lambda: pool.compute.ready or pool.compute.used):
                assert monotonic() < deadline
                sleep(.01)
            assert pool._call(lambda: pool.compute.used) == 0
            later.sendall(b'["later", 1]\n')
            while not pool._call(lambda: 'later' in pool.compute.ready):
                assert monotonic() < deadline
                sleep(.01)
            pool.update_unowned(2)
            assert not select([older, later], [], [], 0)[0]
            pool.update_unowned(0)
            assert older.recv(16) == b'5\n'
            assert not select([later], [], [], 0)[0]
            older.sendall(b'\n')
            assert later.recv(16) == b'1\n'
            later.sendall(b'\n')
    finally:
        pool.close()


def test_input_buffers_share_one_byte_budget_without_using_compute():
    pool = ComputePool(1, input_capacity=10)
    pool.start()
    pool.register('first',(1,'first'))
    pool.register('second',(2,'second'))
    first = ComputeClient(pool.address,'first',1)
    second = ComputeClient(pool.address,'second',1)
    try:
        with first.reserve_input(6,lambda:None) as reserved:
            assert reserved==6
            with second.reserve_input(5,lambda:None) as refused:
                assert refused==0
            with second.reserve_input(4,lambda:None) as remaining:
                assert remaining==4
                with second.acquire(1,lambda:None) as slots:
                    assert slots==1 and pool._call(lambda:pool.input_used)==10
        with second.reserve_input(10,lambda:None) as reserved:
            assert reserved==10
        with create_connection(pool.address,timeout=5) as exited:
            exited.sendall(b'["first", 6, "input"]\n')
            assert exited.recv(16)==b'6\n'
        assert pool._call(lambda:pool.input_used)==6
        pool.retire('first')
        assert pool._call(lambda:pool.input_used)==0
    finally:
        pool.close()


def test_blocked_engine_progress_does_not_hold_exited_grant_or_dispatch(store,monkeypatch):
    from perfsage.vnext import tasks
    from perfsage.workbench import scheduler as dispatcher
    entered,unblock=Event(),Event()
    scheduler=Scheduler(store,dict(workers=1))
    scheduler.started=True
    pool=ComputePool(1);pool.start();scheduler.compute_pool=pool
    pool.register('exited',(1,'exited'))
    class Tree:
        def __init__(self,code):
            self.process=SimpleNamespace(poll=lambda:code)
        def stopped(self):return True
        def sample(self):
            return dict(uss_bytes=1,rss_bytes=1,cpu_seconds=0,elapsed_seconds=1,process_count=1)
        def close(self):pass
    try:
        with create_connection(pool.address,timeout=5) as exited:
            exited.sendall(b'["exited", 1]\n')
            assert exited.recv(16)==b'1\n'
        for name in ('slow','exited'):
            job(store,name,status='running',attempt=1,engine_run_id=name)
            scheduler.active[name]=dict(tree=Tree(None if name=='slow' else 1),kind='analysis',attempt=1,workers=0)
        scheduler.active['exited']['compute_token']='exited'
        job(store,'next')
        launched=[]
        monkeypatch.setattr(scheduler,'_launch',lambda row,workers:launched.append(row['id']))
        monkeypatch.setattr(dispatcher,'reconcile_mapping',lambda *a:None)
        def slow_progress(workspace,run_id):
            if run_id=='slow':
                entered.set()
                assert unblock.wait(20)
            return {}
        monkeypatch.setattr(tasks,'task_progress',slow_progress)
        with ThreadPoolExecutor(max_workers=1) as runner:
            future=runner.submit(scheduler.tick)
            try:
                assert entered.wait(10)
                future.result(timeout=10)
                assert pool._call(lambda:pool.compute.used)==0
                assert launched==['next']
            finally:
                unblock.set()
    finally:
        pool.close()
        scheduler.output_sampler.close()
        scheduler.progress_sampler.close()
        scheduler.cancel_sampler.close()
        scheduler.mapping_sampler.close()
        scheduler.result_cleanup.close()
        scheduler.gap_collection.close()


def test_stopping_tree_and_engine_control_do_not_delay_other_tasks(store,monkeypatch):
    from threading import RLock
    from perfsage.workbench import scheduler as dispatcher
    from perfsage.workbench.job_authority import request_cancel
    from perfsage.workbench.processes import ProcessTree

    stopping, cancel_entered, mapping_entered, unblock = (Event() for _ in range(4))
    scheduler=Scheduler(store,dict(workers=1))
    pool=ComputePool(1)
    pool.start()
    scheduler.started=True
    scheduler.compute_pool=pool
    pool.register('exited',(1,'exited'))
    def slow(event):
        event.set()
        assert unblock.wait(15)
    def sample():
        return dict(uss_bytes=1,rss_bytes=1,cpu_seconds=0,elapsed_seconds=1,process_count=1)
    tree=ProcessTree.__new__(ProcessTree)
    tree.closed=False
    tree.stop_lock=RLock()
    tree.process=SimpleNamespace(poll=lambda:1,wait=lambda **_:slow(stopping))
    tree.job=SimpleNamespace(active_processes=lambda:0 if unblock.is_set() else 1,terminate=lambda:None)
    tree.sample=sample

    exited=SimpleNamespace(process=SimpleNamespace(poll=lambda:0),sample=sample,close=lambda:None)
    job(store,'stopping',status='running',attempt=1,engine_run_id='stopping')
    job(store,'exited',status='running',attempt=1,engine_run_id='exited')
    with store.db(write=True) as db:request_cancel(db,'stopping',stop_running=True)
    job(store,'resume',attempt=1,explicit_resume=1)
    job(store,'next')
    scheduler.active['stopping']=dict(tree=tree,kind='analysis',attempt=1)
    scheduler.active['exited']=dict(tree=exited,kind='analysis',attempt=1,compute_token='exited')
    launched=[]
    monkeypatch.setattr(scheduler,'_launch',lambda row,workers:launched.append(row['id']))
    monkeypatch.setattr(dispatcher,'reconcile_mapping',lambda *args:slow(mapping_entered))
    monkeypatch.setattr(scheduler.control_intents,'send_cancel',lambda row:slow(cancel_entered) or True)
    try:
        with create_connection(pool.address,timeout=5) as connection:
            connection.sendall(b'["exited",1]\n')
            assert connection.recv(16)==b'1\n'
        with ThreadPoolExecutor(max_workers=2) as runner:
            stop=runner.submit(tree.terminate)
            try:
                assert stopping.wait(5)
                runner.submit(scheduler.tick).result(timeout=5)
                assert cancel_entered.wait(5) and mapping_entered.wait(5)
                assert pool._call(lambda:pool.compute.used)==0
                assert launched==['next'] and 'stopping' in scheduler.active
            finally:unblock.set()
            stop.result(timeout=5)
        scheduler.cancel_sampler.pending['cancel'].result(timeout=5)
        for future in scheduler.mapping_sampler.pending.values():future.result(timeout=5)
    finally:
        unblock.set()
        timer=scheduler.active.get('stopping',{}).get('stop_timer')
        if timer is not None:timer.cancel()
        scheduler.cancel_sampler.close()
        scheduler.mapping_sampler.close()
        scheduler.output_sampler.close()
        scheduler.progress_sampler.close()
        scheduler.result_cleanup.close()
        scheduler.gap_collection.close()
        pool.close()


@pytest.mark.parametrize('missing_ack',[None,'timeout','reset','eof'])
def test_streamed_reduction_returns_compute_while_writing(monkeypatch,caplog,missing_ack):
    import io
    import socket
    import tempfile
    from perfsage import native_unit
    from perfsage.workbench import compute_pool

    if missing_ack:
        class LostAck:
            def __init__(self,address,timeout):
                self.connection=create_connection(address,timeout=timeout)
            def __enter__(self):
                return self
            def __exit__(self,*args):
                self.connection.close()
            def __getattr__(self,name):
                return getattr(self.connection,name)
            def recv(self,size):
                # The real pool must process the release before faulting its reply.
                assert self.connection.recv(size)==b'\n'
                if missing_ack=='timeout':raise socket.timeout('timed out')
                if missing_ack=='reset':raise ConnectionResetError('connection reset')
                return b''
        monkeypatch.setattr(compute_pool,'create_connection',LostAck)

    writing, unblock = Event(), Event()
    pool=ComputePool(1)
    pool.start()
    pool.register('first',(1,'first'))
    pool.register('second',(2,'second'))
    first=ComputeClient(pool.address,'first',1)
    second=ComputeClient(pool.address,'second',1)
    payload=b'{"status":"succeeded","padding":"' + b'x'*(1024*1024)
    class Stream(io.BytesIO):
        def write(self,data):
            assert pool._call(lambda:pool.compute.used)==0
            if not writing.is_set():
                writing.set()
                assert unblock.wait(10)
            return super().write(data)
    def invoke(request,*args,stream):
        assert request['execution_slots']==1
        assert stream(payload)==len(payload)
        assert pool._call(lambda:pool.compute.used)==1
        assert stream(b'"}')==2
        return dict(schema='native-stream-result/1')
    monkeypatch.setattr(tempfile,'TemporaryFile',lambda **_:Stream())
    monkeypatch.setattr(native_unit,'_invoke',invoke)
    try:
        with ThreadPoolExecutor(max_workers=1) as runner:
            result=runner.submit(native_unit.reduce_streamed,{},workspace=None,compute=lambda:first.acquire(1,lambda:None))
            try:
                if not writing.wait(5):
                    result.result(timeout=0)  # Surface an exception in the writer callback.
                    pytest.fail('reduction did not reach the write callback')
                with second.acquire(1,lambda:None):
                    unblock.set()
                    assert not result.done()
                assert result.result(timeout=5)['status']=='succeeded'
            finally:unblock.set()
        assert pool._call(lambda:pool.compute.used)==0
        if missing_ack:
            assert 'stage=compute_slot status=release_unconfirmed' in caplog.text
    finally:pool.close()


def test_summary_trace_queries_use_shared_pool_capacity(tmp_path, monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext.summary_sources import SummarySourceInputs, map_summary_queries

    sources = []
    entered = {}
    for index in range(4):
        source_id = str(index)
        path = tmp_path / f'{source_id}.hitrace'
        path.write_text('# tracer: nop\n', encoding='utf8')
        sources.append(dict(source_id=source_id, path=str(path), format='text_ftrace', status='observed'))
        entered[source_id] = Event()
    release = Event()

    def native(request, *, cancelled):
        source_id = request['source']['source_id']
        entered[source_id].set()
        assert release.wait(10)
        return source_id

    monkeypatch.setenv('PERFSAGE_SUMMARY_FACT_REUSE', '0')
    monkeypatch.setattr(native_unit, 'execute', native)
    pool = ComputePool(4)
    pool.start()
    pool.register('analysis', (1, 'analysis'))
    pool.register('summary', (2, 'summary'))
    analysis = ComputeClient(pool.address, 'analysis', 4)
    inputs = SummarySourceInputs(tmp_path, dict(sources=sources, config={}),
                                 compute_admission=ComputeClient(pool.address, 'summary', 4))

    def query(source_id):
        with inputs.borrow([source_id], lambda: None) as prepared:
            return inputs.execute(dict(source=prepared[source_id]), cancelled=lambda: False)

    try:
        with inputs.cached(), ThreadPoolExecutor(max_workers=1) as runner:
            try:
                with analysis.acquire(1, lambda: None):
                    result = runner.submit(lambda: list(map_summary_queries(inputs, query, entered)))
                    deadline = monotonic() + 5
                    while sum(event.is_set() for event in entered.values()) < 3 and not result.done():
                        assert monotonic() < deadline
                        sleep(.01)
                    assert sum(event.is_set() for event in entered.values()) == 3
                    assert pool._call(lambda: pool.compute.used) == 4
                assert all(event.wait(5) for event in entered.values())
            finally:
                release.set()
            assert result.result(timeout=5) == list(entered)
            assert pool._call(lambda: pool.compute.used) == 0
    finally:
        pool.close()


def test_summary_frame_comparison_uses_available_compute(tmp_path,monkeypatch):
    from perfsage.vnext import operation_frame_review as review
    from perfsage.vnext.summary_sources import SummarySourceInputs
    called=Event()
    sources={'target':dict(source_id='target',side='target'),'base':dict(source_id='base',side='baseline')}
    class Inputs(SummarySourceInputs):
        @contextmanager
        def borrow(self,source_ids,check):
            yield sources
        def execute(self,request,*,cancelled):
            return dict(frames=[dict(start_ns=1,end_ns=2)])
    def native(request,*,cancelled):
        assert request['schema']=='native-operation-evidence-comparison-request/1'
        called.set()
        return dict(rows=[])
    monkeypatch.setattr(review.native_unit,'execute',native)
    pool=ComputePool(1)
    pool.start()
    pool.register('active',(1,'active'))
    pool.register('summary',(2,'summary'))
    inputs=Inputs(tmp_path,dict(sources=list(sources.values()),config={}),compute_admission=ComputeClient(pool.address,'summary',1))
    plan=SimpleNamespace(source_inputs=inputs,sources=sources,operation_configuration={},
        frame=lambda identity:dict(vsync_id=1),candidates={},
        rows={'frame':dict(metric_kind='jank',source_id='target',side='target',thread_id=1,start_ns=1,end_ns=2)},
        application_review_threads={'base':2},admitted_stages=[dict(windows={'target':(0,10),'base':(0,10)},execution_id='e')])
    try:
        with ThreadPoolExecutor(max_workers=1) as runner:
            with ComputeClient(pool.address,'active',1).acquire(1,lambda:None):
                result=runner.submit(lambda:list(review._stage_profiles(plan,lambda:None)))
                deadline=monotonic()+5
                while not pool._call(lambda:'summary' in pool.compute.ready) and not result.done():
                    assert monotonic()<deadline
                    sleep(.01)
                assert not called.is_set()
            assert len(result.result(timeout=5))==1 and called.is_set()
    finally:
        pool.close()


@pytest.mark.parametrize('platform', ['harmony', 'guest', 'aosp'])
def test_shared_compute_preserves_native_platform_rows(tmp_path, platform):
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _execute_jobs, _request
    from perfsage.vnext.native_checkpoints import _load_outcome
    from test_native_frame_report_parity import joint_trace
    from test_native_parallel_1_sources_scopes import FACT_TRACE, _config, _source

    path = FACT_TRACE
    if platform == 'guest':
        path = joint_trace(tmp_path / 'guest.ftrace', render_name='short-render')
        original = path.read_text(encoding='utf-8')
        repeated = re.sub(r'(\d+\.\d{9}):', lambda match: f'{float(match[1]) + .6:.9f}:', original)
        path.write_text(original + repeated.replace('doFrame 42', 'doFrame 43').replace('DrawFrame 42', 'DrawFrame 43'),
                        encoding='utf-8')
    config = _config('frame_duration' if platform == 'guest' else 'jank_event_sync')
    config['frame_platform'] = platform
    source = _source('fixture', path, platform='all', sha256=sha256(path.read_bytes()).hexdigest())
    manifest = dict(run_id='frozen-platform', config=config, sources=[source],
                    metrics=[], local_scopes=[], comparison_context={})
    implementation = native_unit.implementation_identity()

    def run(name, port=None):
        destination = tmp_path / name
        destination.mkdir()
        request = _request(manifest, 'fixture', 'frozen-platform', implementation)
        units = [dict(request=request, batch=dict(sources=[source]))]
        reference, = _execute_jobs(destination, units, config, 2, nullcontext, lambda: False,
                                   resume=False, compute_admission=port)
        analysis = _load_outcome(reference)['analysis']
        return analysis['metrics'], [(row['metric_kind'], row['start_ns'], row['end_ns'],
                                      row.get('primary_conclusion'), row.get('render_thread_ids'))
                                     for row in analysis['findings']]

    original = run('original')
    assert original[0] and original[1]
    if platform == 'guest':
        assert any(101 in (row[4] or []) for row in original[1])
    pool = ComputePool(1)
    pool.start()
    pool.register('platform-attempt', (1, 'platform'))
    try:
        assert run('shared', ComputeClient(pool.address, 'platform-attempt', 1)) == original
    finally:
        pool.close()


@pytest.mark.parametrize('kind', ['startup', 'startup-agent', 'fence-gap'])
def test_task_facade_uses_shared_compute_for_window_and_startup(tmp_path, kind, agent_config):
    from perfsage.vnext import tasks
    from test_native_frame_report_parity import joint_trace
    from test_native_parallel_1_sources_scopes import STARTUP_TRACE, _config
    from test_vnext_window_inputs import _workbook
    from perfsage.vnext.window_inputs import read_windows

    grants=[]
    class ObservedClient(ComputeClient):
        @contextmanager
        def acquire(self,maximum,check):
            with super().acquire(maximum,check) as slots:
                grants.append(slots)
                yield slots

    workspace=tmp_path/'w'
    if kind=='fence-gap':
        path=joint_trace(tmp_path/'guest.ftrace',post_wait=False,render_identity=999)
        book=tmp_path/'windows.xlsx'
        _workbook(book,trace=str(path),start=1095,end=1105,include_application=False)
        rows=read_windows(book,default_application='com.example.app')
        config=dict(_config('present_fence'),frame_platform='guest',analysis_intensity='low',workers=4)
        task=tasks.submit_window_task(workspace,'fence',rows,kind=kind,configuration=config)
    else:
        config=agent_config[0] if kind=='startup-agent' else dict(_config(),analysis_intensity='low',workers=4)
        task=tasks.submit_startup_task(workspace,'startup',[str(STARTUP_TRACE)],configuration=config)
    pool=ComputePool(1)
    pool.start()
    pool.register('attempt',(1,kind))
    try:
        result=tasks.execute_task(workspace,task['run_id'],compute_admission=ObservedClient(pool.address,'attempt',1))
        assert result['status']=='completed'
        assert len(grants)>=2 and set(grants)=={1}  # Main stage and reduction or native export.
    finally:
        pool.close()


def test_materialization_borrows_only_for_transfer_and_keeps_prepare_width(tmp_path, internal_tool, monkeypatch):
    from perfsage.workbench import version_downloads
    state, config = internal_tool
    app, client, headers, base = service(tmp_path, config)
    store = app.state.store
    version = client.post(base + '/version-import', headers=headers, json=dict(
        groups=[group(client, headers, base)], request_key='materialize'))
    assert version.status_code == 202, version.text
    key = version.json()['id']
    request = dict(dataset_ids=[key], kind='startup')
    with store.db() as db:
        dataset = db.execute('SELECT * FROM datasets WHERE id=?', (key,)).fetchone()
    job(store, 'materialize', project=dataset['project_id'], creator=dataset['creator'],
        request=json.dumps(request), attempt=1, status='running',
        projection=json.dumps(dict(allocated_workers=4, allocated_download_workers=1, shared_downloads=True)))
    with store.db() as db:
        row = db.execute("SELECT * FROM jobs WHERE id='materialize'").fetchone()
    pool = ComputePool(4, download_capacity=1)
    pool.start()
    pool.register('worker', (1, 'materialize'))
    admission = ComputeClient(pool.address, 'worker', 4)
    observations = []
    state['on_download'] = lambda: observations.append(('transfer', pool._call(lambda: pool.downloads.used)))
    prepare = version_downloads.prepare_dataset
    def observe_prepare(*args, **kwargs):
        observations.append(('prepare', pool._call(lambda: pool.downloads.used), kwargs['workers']))
        return prepare(*args, **kwargs)
    monkeypatch.setattr(version_downloads, 'prepare_dataset', observe_prepare)
    try:
        version_downloads.acquire_analysis_inputs(store, row, request, lambda: False,
            lambda *a, **k: None, download_admission=admission.acquire_download)
        assert observations == [('transfer', 1), ('prepare', 0, 4)]
    finally:
        pool.close()


def test_real_version_workers_share_one_download_slot(tmp_path, internal_tool):
    from test_native_parallel_1_sources_scopes import _config
    state, config = internal_tool
    state['same_execution'] = True
    app, client, headers, base = service(tmp_path / 'workspace', config)
    store = app.state.store
    with store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',
                   ('download-test', 'download-test', json.dumps(_config())))
    ids = []
    for number in (1, 2):
        name = 'version-' + str(number)
        version = client.post(base + '/version-import', headers=headers, json=dict(
            groups=[group(client, headers, base, number=number)], request_key=name))
        assert version.status_code == 202, version.text
        response = client.post(base + '/jobs', headers=headers, json=dict(
            request_key=name, dataset_ids=[version.json()['id']], profile_id='download-test',
            kind='trace', analysis_intensity='low', test_case_name='music'))
        assert response.status_code == 202, response.text
        ids.append(response.json()['id'])
    scheduler = Scheduler(store, dict(workers=2, download_workers=1, max_tasks=2)).start(background=False)
    pool = scheduler.compute_pool
    pool.register('hold', (0, 'hold'))
    try:
        with ComputeClient(pool.address, 'hold', 2).acquire_download(lambda: None):
            deadline = monotonic() + 90
            while pool._call(lambda: len(pool.downloads.ready)) < 2:
                scheduler.tick()
                assert monotonic() < deadline
                sleep(.05)
            assert list(scheduler.active) == ids
            assert not any(call['action'] == 'download' for call in state['calls'])
        deadline = monotonic() + 120
        while scheduler.active:
            scheduler.tick()
            assert monotonic() < deadline
            sleep(.05)
        with store.db() as db:
            statuses = [db.execute('SELECT status FROM jobs WHERE id=?', (key,)).fetchone()[0] for key in ids]
        assert all(s in ('completed', 'partial') for s in statuses), statuses
        assert [c['version_id'] for c in state['calls'] if c['action'] == 'download'] == ['b1', 'b2']
        assert pool._call(lambda: pool.downloads.used) == 0
    finally:
        scheduler.stop()


def test_blocked_shared_input_does_not_delay_version_worker(
        tmp_path, monkeypatch, internal_tool):
    from perfsage import native_unit
    from test_native_parallel_1_sources_scopes import _config
    native_unit.available_library()
    state, config = internal_tool
    state['same_execution'] = True
    app, client, headers, version_project = service(tmp_path / 'workspace', config)
    store = app.state.store
    mount = tmp_path / 'share'
    capture = mount / 'testcase_001' / 'hitrace'
    capture.mkdir(parents=True)
    (capture / 'local.ftrace').write_bytes(TRACE)
    configure(store, [dict(id='lab', label='Lab', path=str(mount))])
    root = client.get('/api/workbench/v1/roots').json()['items'][0]
    shared_project = '/api/workbench/v1/projects/' + root['project_id']
    data = client.post(shared_project + '/datasets', headers=headers, json=dict(
        sources=[dict(root_id=root['id'], relative_path='.', kind='trace', side='target')]))
    assert data.status_code == 202, data.text
    shared_dataset = data.json()['id']
    prepared = run_prepare(app, data.json()['job']['id'])
    assert prepared['status'] == 'completed', prepared
    version = client.post(version_project + '/version-import', headers=headers,
                          json=dict(groups=[group(client, headers, version_project)], request_key='version'))
    assert version.status_code == 202, version.text
    with store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',
                   ('compute-test', 'compute-test', json.dumps(_config())))

    def submit(project, dataset, name, case, **options):
        response = client.post(project + '/jobs', headers=headers, json=dict(
            request_key=name, dataset_ids=[dataset], profile_id='compute-test',
            kind='trace', analysis_intensity='low', test_case_name=case, **options))
        assert response.status_code == 202, response.text
        return response.json()['id']

    def job(job_id):
        with store.db() as db:
            return dict(db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone())

    def wait_for(predicate, *job_ids):
        deadline = monotonic() + 150
        while monotonic() < deadline:
            scheduler.tick()
            if predicate():
                return
            if any(job(key)['status'] in ('failed', 'cancelled', 'recovery_required') for key in job_ids):
                break
            sleep(.05)
        logs = [path.read_text(encoding='utf-8', errors='replace')[-4500:]
                for path in (store.root / 'logs').glob('*.log')]
        pytest.fail('condition not reached\n' + '\n'.join(logs))

    # Stall the shared worker while it is about to verify its registered
    # directory input. The version worker uses the normal provider and DLL.
    blocked = tmp_path / 'blocked'
    blocked_again = tmp_path / 'blocked-again'
    unblock = tmp_path / 'unblock'
    driver = tmp_path / 'slow_source.py'
    driver.write_text(
        'import sys\nfrom pathlib import Path\nfrom time import sleep\n'
        'from perfsage.workbench import worker\n'
        'blocked, unblock = map(Path, sys.argv[1:3])\n'
        'del sys.argv[1:3]\n'
        'original = worker.frozen_inputs\n'
        'def prepare(*args, **kwargs):\n'
        '    blocked.touch()\n'
        '    while not unblock.exists():\n'
        '        sleep(.05)\n'
        '    return original(*args, **kwargs)\n'
        'worker.frozen_inputs = prepare\n'
        'worker.main()\n', encoding='utf-8')
    from perfsage.workbench import scheduler as dispatcher
    normal_command = dispatcher.worker_command
    shared_job = submit(shared_project, shared_dataset, 'shared', 'testcase')
    other_shared_job = submit(shared_project, shared_dataset, 'shared-again', 'testcase',duration_threshold_ms=50)

    def command(store, job_id, attempt, token):
        if job_id in (shared_job, other_shared_job):
            marker=blocked if job_id==shared_job else blocked_again
            return [sys.executable, str(driver), str(marker), str(unblock),
                    str(store.root), job_id, str(attempt), token]
        return normal_command(store, job_id, attempt, token)

    monkeypatch.setattr(dispatcher, 'worker_command', command)
    scheduler = Scheduler(store, dict(workers=1, stop_grace_seconds=3)).start(background=False)
    try:
        wait_for(lambda: blocked.exists() and blocked_again.exists(), shared_job, other_shared_job)
        version_job = submit(version_project, version.json()['id'], 'version', 'music')
        version_log = store.root / 'logs' / (version_job + '-1.log')
        wait_for(lambda: version_log.is_file() and 'stage=native_unit status=running' in
                 version_log.read_text(encoding='utf-8', errors='replace'), version_job)
        assert any(call['action'] == 'download' for call in state['calls'])
        assert all(job(key)['status'] == 'running' for key in (shared_job, other_shared_job))
        assert not unblock.exists()
        unblock.touch()
        job_ids=(shared_job, other_shared_job, version_job)
        wait_for(lambda: all(job(key)['status'] in ('completed', 'partial') for key in job_ids), *job_ids)
    finally:
        unblock.touch()
        scheduler.stop()
