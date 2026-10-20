import json
import sqlite3
from pathlib import Path
from zipfile import ZipFile

import pytest

from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.operations import backup, restore
from perfsage.workbench.storage import Store, encode


def sample(tmp_path):
    store = Store(tmp_path / 'original').initialize()
    managed = store.root / 'projects' / 'p' / 'uploads' / 'sample.trace'
    managed.parent.mkdir(parents=True)
    managed.write_bytes(b'synthetic trace')
    report = managed.parent.parent / 'engine' / 'report.html'
    report.parent.mkdir()
    report.write_text('<html>Synthetic</html>')
    with store.db(write=True) as db:
        db.execute("INSERT INTO users(id,username,password_hash) VALUES('u','u','synthetic')")
        db.execute("INSERT INTO projects(id,name,created) VALUES('p','p',0)")
        db.execute("INSERT INTO members(project_id,user_id,role,raw_read) VALUES('p','u','analyst',1)")
        db.execute("INSERT INTO sessions VALUES('digest','u',9999999999,'csrf',1)")
        db.execute("INSERT INTO import_roots VALUES('r','p','Z:/must-not-be-read','External',1)")
        db.execute("INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES('d','p','u','accepted','{}',0)")
        db.execute("INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side) VALUES('a','d','p','sample.trace',?,15,'target')", (str(managed),))
        db.execute("INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,root_id) VALUES('external','d','p','external.trace','Z:/must-not-be-read/x',1,'target','r')")
        db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,created,updated) VALUES('j','p','u','analysis','key','digest','{}','completed',0,0)")
        db.execute("INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access) VALUES('report','j','p','report',?,'text/html','read')", (str(report),))
    return store, managed, report


@pytest.mark.parametrize('full', [False, True])
@pytest.mark.parametrize('compression',['deflated','stored'])
def test_backup_restore_isolated_workspace(tmp_path, full,compression):
    store, managed, report = sample(tmp_path)
    archive = tmp_path / 'backup.zip'
    result = backup(store, archive, full=full,compression=compression)
    assert result['full'] == full and archive.exists()
    # Hide the original workspace to prove restore does not borrow its files.
    hidden = tmp_path / 'hidden-original'
    store.root.rename(hidden)
    restored = tmp_path / 'restored'
    restore(archive, restored)
    clone = Store(restored)
    with clone.db() as db:
        assert db.execute('SELECT COUNT(*) FROM sessions').fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM import_roots').fetchone()[0] == 0
        assets = {row['id']: row for row in db.execute('SELECT * FROM assets')}
        assert not assets['external']['available'] and assets['external']['storage_path'] == ''
        assert bool(assets['a']['available']) == full
        if full:
            assert Path(assets['a']['storage_path']).read_bytes() == b'synthetic trace'
        artifact = db.execute('SELECT * FROM artifacts').fetchone()
        assert artifact['state'] == ('published' if full else 'unavailable')
    assert hidden.exists()
    with pytest.raises(WorkbenchError, match='restore_destination_exists'):
        restore(archive, restored)


def test_metadata_running_job_is_marked_for_explicit_recovery(tmp_path):
    store, _, _ = sample(tmp_path)
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='running',pid=123,start_identity='old',cancel_requested=1")
    archive = tmp_path / 'metadata.zip'
    backup(store, archive)
    restore(archive, tmp_path / 'clone')
    with Store(tmp_path / 'clone').db() as db:
        job = db.execute('SELECT * FROM jobs').fetchone()
        assert job['status'] == 'recovery_required' and job['cancel_requested'] == 1 and job['pid'] is None
    with pytest.raises(WorkbenchError, match='backup_requires_stopped_jobs'):
        backup(store, tmp_path / 'full.zip', full=True)


def test_backup_never_overwrites_or_lives_in_source(tmp_path):
    store, _, _ = sample(tmp_path)
    target = tmp_path / 'existing.zip'
    target.write_bytes(b'keep')
    with pytest.raises(WorkbenchError, match='backup_destination_exists'):
        backup(store, target)
    assert target.read_bytes() == b'keep'
    with pytest.raises(WorkbenchError, match='backup_destination_inside_workspace'):
        backup(store, store.root / 'backup.zip')


def test_backup_checksum_detects_tampered_member(tmp_path):
    store, _, _ = sample(tmp_path)
    archive = tmp_path / 'backup.zip'
    backup(store, archive)
    tampered = tmp_path / 'tampered.zip'
    with ZipFile(archive) as original, ZipFile(tampered, 'w') as output:
        for name in original.namelist():
            data = original.read(name)
            if name == 'service.sqlite':
                data = b'X' + data[1:]
            output.writestr(name, data)
    destination = tmp_path / 'clone'
    with pytest.raises(WorkbenchError, match='backup_checksum_mismatch'):
        restore(tampered, destination)
    assert not destination.exists()


def test_backup_archive_path_escape_is_rejected(tmp_path):
    archive = tmp_path / 'bad.zip'
    import hashlib
    manifest = dict(schema=1, full=True, original_workspace='synthetic', files=[dict(path='../escape', size=1, sha256='ignored'), dict(path='service.sqlite',size=1,sha256=hashlib.sha256(b'x').hexdigest())])
    with ZipFile(archive, 'w') as output:
        output.writestr('../escape', b'x')
        output.writestr('service.sqlite', b'x')
        output.writestr('backup-manifest.json', encode(manifest))
    with pytest.raises(WorkbenchError, match='invalid_backup_path'):
        restore(archive, tmp_path / 'clone')
    assert not (tmp_path / 'escape').exists()


def test_full_backup_includes_engine_wal_commits_via_sqlite_backup(tmp_path):
    import hashlib
    store, _, _ = sample(tmp_path)
    engine = store.root / 'e' / hashlib.sha256(b'p').hexdigest()[:16]
    engine.mkdir(parents=True)
    database = engine / 'catalog.sqlite'
    report = engine / 'runs' / 'synthetic' / 'report.html'
    report.parent.mkdir(parents=True)
    report.write_text('<html>bounded engine workspace</html>', encoding='utf-8')
    with store.db(write=True) as db:
        db.execute("UPDATE artifacts SET path=? WHERE id='report'", (str(report),))
    connection = sqlite3.connect(database)
    try:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute('CREATE TABLE synthetic(value TEXT)')
        connection.execute("INSERT INTO synthetic VALUES('committed-in-wal')")
        connection.commit()
        assert Path(str(database) + '-wal').exists()
        archive = tmp_path / 'full.zip'
        backup(store, archive, full=True)
    finally:
        connection.close()
    store.root.rename(tmp_path / 'hidden')
    clone = tmp_path / 'clone'
    restore(archive, clone)
    restored = sqlite3.connect(clone / database.relative_to(store.root))
    try:
        assert restored.execute('SELECT value FROM synthetic').fetchone()[0] == 'committed-in-wal'
    finally:
        restored.close()
    with Store(clone).db() as db:
        artifact = db.execute("SELECT path,state FROM artifacts WHERE id='report'").fetchone()
    assert artifact['state'] == 'published'
    assert Path(artifact['path']).read_text(encoding='utf-8') == '<html>bounded engine workspace</html>'
    assert str(Path(artifact['path'])).startswith(str(clone / 'e'))


def test_restored_managed_manifest_revalidates_without_original_workspace(tmp_path):
    from perfsage.workbench.inputs import UploadSink, prepare_dataset, validate_manifest_entry
    store, _, _ = sample(tmp_path)
    upload = UploadSink(store, 'p', 'u', 'fresh.trace')
    payload = b'demo-10 [000] .... 1.000000: tracing_mark_write: B|10|doFrame\n'
    upload.write(payload)
    dataset = upload.finish()
    prepare_dataset(store, dataset['id'])
    archive = tmp_path / 'full.zip'
    backup(store, archive, full=True)
    store.root.rename(tmp_path / 'hidden')
    clone = tmp_path / 'clone'
    restore(archive, clone)
    restored = Store(clone)
    with restored.db() as db:
        manifest = json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?', (dataset['id'],)).fetchone()[0])
    assert validate_manifest_entry(restored, 'p', manifest['entries'][0]).read_bytes() == payload
