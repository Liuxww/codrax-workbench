"""Result archive transfers preserve registered artifacts and never touch inputs."""
import json
import time
from pathlib import Path
import pytest
from test_workbench_app import service
from test_workbench_artifacts import registered
from perfsage.workbench.artifacts import publish_job
from perfsage.workbench.result_archives import ResultArchives,summary,validate_root
from perfsage.workbench.contracts import WorkbenchError


def setup_archive(service,tmp_path,indexed=False):
    store,result=registered(service)
    if indexed:
        from perfsage.vnext.result_store import write_result
        path=Path(result['artifacts']['analysis.json'])
        write_result(path,json.loads(path.read_text(encoding='utf8')))
    publish_job(store,'job',result,attempt=1)
    remote=tmp_path.parent/(tmp_path.name+'-capacity-server');remote.mkdir()
    manager=ResultArchives(store,str(remote))
    with store.db() as db:
        job=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
        actor=dict(db.execute('SELECT * FROM users WHERE id=?',(job['creator'],)).fetchone())
    with store.db(write=True) as db:db.execute("UPDATE jobs SET status='completed' WHERE id='job'")
    job['status']='completed'
    return store,result,remote,manager,job,actor


def test_indexed_result_archive_restores_readable_standalone_file(service,tmp_path):
    from perfsage.vnext.result_store import read_result
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path,indexed=True)
    path=Path(result['artifacts']['analysis.json']);expected=read_result(path)
    try:
        manager.submit(job,'archive',actor);assert wait(manager,store)=='archived'
        manager.submit(job,'load-results',actor);assert wait(manager,store)=='local'
        with store.db() as db:loaded=db.execute("SELECT path FROM artifacts WHERE name='analysis.json'").fetchone()[0]
        assert read_result(loaded)==expected
    finally:manager.pool.shutdown(wait=True)


def wait(manager,store):
    deadline=time.monotonic()+10
    while True:
        with store.db() as db:state=summary(db,'job')['state']
        if state not in ('archiving','restoring'):
            manager.pool.submit(lambda:None).result(timeout=10)
            return state
        if time.monotonic()>deadline:pytest.fail('transfer did not complete')
        time.sleep(.02)


def test_archive_carries_internal_snapshot_and_restore_does_not_reinvestigate(service,tmp_path,monkeypatch):
    from perfsage.vnext.frame_explanation_assets import prepare,asset_path,open_asset
    from perfsage.vnext.result_store import ResultReader
    from perfsage.analysis import pipeline
    from perfsage.workbench.result_artifact_names import FRAME_EXPLANATIONS
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path,indexed=True)
    path=Path(result['artifacts']['analysis.json']);prepare(path)
    snapshot=asset_path(path);expected=snapshot.read_bytes()
    try:
        manager.submit(job,'archive',actor);assert wait(manager,store)=='archived'
        assert not path.exists() and not snapshot.exists()
        with store.db() as db:
            row=dict(db.execute('SELECT * FROM artifacts WHERE job_id=? AND name=?',(job['id'],FRAME_EXPLANATIONS)).fetchone())
            assert row['access']=='internal' and row['state']=='archived'
        manager.submit(job,'load-results',actor);assert wait(manager,store)=='local'
        assert snapshot.read_bytes()==expected and open_asset(ResultReader(path)) is not None
        def forbidden(*args,**kwargs):raise AssertionError('restored snapshot caused investigation')
        monkeypatch.setattr(pipeline,'frame_mechanism_results',forbidden)
        prepare(path)
        _,client,_,_,_=service
        items=client.get('/api/workbench/v1/jobs/job/artifacts').json()['items']
        assert not any(item['name']==FRAME_EXPLANATIONS for item in items)
        for operation in ('online','download'):
            assert client.get('/api/workbench/v1/artifacts/'+row['id']+'/'+operation).status_code==404
    finally:manager.pool.shutdown(wait=True)


def test_unbound_legacy_snapshot_does_not_archive_or_delete_files(service,tmp_path):
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.result_store import write_result
    store,result,_,manager,job,actor=setup_archive(service,tmp_path,indexed=True)
    path=Path(result['artifacts']['analysis.json']);snapshot=prepare(path)
    write_result(snapshot,dict(schema='codrax-frame-explanations/1',source_identity=[],source_sha256='wrong',findings=[]))
    original=path.read_bytes()
    try:
        manager.submit(job,'archive',actor);assert wait(manager,store)=='archive_failed'
        assert path.read_bytes()==original and snapshot.is_file()
        with store.db() as db:
            assert db.execute('SELECT COUNT(*) FROM artifacts WHERE state=\'archived\'').fetchone()[0]==0
    finally:manager.pool.shutdown(wait=True)


def test_registered_v1_upgrade_receipt_allows_safe_archive(service,tmp_path):
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.result_store import ResultReader,write_result
    from perfsage.workbench.artifacts import _digest
    from perfsage.workbench.result_artifact_names import FRAME_EXPLANATIONS
    store,result,_,manager,job,actor=setup_archive(service,tmp_path,indexed=True)
    path=Path(result['artifacts']['analysis.json']);snapshot=prepare(path)
    reader=ResultReader(snapshot);header=reader.read_metadata();records=list(reader.iter_findings())
    write_result(snapshot,dict(schema='codrax-frame-explanations/1',source_identity=header['source_identity'],
        source_sha256=header['source_sha256'],findings=records))
    old_digest=_digest(snapshot)
    try:
        manager._register_explanations(job,actor)
        prepare(path)
        assert ResultReader(snapshot).read_metadata()['supersedes_sha256']==old_digest
        manager.submit(job,'archive',actor);assert wait(manager,store)=='archived'
        manager.submit(job,'load-results',actor);assert wait(manager,store)=='local'
        with store.db() as db:
            assert db.execute('SELECT sha256 FROM artifacts WHERE name=?',(FRAME_EXPLANATIONS,)).fetchone()[0]==_digest(snapshot)
        assert list(ResultReader(snapshot).iter_findings())==records
    finally:manager.pool.shutdown(wait=True)


def test_existing_result_snapshot_round_trip(service,tmp_path,monkeypatch):
    """Optional local derived-result validation; never ships a private fixture."""
    import os
    import shutil
    from perfsage.vnext.frame_explanation_assets import asset_path,prepare
    from perfsage.workbench.artifacts import _digest
    from perfsage.analysis import pipeline
    source=os.environ.get('PERFSAGE_ARCHIVE_RESULT')
    if not source:pytest.skip('no local derived result supplied')
    source=Path(source)
    store,result=registered(service);path=Path(result['artifacts']['analysis.json'])
    shutil.copyfile(source,path);shutil.copyfile(asset_path(source),asset_path(path))
    from perfsage.workbench.result_artifact_names import FRAME_EXPLANATIONS
    result['artifacts'][FRAME_EXPLANATIONS]=str(asset_path(path))
    publish_job(store,'job',result,attempt=1)
    remote=tmp_path.parent/(tmp_path.name+'-capacity-server');remote.mkdir();manager=ResultArchives(store,str(remote))
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id='job'")
        job=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
        actor=dict(db.execute('SELECT * FROM users WHERE id=?',(job['creator'],)).fetchone())
    expected=(_digest(path),_digest(asset_path(path)))
    def forbidden(*args,**kwargs):raise AssertionError('archive triggered analysis')
    monkeypatch.setattr(pipeline,'frame_mechanism_results',forbidden)
    try:
        manager.submit(job,'archive',actor);assert wait(manager,store)=='archived'
        manager.submit(job,'load-results',actor);assert wait(manager,store)=='local'
        assert (_digest(path),_digest(asset_path(path)))==expected
        prepare(path)
        assert source.is_file() and asset_path(source).is_file()
    finally:manager.pool.shutdown(wait=True)


def test_round_trip_reuses_archive_and_preserves_source(service,tmp_path):
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path)
    original=Path(result['artifacts']['analysis.json']).read_bytes()
    raw=store.project_dir(job['project_id'])/'shared.ftrace';raw.write_bytes(b'user input')
    try:
        manager.submit(job,'archive',actor)
        assert wait(manager,store)=='archived'
        assert raw.read_bytes()==b'user input'
        assert all(not Path(path).exists() for path in result['artifacts'].values())
        assert len(list(remote.rglob('*.zip')))==1
        with store.db() as db:assert db.execute("SELECT COUNT(*) FROM artifacts WHERE state='published'").fetchone()[0]==0
        manager.submit(job,'load-results',actor)
        assert wait(manager,store)=='local'
        with store.db() as db:loaded=db.execute("SELECT path FROM artifacts WHERE name='analysis.json'").fetchone()[0]
        assert Path(loaded).read_bytes()==original
        manager.submit(job,'archive',actor)
        assert wait(manager,store)=='archived'
        assert not Path(loaded).exists() and len(list(remote.rglob('*.zip')))==1
    finally:manager.pool.shutdown(wait=True)


def test_archive_removes_branded_compatibility_link(service,tmp_path):
    from perfsage.output_branding import REPORT_NAME
    import os
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path)
    report=Path(result['artifacts']['report.html'])
    branded=report.with_name(REPORT_NAME)
    os.link(report,branded)
    try:
        manager.submit(job,'archive',actor)
        assert wait(manager,store)=='archived'
        assert not report.exists() and not branded.exists()
    finally:manager.pool.shutdown(wait=True)


def test_archive_preserves_non_equivalent_custom_report(service,tmp_path):
    from perfsage.output_branding import REPORT_NAME
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path)
    custom=Path(result['artifacts']['report.html']).with_name(REPORT_NAME)
    custom.write_text('different user content',encoding='utf-8')
    try:
        manager.submit(job,'archive',actor)
        assert wait(manager,store)=='archived'
        assert custom.read_text(encoding='utf-8')=='different user content'
    finally:manager.pool.shutdown(wait=True)


def test_changed_local_result_never_deleted(service,tmp_path):
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path)
    path=Path(result['artifacts']['analysis.json']);path.write_bytes(b'changed')
    try:
        manager.submit(job,'archive',actor)
        assert wait(manager,store)=='archive_failed'
        assert path.read_bytes()==b'changed'
        assert all(Path(path).exists() for path in result['artifacts'].values())
        assert not list(remote.rglob('*.zip')) and not list(remote.rglob('*.tmp'))
    finally:manager.pool.shutdown(wait=True)


def test_corrupt_archive_never_published_and_can_retry(service,tmp_path):
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path)
    try:
        manager.submit(job,'archive',actor);assert wait(manager,store)=='archived'
        bundle=next(remote.rglob('*.zip'));valid=bundle.read_bytes();bundle.write_bytes(b'invalid')
        manager.submit(job,'load-results',actor);assert wait(manager,store)=='restore_failed'
        with store.db() as db:assert db.execute("SELECT COUNT(*) FROM artifacts WHERE state='published'").fetchone()[0]==0
        bundle.write_bytes(valid)
        manager.submit(job,'load-results',actor);assert wait(manager,store)=='local'
    finally:manager.pool.shutdown(wait=True)


def test_interrupted_load_reclaims_only_its_recorded_temporary_files(service,tmp_path):
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path)
    token='a'*32
    try:
        manager.submit(job,'archive',actor);assert wait(manager,store)=='archived'
        path=Path(result['artifacts']['analysis.json'])
        stale=path.with_name(path.name+'.'+token+'.tmp');stale.write_bytes(b'partial load')
        unrelated=path.with_name('other.tmp');unrelated.write_bytes(b'keep')
        with store.db(write=True) as db:db.execute('INSERT INTO settings(key,value) VALUES(?,?)',('result-restore:job',token))
        manager.submit(job,'load-results',actor);assert wait(manager,store)=='local'
        assert not stale.exists() and unrelated.read_bytes()==b'keep'
    finally:manager.pool.shutdown(wait=True)


def test_archive_destination_must_not_be_local_workspace(tmp_path):
    local=tmp_path/'local';local.mkdir()
    for path in (local,local/'archives',tmp_path):
        with pytest.raises(WorkbenchError):validate_root(str(path),local)


def test_transfer_file_io_does_not_hold_catalog_writer(service,tmp_path,monkeypatch):
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path)
    original=manager._verify
    def verify(*args,**kwargs):
        with store.db(write=True) as db:db.execute("UPDATE jobs SET updated=updated WHERE id='job'")
        return original(*args,**kwargs)
    monkeypatch.setattr(manager,'_verify',verify)
    try:
        manager.submit(job,'archive',actor);assert wait(manager,store)=='archived'
        manager.submit(job,'load-results',actor);assert wait(manager,store)=='local'
    finally:manager.pool.shutdown(wait=True)


def test_cleanup_failure_can_retry_without_new_archive(service,tmp_path,monkeypatch):
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path)
    original=manager._remove_local
    monkeypatch.setattr(manager,'_remove_local',lambda *args:(_ for _ in ()).throw(PermissionError('synthetic')))
    try:
        manager.submit(job,'archive',actor);assert wait(manager,store)=='archived'
        with store.db() as db:assert summary(db,'job')['error_code']=='archive_transfer_failed'
        assert 'archive' in manager.actions(job)
        monkeypatch.setattr(manager,'_remove_local',original)
        manager.submit(job,'archive',actor);assert wait(manager,store)=='archived'
        assert len(list(remote.rglob('*.zip')))==1
        assert all(not Path(path).exists() for path in result['artifacts'].values())
    finally:manager.pool.shutdown(wait=True)


def test_old_schema_migrates_without_losing_artifacts_and_interruption_can_retry(service,tmp_path):
    from perfsage.workbench.storage import Store
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path)
    manager.pool.shutdown(wait=True)
    with store.db(write=True) as db:
        db.execute('DROP TABLE result_archives');db.execute('PRAGMA user_version=1')
    Store(store.root).initialize()
    with store.db(write=True) as db:
        assert db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0]==2
        from perfsage.workbench.storage import SCHEMA_VERSION
        assert db.execute('PRAGMA user_version').fetchone()[0]==SCHEMA_VERSION
        db.execute("INSERT INTO result_archives(job_id,state,updated) VALUES('job','archiving',0)")
    restarted=ResultArchives(store,str(remote))
    try:
        with store.db() as db:assert summary(db,'job')['state']=='archive_failed'
        restarted.submit(job,'archive',actor);assert wait(restarted,store)=='archived'
    finally:restarted.pool.shutdown(wait=True)


def test_archived_result_survives_metadata_backup_restore(service,tmp_path):
    from perfsage.workbench.operations import backup,restore
    from perfsage.workbench.storage import Store
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path)
    try:
        manager.submit(job,'archive',actor);assert wait(manager,store)=='archived'
        saved=tmp_path.parent/(tmp_path.name+'-backup.zip')
        clone=tmp_path.parent/(tmp_path.name+'-clone')
        backup(store,saved,full=False);restore(saved,clone)
        restored=Store(clone).initialize()
        cloned_manager=ResultArchives(restored,str(remote))
        try:
            with restored.db() as db:
                assert summary(db,'job')['state']=='archived'
                assert db.execute("SELECT COUNT(*) FROM artifacts WHERE state='archived'").fetchone()[0]==2
            cloned_manager.submit(job,'load-results',actor);assert wait(cloned_manager,restored)=='local'
            with restored.db() as db:rows=db.execute("SELECT path FROM artifacts WHERE state='published'").fetchall()
            assert all(Path(row['path']).is_file() and clone in Path(row['path']).parents for row in rows)
        finally:cloned_manager.pool.shutdown(wait=True)
    finally:manager.pool.shutdown(wait=True)


def test_http_actions_and_archived_history(service,tmp_path):
    store,result,remote,manager,job,actor=setup_archive(service,tmp_path)
    app,client,headers,_,_=service
    # Test the manager used by the HTTP composition without starting a new service.
    app.state.result_archives.root=remote
    try:
        response=client.post('/api/workbench/v1/jobs/job/archive',json={},headers=headers)
        assert response.status_code==202
        assert wait(app.state.result_archives,store)=='archived'
        detail=client.get('/api/workbench/v1/jobs/job').json()
        assert detail['result_storage']['state']=='archived'
        assert 'load-results' in detail['allowed_actions']
        assert client.get('/api/workbench/v1/jobs/job/artifacts').json()['items']==[]
        assert client.get('/api/workbench/v1/jobs').json()['items'][0]['result_storage']['state']=='archived'
        assert client.post('/api/workbench/v1/jobs/job/load-results',json={},headers=headers).status_code==202
        assert wait(app.state.result_archives,store)=='local'
        visible=client.get('/api/workbench/v1/jobs/job/artifacts').json()['items']
        assert len(visible)==1  # analysis.json remains internal after restoration.
        assert visible[0]['media_type']=='text/html'
    finally:
        app.state.result_archives.pool.shutdown(wait=True);manager.pool.shutdown(wait=True)
