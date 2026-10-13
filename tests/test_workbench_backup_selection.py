import json
import sqlite3
from zipfile import ZipFile
import pytest
from perfsage.workbench.operations import backup,restore
from perfsage.workbench.storage import Store
from test_workbench_operations import sample


def prepared(tmp_path,status='completed',scope='run'):
    store,upload,report=sample(tmp_path);run=report.parent
    (run/'import.json').write_text(json.dumps(dict(schema='perfsage-vnext-import/1',cache_scope=scope)))
    (run/'analysis.json').write_text('{"conclusions": [], "evidence": ["kept"]}')
    cache=run/'c';cache.mkdir();(cache/'facts.bin').write_bytes(b'cached facts'*1000)
    checkpoints=run/'case-checkpoints';checkpoints.mkdir();(checkpoints/'resume.json').write_text('{"cursor":1}')
    db_path=run/'analysis-cache.sqlite'
    with sqlite3.connect(db_path) as db:db.execute('CREATE TABLE cache(value TEXT)')
    blobs=run/'analysis-cache.sqlite.artifacts';blobs.mkdir();(blobs/'facts.json.gz').write_bytes(b'cached blob')
    (run/'checkpoint-1.json').write_text('{"cursor":1}')
    (run/'evidence.json').write_text('{"fact":"kept"}')
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status=?,engine_run_id='run-one' WHERE id='j'",(status,))
    return store,upload,report,run


@pytest.mark.parametrize('status',['completed','partial','failed','cancelled','recovery_required'])
def test_update_selection_retains_results_uploads_and_unfinished_recovery(tmp_path,status):
    store,upload,report,run=prepared(tmp_path,status)
    events=[];archive=tmp_path/'selected.zip'
    result=backup(store,archive,full=True,omit_completed_work=True,progress=events.append)
    prefix=run.relative_to(store.root).as_posix()
    with ZipFile(archive) as zipped:
        names=set(zipped.namelist());manifest=json.loads(zipped.read('backup-manifest.json'))
        assert manifest['policy']=='completed_results_and_recovery'
        for name in ('report.html','analysis.json','import.json','evidence.json'):assert prefix+'/'+name in names
        assert upload.relative_to(store.root).as_posix() in names
        for name in ('c/facts.bin','case-checkpoints/resume.json','analysis-cache.sqlite','analysis-cache.sqlite.artifacts/facts.json.gz','checkpoint-1.json'):
            assert (prefix+'/'+name in names)==(status!='completed')
        assert bool(result['excluded'])==(status=='completed')
        assert {row['path'] for row in manifest['files']}|{'backup-manifest.json'}==names
    restore(archive,tmp_path/'restored')
    assert (tmp_path/'restored'/report.relative_to(store.root)).read_text()==report.read_text()
    assert (tmp_path/'restored'/upload.relative_to(store.root)).read_bytes()==upload.read_bytes()


@pytest.mark.parametrize('reason',['shared','missing_result','malformed','referenced','unfinished_owner','full'])
def test_ambiguous_or_required_work_data_and_regular_full_backup_are_preserved(tmp_path,reason):
    store,upload,report,run=prepared(tmp_path,scope='shared' if reason=='shared' else 'run')
    if reason=='missing_result':(run/'analysis.json').unlink()
    if reason=='malformed':(run/'import.json').write_text('[]')
    with store.db(write=True) as db:
        if reason=='referenced':db.execute("UPDATE assets SET storage_path=? WHERE id='a'",(str(run/'c/facts.bin'),))
        if reason=='unfinished_owner':
            db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,created,updated,engine_run_id) VALUES('pending','p','u','analysis','pending','digest','{}','partial',0,0,'run-one')")
    archive=tmp_path/'backup.zip'
    backup(store,archive,full=True,omit_completed_work=reason!='full')
    with ZipFile(archive) as zipped:assert (run/'c/facts.bin').relative_to(store.root).as_posix() in zipped.namelist()


def test_excluded_cache_is_neither_traversed_nor_read(tmp_path,monkeypatch):
    import os
    from pathlib import Path
    store,_,_,run=prepared(tmp_path);original_walk=os.walk;original_open=Path.open
    def walk(*args,**kwargs):
        for current,dirs,files in original_walk(*args,**kwargs):
            assert Path(current) not in (run/'c',run/'analysis-cache.sqlite.artifacts')
            yield current,dirs,files
    def open_file(path,*args,**kwargs):
        assert path!=run/'c/facts.bin'
        return original_open(path,*args,**kwargs)
    monkeypatch.setattr(os,'walk',walk);monkeypatch.setattr(Path,'open',open_file)
    backup(store,tmp_path/'backup.zip',full=True,omit_completed_work=True)


def test_registered_cache_blob_preserves_its_database_family(tmp_path):
    store,_,_,run=prepared(tmp_path)
    with store.db(write=True) as db:
        db.execute("UPDATE assets SET storage_path=? WHERE id='a'",(str(run/'analysis-cache.sqlite.artifacts/facts.json.gz'),))
    archive=tmp_path/'backup.zip';backup(store,archive,full=True,omit_completed_work=True)
    with ZipFile(archive) as zipped:
        for name in ('analysis-cache.sqlite','analysis-cache.sqlite.artifacts/facts.json.gz'):
            assert (run/name).relative_to(store.root).as_posix() in zipped.namelist()


def test_exclusion_does_not_bypass_root_alias_validation(tmp_path,monkeypatch):
    from perfsage.workbench import operations
    from perfsage.workbench.contracts import WorkbenchError
    store,_,_,run=prepared(tmp_path);original=operations.resolve_relative
    def resolve(root,relative):
        if str(relative)==str((run/'c').relative_to(root)):raise WorkbenchError('path_alias_forbidden')
        return original(root,relative)
    monkeypatch.setattr(operations,'resolve_relative',resolve)
    with pytest.raises(WorkbenchError,match='path_alias_forbidden'):
        backup(store,tmp_path/'backup.zip',full=True,omit_completed_work=True)


@pytest.mark.parametrize('status',['completed','partial','failed','cancelled'])
def test_update_omits_original_traces_and_archives_but_keeps_results_and_recovery(tmp_path,monkeypatch,status):
    from pathlib import Path
    store,upload,report,run=prepared(tmp_path,status)
    bundle=upload.with_name('original.zip');bundle.write_bytes(b'raw archive')
    loose=run/'unregistered.sys';loose.write_bytes(b'raw trace')
    windows=upload.with_name('windows.xlsx');windows.write_bytes(b'window data')
    with store.db(write=True) as db:
        db.execute("INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,kind) VALUES('zip','d','p','original.zip',?,11,'target','trace')",(str(bundle),))
        db.execute("INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,kind) VALUES('windows','d','p','windows.xlsx',?,11,'target','windows')",(str(windows),))
    original_open=Path.open
    def open_file(path,*args,**kwargs):
        assert path not in (upload,bundle,loose),'raw Trace content was read'
        return original_open(path,*args,**kwargs)
    archive=tmp_path/'update.zip'
    with monkeypatch.context() as patch:
        patch.setattr(Path,'open',open_file)
        backup(store,archive,full=True,omit_completed_work=True,omit_raw_traces=True)
    with ZipFile(archive) as zipped:
        names=set(zipped.namelist());manifest=json.loads(zipped.read('backup-manifest.json'))
        assert manifest['policy']=='results_and_recovery_without_raw_traces'
        for path in (upload,bundle,loose):
            relative=path.relative_to(store.root).as_posix()
            assert relative not in names and relative in manifest['raw_trace_references']
            assert path.exists()
        assert windows.relative_to(store.root).as_posix() in names
        assert report.relative_to(store.root).as_posix() in names
        assert ((run/'checkpoint-1.json').relative_to(store.root).as_posix() in names)==(status!='completed')
    restore(archive,tmp_path/'restored')
    with Store(tmp_path/'restored').db() as db:
        assert db.execute("SELECT available FROM assets WHERE id='a'").fetchone()[0]==0
        assert db.execute("SELECT available FROM assets WHERE id='zip'").fetchone()[0]==0
        assert db.execute("SELECT available FROM assets WHERE id='windows'").fetchone()[0]==1
        assert db.execute("SELECT state FROM artifacts WHERE id='report'").fetchone()[0]=='published'


def test_raw_asset_in_completed_cache_does_not_force_cache_backup(tmp_path):
    store,_,_,run=prepared(tmp_path)
    raw=run/'c/source.ftrace';raw.write_bytes(b'raw data')
    with store.db(write=True) as db:db.execute("UPDATE assets SET storage_path=? WHERE id='a'",(str(raw),))
    archive=tmp_path/'update.zip'
    backup(store,archive,full=True,omit_completed_work=True,omit_raw_traces=True)
    with ZipFile(archive) as zipped:
        assert not any(name.startswith((run/'c').relative_to(store.root).as_posix()+'/') for name in zipped.namelist())
        manifest=json.loads(zipped.read('backup-manifest.json'))
        assert raw.relative_to(store.root).as_posix() in manifest['raw_trace_references']
    assert raw.exists()


def test_trace_named_registered_evidence_is_retained(tmp_path):
    store,_,_,run=prepared(tmp_path)
    evidence=run/'evidence.ftrace';evidence.write_bytes(b'conclusion evidence')
    with store.db(write=True) as db:
        db.execute("INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access) VALUES('ev','j','p','evidence',?,'text/plain','read')",(str(evidence),))
    archive=tmp_path/'update.zip';backup(store,archive,full=True,omit_completed_work=True,omit_raw_traces=True)
    with ZipFile(archive) as zipped:assert zipped.read(evidence.relative_to(store.root).as_posix())==b'conclusion evidence'
