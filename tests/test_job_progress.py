"""SQLite contention must not block or fail byte transfer and live progress."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
from pathlib import Path

from test_workbench_scheduler import store,job,get_job
from test_workbench_inputs import environment
from perfsage.workbench.job_progress import ProgressWriter,read_progress,with_progress
from perfsage.workbench.worker import finish,save_projection


def test_parallel_200mib_downloads_and_progress_complete_with_writer_locked(environment,monkeypatch):
    from perfsage.workbench.inputs import UploadSink
    store,_=environment;original=store.db;writes=[]
    @contextmanager
    def measured(write=False):
        if write:writes.append(True)
        with original(write=write) as db:yield db
    monkeypatch.setattr(store,'db',measured)
    sinks=[UploadSink(store,'project','user','download%d.sys'%i,serialize_stream_writes=False) for i in range(2)]
    progress=[ProgressWriter(store.root,'job%d'%i,1) for i in range(2)]
    block=b'x'*(1024*1024)
    def download(index):
        for _ in range(200):
            sinks[index].write(block)
            progress[index]('download',downloaded_bytes=sinks[index].size)
        progress[index].flush()
    try:
        with original(write=True),ThreadPoolExecutor(2) as pool:
            futures=[pool.submit(download,i) for i in range(2)]
            for future in futures:future.result(timeout=15)
        assert not writes
        for i in range(2):
            assert read_progress(store.root,'job%d'%i,1)['downloaded_bytes']==200*1024*1024
            sinks[i].finish()
        assert len(writes)==2  # one durable asset publication per file
    finally:
        for sink in sinks:sink.abort();sink.destination.unlink(missing_ok=True)


def test_worker_and_monitor_merge_without_overriding_admission_or_new_attempt(store):
    job(store,'live',status='running',attempt=1)
    writer=ProgressWriter(store.root,'live',1);monitor=ProgressWriter(store.root,'live',1,'monitor')
    writer('download',downloaded_files=1,allocated_workers=999,resume_actor='other')
    monitor(None,resources={'uss_bytes':12});monitor.flush()
    current=get_job(store,'live');projection=json.loads(current['projection'])
    assert projection['phase']=='download' and projection['resources']['uss_bytes']==12
    assert 'allocated_workers' not in projection and 'resume_actor' not in projection
    with store.db(write=True) as db:db.execute("UPDATE jobs SET attempt=2 WHERE id='live'")
    assert read_progress(store.root,'live',2)=={}
    with store.db() as db:
        assert json.loads(with_progress(store.root,db.execute("SELECT * FROM jobs WHERE id='live'").fetchone())['projection'])=={}


def test_finish_merges_snapshot_in_status_transaction_and_terminal_ignores_late_progress(store):
    job(store,'live',status='running',attempt=1)
    save_projection(store,'live',1,'analysis',downloaded_files=20)
    finish(store,'live',1,'completed')
    save_projection(store,'live',1,'download',downloaded_files=100)
    row=get_job(store,'live');assert row['status']=='completed'
    assert json.loads(row['projection'])['downloaded_files']==20
    assert json.loads(row['projection'])['phase']=='analysis'


def test_progress_io_or_encoding_failure_does_not_fail_core_work(store,monkeypatch):
    job(store,'live',status='running',attempt=1)
    replace=__import__('os').replace
    def denied(*args):raise PermissionError('telemetry destination unavailable')
    monkeypatch.setattr('perfsage.workbench.job_progress.os.replace',denied)
    writer=ProgressWriter(store.root,'live',1)
    writer('download',downloaded_files=1);writer.flush()
    monkeypatch.setattr('perfsage.workbench.job_progress.os.replace',replace)
    writer.flush()
    assert read_progress(store.root,'live',1)['downloaded_files']==1
    writer('download',downloaded_bytes=object());writer.flush()
    finish(store,'live',1,'completed')
    assert get_job(store,'live')['status']=='completed'


def test_monitor_cannot_replace_publication_progress_with_old_analysis_progress(store):
    job(store,'live',status='running',attempt=1)
    writer=ProgressWriter(store.root,'live',1)
    monitor=ProgressWriter(store.root,'live',1,'monitor')
    monitor('analysis',execution_progress={'stage':'parse','finished':1})
    writer('publication',execution_progress={'stage':'publication','finished':1,'total':1})
    monitor('publication',resources={'uss_bytes':20})
    # A resource-only update must not refresh an old engine progress event.
    progress=read_progress(store.root,'live',1)
    assert progress['phase']=='publication'
    assert progress['execution_progress']['stage']=='publication'


def test_task_steps_come_from_the_read_path_and_never_reach_the_projection(store):
    from perfsage.workbench.job_progress import with_progress
    job(store,'live',status='running',attempt=1)
    monitor=ProgressWriter(store.root,'live',1,'monitor')
    monitor('analysis',execution_progress={'stage':'investigate','finished':3,'total':40,'unit':'frames'})
    monitor.flush()
    with store.db() as db:row=db.execute("SELECT * FROM jobs WHERE id='live'").fetchone()
    execution=json.loads(with_progress(store.root,row)['projection'])['execution_progress']
    assert (execution['stage'],execution['finished'],execution['total'])==('investigate',3,40)
    assert (execution['step_index'],execution['step_total'],execution['step_label'])==(3,6,'逐用例/逐帧分析')
    # Derived on read only: the stored projection keeps the engine's own fields.
    with store.db() as db:stored=db.execute("SELECT projection FROM jobs WHERE id='live'").fetchone()[0]
    assert 'step_index' not in (stored or '')
    finish(store,'live',1,'completed')
    with store.db() as db:row=db.execute("SELECT * FROM jobs WHERE id='live'").fetchone()
    assert 'step_index' not in json.loads(with_progress(store.root,row)['projection']).get('execution_progress',{})
