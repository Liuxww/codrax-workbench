"""Slow filesystem work must permit unrelated catalog writers to progress."""
from concurrent.futures import ThreadPoolExecutor
import json
import hashlib
from pathlib import Path
from threading import Event

import pytest

from test_workbench_version_lifecycle import store,dataset,job,asset
from test_workbench_inputs import environment
from perfsage.workbench.storage import encode
from perfsage.workbench.contracts import WorkbenchError


def _writer(store):
    with store.db(write=True) as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES('concurrent-proof','true')")


def _while_paused(store,operation,entered,resume,check=lambda:None):
    with ThreadPoolExecutor(2) as pool:
        work=pool.submit(operation)
        try:
            assert entered.wait(5)
            pool.submit(_writer,store).result(timeout=2)
            check()
        finally:resume.set()
        return work.result(timeout=5)


@pytest.mark.parametrize('kind',['dataset','version','case'])
def test_unlink_keeps_writer_free_and_input_unavailable(store,monkeypatch,kind):
    from perfsage.workbench.dataset_deletion import delete_dataset,require_available
    from perfsage.workbench.version_lifecycle import cleanup_finished
    from perfsage.workbench.version_release import release_item
    dataset(store);job(store,'running' if kind=='case' else 'completed');path=asset(store)
    key='object'
    with store.db(write=True) as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='v1'").fetchone()[0])
        request['version_completed']={key:'a1'}
        db.execute("UPDATE datasets SET request=? WHERE id='v1'",(encode(request),))
    entered,resume=Event(),Event();unlink=Path.unlink
    def slow(target,*args,**kwargs):
        if target==path:
            entered.set();assert resume.wait(8)
        return unlink(target,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',slow)
    operations=dict(dataset=lambda:delete_dataset(store,'v1',{'id':'u1'}),
                    version=lambda:cleanup_finished(store),
                    case=lambda:release_item(store,'v1',key,{'id':'j1','attempt':0}))
    def check():
        with store.db() as db:
            assert db.execute("SELECT available FROM assets WHERE id='a1'").fetchone()[0]==0
            if kind=='dataset':
                with pytest.raises(WorkbenchError):require_available(db,{},'v1')
            elif kind=='version':
                assert db.execute("SELECT status FROM datasets WHERE id='v1'").fetchone()[0]=='cleanup_pending'
            else:
                frozen=json.loads(db.execute("SELECT request FROM datasets WHERE id='v1'").fetchone()[0])
                assert frozen['version_release_pending'][key]=='a1'
    _while_paused(store,operations[kind],entered,resume,check)
    assert not path.exists()


def test_failed_case_release_retries_its_tombstone_and_preserves_new_sources(store,monkeypatch):
    from perfsage.workbench.version_release import release_item
    dataset(store);job(store,'running');path=asset(store)
    with store.db(write=True) as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='v1'").fetchone()[0])
        request.update(version_completed={'object':'a1'},sources=[{'asset_id':'a1'}])
        db.execute("UPDATE datasets SET request=? WHERE id='v1'",(encode(request),))
    unlink=Path.unlink
    def fail(target,*args,**kwargs):
        if target==path:raise PermissionError('synthetic disk failure')
        return unlink(target,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',fail)
    with pytest.raises(PermissionError):release_item(store,'v1','object',{'id':'j1','attempt':0})
    with store.db(write=True) as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='v1'").fetchone()[0])
        assert request['version_completed']['object']=='a1'
        assert request['version_observed_content']['object'][0]==len(b'synthetic')
        request['sources'].append({'asset_id':'new-case'})
        db.execute("UPDATE datasets SET request=? WHERE id='v1'",(encode(request),))
    monkeypatch.setattr(Path,'unlink',unlink)
    release_item(store,'v1','object',{'id':'j1','attempt':0})
    with store.db() as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='v1'").fetchone()[0])
        assert request['sources']==[{'asset_id':'new-case'}]
        assert request['version_completed']=={} and 'version_release_pending' not in request


def test_direct_upload_flush_does_not_hold_catalog_writer(environment):
    from perfsage.workbench.inputs import UploadSink
    store,_=environment;sink=UploadSink(store,'project','user','direct.sys')
    entered,resume=Event(),Event();original=sink.stream
    class SlowStream:
        def write(self,block):return original.write(block)
        def flush(self):entered.set();assert resume.wait(8);return original.flush()
        def close(self):return original.close()
    sink.stream=SlowStream()
    try:_while_paused(store,lambda:sink.write(b'trace'),entered,resume)
    finally:sink.abort()


def test_publication_fsync_does_not_hold_catalog_writer_or_scan_history(environment,monkeypatch):
    import os
    from perfsage.workbench.inputs import UploadSink
    store,_=environment;sink=UploadSink(store,'project','user','direct.sys');sink.write(b'trace')
    entered,resume=Event(),Event();original=os.fsync;descriptor=sink.stream.fileno()
    def slow(fd):
        if fd==descriptor:entered.set();assert resume.wait(8)
        return original(fd)
    def forbidden():raise AssertionError('publication scanned historical files')
    monkeypatch.setattr(os,'fsync',slow)
    monkeypatch.setattr(sink,'_disk_usage',forbidden)
    accepted=_while_paused(store,sink.finish,entered,resume)
    assert accepted['asset_id']==sink.asset_id


def test_acquisition_recovers_interrupted_release_before_redownload(store,monkeypatch):
    from types import SimpleNamespace
    from perfsage.workbench.version_release import release_item
    from perfsage.workbench.version_transfer import acquire_item
    from perfsage.workbench import version_path_downloads
    dataset(store);job(store,'running');path=asset(store)
    digest=hashlib.sha256(b'synthetic').hexdigest();key=encode(['selection','item'])
    with store.db(write=True) as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='v1'").fetchone()[0])
        request.update(version_completed={key:'a1'},sources=[{'asset_id':'a1'}])
        db.execute("UPDATE datasets SET request=? WHERE id='v1'",(encode(request),))
        db.execute("UPDATE assets SET sha256=? WHERE id='a1'",(digest,))
    unlink=Path.unlink
    def fail(target,*args,**kwargs):
        if target==path:raise PermissionError('interrupted release')
        return unlink(target,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',fail)
    owner={'id':'j1','project_id':'p1','attempt':0}
    with pytest.raises(PermissionError):release_item(store,'v1',key,owner)
    monkeypatch.setattr(Path,'unlink',unlink)
    def download(settings,remote,sink,*args):sink.write(b'synthetic')
    monkeypatch.setattr(version_path_downloads,'download_path',download)
    acquired=acquire_item(store,owner,{'id':'v1','creator':'u1'},{'limits':{}},
        SimpleNamespace(settings={'download':{'configured':True},'download_seconds':60}),
        {'selection_id':'selection','side':'target'},
        {'id':'item','name':'new.ftrace','size':9,'sha256':digest,'file_path':'remote'},
        'context','trace',lambda:False)
    assert acquired['id']!='a1' and acquired['available']==1 and acquired['sha256']==digest
    assert not path.exists()
    with store.db() as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='v1'").fetchone()[0])
        assert request['version_completed'][key]==acquired['id']
        assert 'version_release_pending' not in request


def test_deletion_rejects_job_resumed_during_filesystem_planning(store,monkeypatch):
    from perfsage.workbench import dataset_deletion
    dataset(store);job(store,'completed');path=asset(store)
    original=dataset_deletion._plan
    def resumed(*args):
        plan=original(*args)
        with store.db(write=True) as db:db.execute("UPDATE jobs SET status='queued' WHERE id='j1'")
        return plan
    monkeypatch.setattr(dataset_deletion,'_plan',resumed)
    with pytest.raises(WorkbenchError,match='dataset_in_use'):
        dataset_deletion.delete_dataset(store,'v1',{'id':'u1'})
    assert path.exists()
    with store.db() as db:assert db.execute("SELECT available FROM assets WHERE id='a1'").fetchone()[0]==1


@pytest.mark.parametrize('cancel',[False,True])
def test_evidence_encoding_is_outside_writer_and_publication_rechecks_cancel(store,monkeypatch,cancel):
    from perfsage.workbench import artifacts
    dataset(store);job(store,'running');path=asset(store)
    output=store.project_dir('p1')/'analysis.json'
    output.write_text(encode({'trace_path':str(path),'start_ns':1,'end_ns':2}))
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET engine_run_id='run' WHERE id='j1'")
        db.execute("UPDATE datasets SET manifest=? WHERE id='v1'",(encode({'entries':[
            {'kind':'trace','path':str(path),'asset_id':'a1','side':'target','name':'trace'}]}),))
    entered,resume=Event(),Event();original=artifacts.encode
    def slow(value):
        if isinstance(value,dict) and value.get('capture_id')=='a1':
            entered.set();assert resume.wait(8)
        return original(value)
    monkeypatch.setattr(artifacts,'encode',slow)
    def alter():
        if cancel:
            with store.db(write=True) as db:db.execute("UPDATE jobs SET cancel_requested=1 WHERE id='j1'")
    _while_paused(store,lambda:artifacts.publish_job(store,'j1',
        {'status':'completed','run_id':'run','artifacts':{'analysis.json':str(output)}},attempt=0),
        entered,resume,alter)
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0]==int(not cancel)
        assert db.execute('SELECT COUNT(*) FROM evidence').fetchone()[0]==int(not cancel)


def test_reuse_probes_files_before_writer_and_revalidates_artifact_registration(store,monkeypatch):
    from perfsage.workbench.analysis_reuse import verified_report_paths,reusable_job_id
    dataset(store);job(store,'completed')
    report=store.project_dir('p1')/'report.html';report.write_text('report')
    with store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access) VALUES(?,?,?,?,?,?,?)',
                   ('report','j1','p1','report.html',str(report),'text/html','report'))
    entered,resume=Event(),Event();original=Path.is_file
    def slow(path):
        if path==report:entered.set();assert resume.wait(8)
        return original(path)
    monkeypatch.setattr(Path,'is_file',slow)
    verified=_while_paused(store,lambda:verified_report_paths(store,None,'j1'),entered,resume)
    def forbidden(path):raise AssertionError('filesystem probe inside writer')
    monkeypatch.setattr(Path,'is_file',forbidden)
    with store.db(write=True) as db:
        assert reusable_job_id(db,'j1',verified_paths=verified)['id']=='j1'
        db.execute("UPDATE artifacts SET state='archived' WHERE id='report'")
        assert reusable_job_id(db,'j1',verified_paths=verified) is None
