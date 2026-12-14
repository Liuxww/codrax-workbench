"""Batch durability and completion consumption at real lock/cleanup boundaries."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager,closing
from threading import Event,Thread,Barrier
from multiprocessing import get_context
import sqlite3

import pytest

from perfsage.native_unit import NativeUnitCancelled
from perfsage.vnext import completed_frames as frames
from perfsage.vnext.case_scheduler import prepared_batches
from perfsage.vnext.task_publication import PublicationGate
from test_completed_frames_concurrency import case


def large_case(index=0,count=1101):
    request,outcome=case(index)
    outcome['analysis']['findings']=[dict(observation_id=f'f-{index}-{i}',
        frame_result_complete=True,payload='汉字'*80) for i in range(count)]
    return request,outcome


def test_batches_keep_full_results_and_publish_header_last(tmp_path,monkeypatch):
    request,outcome=large_case();gate=PublicationGate(tmp_path,'run');counts=[]
    def count():
        with closing(sqlite3.connect(frames.database_path(tmp_path,request))) as db:
            counts.append((db.execute('SELECT count(*) FROM frame_result').fetchone()[0],
                           db.execute('SELECT count(*) FROM completed_unit').fetchone()[0]))
    commit=frames._commit_rows
    def observed(*args):
        result=commit(*args);count();return result
    monkeypatch.setattr(frames,'_commit_rows',observed)
    @contextmanager
    def guard():
        with gate.hold():yield
        count()
    frames.save(tmp_path,request,outcome,guard,lambda:False)
    assert counts==[(500,0),(1000,0),(1101,0),(1101,1)]
    assert frames.load(tmp_path,request)[0]==outcome


def test_writer_uses_wal_normal_for_recomputable_results(tmp_path,monkeypatch):
    connect=sqlite3.connect;settings=[]
    class Connection(sqlite3.Connection):
        def executemany(self,sql,rows):
            settings.append((self.execute('PRAGMA journal_mode').fetchone()[0],
                             self.execute('PRAGMA synchronous').fetchone()[0]))
            return super().executemany(sql,rows)
    monkeypatch.setattr(frames.sqlite3,'connect',lambda *a,**kw:connect(*a,**dict(kw,factory=Connection)))
    frames.save(tmp_path,*large_case(count=501),PublicationGate(tmp_path,'run').hold,lambda:False)
    assert settings==[('wal',1),('wal',1)]


def test_byte_limit_and_encoding_stay_outside_publication_lock(tmp_path,monkeypatch):
    request,outcome=large_case(count=9);held=[False];commits=[];batches=[]
    monkeypatch.setattr(frames,'_BATCH_BYTES',800)
    commit=frames._commit_rows
    def batch(*args):
        batches.append(sum(len(row[3].encode('utf8')) for row in args[1]))
        return commit(*args)
    monkeypatch.setattr(frames,'_commit_rows',batch)
    encode=frames._encode
    def outside(value):
        assert not held[0]
        return encode(value)
    monkeypatch.setattr(frames,'_encode',outside)
    @contextmanager
    def guard():
        held[0]=True
        try:yield
        finally:held[0]=False;commits.append(True)
    frames.save(tmp_path,request,outcome,guard,lambda:False)
    assert len(commits)==1  # Only the completion header takes the task fence.
    assert len(batches)>1 and max(batches)<=800
    assert frames.load(tmp_path,request)[0]==outcome


def test_oversized_single_frame_is_committed_alone_without_dropping_payload(tmp_path,monkeypatch):
    from contextlib import nullcontext
    request,outcome=large_case(count=3)
    outcome['analysis']['findings'][0]['payload']='x'*(5*1024*1024)
    commit=frames._commit_rows;batches=[]
    def observed(*args):
        batches.append((len(args[1]),sum(len(row[3].encode('utf8')) for row in args[1])))
        return commit(*args)
    monkeypatch.setattr(frames,'_commit_rows',observed)
    frames.save(tmp_path,request,outcome,nullcontext,lambda:False)
    assert batches[0][0]==1 and batches[0][1]>frames._BATCH_BYTES
    assert batches[1][0]==2 and batches[1][1]<frames._BATCH_BYTES
    assert frames.load(tmp_path,request)[0]==outcome


def test_cancel_mid_transaction_rolls_back_only_current_batch_and_resumes(tmp_path,monkeypatch):
    request,outcome=large_case();stopped=Event();insertions=[0]
    connect=sqlite3.connect
    class Connection(sqlite3.Connection):
        def executemany(self,sql,rows):
            def interrupted():
                for row in rows:
                    insertions[0]+=1
                    if insertions[0]==520:stopped.set()
                    yield row
            return super().executemany(sql,interrupted())
    monkeypatch.setattr(frames.sqlite3,'connect',lambda *a,**kw:connect(*a,**dict(kw,factory=Connection)))
    with pytest.raises(NativeUnitCancelled):
        frames.save(tmp_path,request,outcome,PublicationGate(tmp_path,'run').hold,stopped.is_set)
    saved,reusable=frames.load(tmp_path,request)
    assert saved is None and len(reusable)==500
    stopped.clear()
    frames.save(tmp_path,request,outcome,PublicationGate(tmp_path,'run').hold,stopped.is_set)
    assert frames.load(tmp_path,request)[0]==outcome
    with closing(connect(frames.database_path(tmp_path,request))) as db:
        assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)


def test_cancel_waiting_for_publication_leaves_no_completed_header(tmp_path):
    request,outcome=large_case();gate=PublicationGate(tmp_path,'run')
    waiting=Event();stop=Event()
    @contextmanager
    def guard():
        waiting.set()
        with gate.hold():yield
    with ThreadPoolExecutor(max_workers=1) as pool:
        with gate.hold():
            future=pool.submit(frames.save,tmp_path,request,outcome,guard,stop.is_set)
            assert waiting.wait(5);stop.set()
        with pytest.raises(NativeUnitCancelled):future.result(timeout=5)
    saved,reusable=frames.load(tmp_path,request)
    assert saved is None and len(reusable)==1101


def planned(count=8):
    return [dict(id=i,batch={'sources':[{}]}) for i in range(count)]


def test_completed_tail_is_released_and_refills_while_head_is_slow():
    head=Event();tail_released=Event();refilled=Event();released=[];retired=[]
    def prepare(job,slots,done):
        done()
        if job['id']==0:assert head.wait(5)
        if job['id']==4:refilled.set()
        return job['id']
    def release(value):
        released.append(value)
        if value==1:tail_released.set()
    def unblock():
        assert tail_released.wait(5)
        assert refilled.wait(5)
        head.set()
    owner=Thread(target=unblock);owner.start()
    try:
        with prepared_batches(planned(),2,prepare,release,lambda:None,completion_slots=1,
                max_job_slots=1,ordered=False,retire=lambda job:retired.append(job['id'])) as results:
            assert sorted(value for _,value in results)==list(range(8))
    finally:head.set();owner.join(6)
    assert released[0]!=0 and sorted(released)==sorted(retired)==list(range(8))


def test_slow_cleanup_does_not_hold_scheduler_lock():
    cleanup=Event();callback=Event();released=[]
    def prepare(job,slots,done):
        if job['id']==1:
            assert cleanup.wait(5)
            done();callback.set()
        else:done()
        return job['id']
    def release(value):
        released.append(value)
        if value==0:
            cleanup.set()
            assert callback.wait(5), 'cleanup retained the scheduler lock'
    with prepared_batches(planned(2),2,prepare,release,lambda:None,
            completion_slots=1,max_job_slots=1,ordered=False) as results:list(results)
    assert sorted(released)==[0,1]


def test_later_failure_keeps_earlier_failure_priority_and_drains():
    later=Event();released=[];retired=[];earlier=ValueError('earlier computation')
    def prepare(job,slots):
        if job['id']==0:
            assert later.wait(5)
            raise earlier
        if job['id']==1:
            later.set();raise RuntimeError('later computation')
        return job['id']
    with pytest.raises(ValueError) as caught:
        with prepared_batches(planned(3),3,prepare,released.append,lambda:None,
                ordered=False,retire=lambda job:retired.append(job['id'])) as results:list(results)
    assert caught.value is earlier
    assert len(retired)==len(set(retired)) and {0,1}<=set(retired)


@pytest.mark.parametrize('cancel',[False,True])
def test_completion_cleanup_failure_or_cancel_drains_once(cancel):
    stop=Event();both=Event();started=[];released=[];retired=[]
    def check():
        if stop.is_set():raise NativeUnitCancelled('controlled cancellation')
    def prepare(job,slots):
        started.append(job['id'])
        if len(started)==2:both.set()
        assert both.wait(5)
        return job['id']
    def release(value):
        released.append(value)
        if len(released)==1:
            if cancel:stop.set()
            else:raise OSError('controlled cleanup failure')
    with pytest.raises(NativeUnitCancelled if cancel else OSError):
        with prepared_batches(planned(5),2,prepare,release,check,ordered=False,
                completion_slots=None,retire=lambda job:retired.append(job['id'])) as results:list(results)
    assert sorted(released)==sorted(started)==sorted(retired)
    assert len(released)==len(set(released))


def test_prefetch_retirement_does_not_hold_admission_lock():
    from perfsage.vnext.source_prefetch import SourcePrefetch
    job=dict(batch={'sources':[dict(source_id='s',acquisition_ref='a',size_bytes=1)]})
    class Owner(SourcePrefetch):
        def _retire(self,job,weight):
            acquired=Event()
            def observer():
                with self.guard:acquired.set()
            thread=Thread(target=observer);thread.start()
            try:assert acquired.wait(5), 'retirement retained prefetch lock'
            finally:thread.join(6)
            return weight
    with Owner([job],1,None,lambda rows,check:rows,lambda:None,lambda job:True) as owner:
        with owner.guard:
            assert owner.guard.wait_for(lambda:id(job) in owner.futures,timeout=5)
        owner.acquired(job['batch']['sources']);owner.release(job)
        assert not owner.futures and owner.resident==0


def test_32_multibatch_writers_share_gate_and_replay_all_rows(tmp_path):
    start=Barrier(32);gate=PublicationGate(tmp_path,'run')
    def save(index):
        request,outcome=large_case(index,count=501)
        start.wait(timeout=15)
        frames.save(tmp_path,request,outcome,gate.hold,lambda:False)
        assert frames.load(tmp_path,request)[0]==outcome
    with ThreadPoolExecutor(max_workers=32) as pool:list(pool.map(save,range(32)))
    assert len(list((tmp_path/'completed-frames').glob('*.sqlite')))==32
    for index in range(32):
        with closing(sqlite3.connect(frames.database_path(tmp_path,large_case(index)[0]))) as db:
            assert db.execute('PRAGMA integrity_check').fetchone()==('ok',)
            assert db.execute('SELECT count(*) FROM frame_result').fetchone()==(501,)
            assert db.execute('SELECT count(*) FROM completed_unit').fetchone()==(1,)


def _crash_writer(run,persisted,pause):
    request,outcome=large_case();count=[0];connect=sqlite3.connect
    class Connection(sqlite3.Connection):
        def executemany(self,sql,rows):
            def interrupted():
                for row in rows:
                    count[0]+=1
                    if count[0]==520:
                        persisted.set();pause.wait(60)
                    yield row
            return super().executemany(sql,interrupted())
    frames.sqlite3.connect=lambda *a,**kw:connect(*a,**dict(kw,factory=Connection))
    frames.save(run,request,outcome,PublicationGate(run,'run').hold,lambda:False)


def test_process_exit_keeps_committed_batch_and_releases_os_gate(tmp_path):
    context=get_context('spawn');persisted=context.Event();pause=context.Event()
    child=context.Process(target=_crash_writer,args=(tmp_path,persisted,pause));child.start()
    try:
        assert persisted.wait(20)
        child.terminate();child.join(10)
        assert not child.is_alive()
    finally:
        # A killed process may own an Event's internal semaphore. Never touch
        # its IPC primitives after termination; only reap the owned process.
        if child.is_alive():child.terminate();child.join(10)
    request,outcome=large_case()
    saved,reusable=frames.load(tmp_path,request)
    assert saved is None and len(reusable)==500
    frames.save(tmp_path,request,outcome,PublicationGate(tmp_path,'run').hold,lambda:False)
    assert frames.load(tmp_path,request)[0]==outcome


def test_reviewed_runtime_aliases_reject_unknown_bytes():
    from pathlib import Path
    import json,hashlib
    root=Path(frames.__file__).resolve().parents[1]
    policy=json.loads((root/'vnext/resume_compatibility.json').read_text(encoding='utf8'))
    for rel in ['vnext/completed_frames.py','vnext/case_scheduler.py',
                'vnext/native_execution.py','vnext/source_prefetch.py','runtime/analysis_child.py']:
        digest=hashlib.sha256((root/rel).read_bytes()).hexdigest()
        reviewed=policy['canonical_sources'].get(rel,{}).get(digest,digest)
        matches=[group for group in policy['sources'][rel] if reviewed in group]
        assert len(matches)==1 and len(matches[0])>=2
        assert 'unreviewed-runtime-code' not in matches[0]


def test_cancelled_native_execution_keeps_consumed_stage_metrics(tmp_path,monkeypatch):
    from contextlib import nullcontext
    from perfsage.vnext import native_execution as execution
    from test_native_execution_n01 import _job,_outcome
    stop=Event();metrics=[];job=_job()
    monkeypatch.setattr(execution.native_unit,'execute',lambda request,**kw:_outcome(request))
    monkeypatch.setattr(execution,'prepare_sources',lambda *a,**kw:([],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *a:None)
    def published(*args,**kwargs):
        if kwargs.get('status')=='completed':stop.set()
    monkeypatch.setattr(execution,'append_event',published)
    with pytest.raises(NativeUnitCancelled):
        execution._execute_jobs(tmp_path,[job],{'budgets':{'max_trace_bytes':1024}},
            2,nullcontext,stop.is_set,resume=False,stage_metrics=metrics)
    assert len(metrics)==1 and metrics[0]['cache_hit'] is False


@pytest.mark.parametrize('relative',[
    'vnext/completed_frames.py','vnext/window_tasks.py','vnext/native_execution.py',
    'vnext/case_scheduler.py','vnext/source_prefetch.py','runtime/analysis_child.py'])
def test_reviewed_source_aliases_survive_git_newline_conversion(relative):
    from pathlib import Path
    import json,hashlib
    root=Path(frames.__file__).resolve().parents[1]
    policy=json.loads((root/'vnext/resume_compatibility.json').read_text('utf8'))
    groups=policy['sources'][relative]
    aliases=policy['canonical_sources'].get(relative,{})
    lf=(root/relative).read_bytes().replace(b'\r\n',b'\n')
    reviewed=[]
    for value in (lf,lf.replace(b'\n',b'\r\n')):
        digest=hashlib.sha256(value).hexdigest()
        reviewed.append(next(g for g in groups if aliases.get(digest,digest) in g))
        unknown=hashlib.sha256(value+b'\n# unreviewed change\n').hexdigest()
        assert unknown not in aliases and not any(unknown in g for g in groups)
    # The task protocol retains separate reviewed LF and CRLF lineages.
    assert (reviewed[0]==reviewed[1]) == (relative!='vnext/window_tasks.py')
