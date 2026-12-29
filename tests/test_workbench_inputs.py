"""Synthetic file admission tests; no developer inputs or external downloads."""
import errno
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile

import pytest

from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.storage import Store, encode
from perfsage.workbench.inputs import UploadSink, decode_windows, prepare_dataset, resolve_relative, validate_manifest_entry


TRACE = b'     demo-10 (   10) [000] .... 1.000001: tracing_mark_write: B|10|doFrame\n     demo-10 (   10) [000] .... 1.020001: tracing_mark_write: E\n'


@pytest.mark.parametrize('step',['write','finish'])
def test_upload_does_not_wait_for_legacy_project_publication_lock(environment,step):
    from perfsage.vnext.task_publication import PublicationGate
    store,_=environment;sink=UploadSink(store,'project','user','unblocked.ftrace')
    if step=='finish':sink.write(TRACE)
    with PublicationGate(store.root/'upload-capacity','project').hold():
        if step=='write':sink.write(TRACE)
        result=sink.finish()
    assert result['status']=='accepted' and sink.destination.read_bytes()==TRACE
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]==1


def test_shared_path_references_charge_once_during_upload_and_preparation(environment,tmp_path):
    store,_=environment
    old=UploadSink(store,'project','user','shared.ftrace')
    old.write(TRACE);previous=old.finish()
    external=tmp_path/'shared.ftrace'
    old.destination.replace(external)
    with store.db(write=True) as db:
        db.execute('UPDATE assets SET storage_path=?,root_id=? WHERE id=?',
                   (str(external),'shared-root',previous['asset_id']))
        for identity in ('repeat-one','repeat-two'):
            db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,kind,root_id) '
                       'SELECT ?,dataset_id,project_id,name,storage_path,size,side,kind,root_id FROM assets WHERE id=?',
                       (identity,previous['asset_id']))
        db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,root_id,available) '
                   'VALUES(?,?,?,?,?,?,?,?,0)',
                   ('unavailable',previous['id'],'project','gone.ftrace',str(tmp_path/'gone.ftrace'),100000,'target','shared-root'))
    limits={'max_project_bytes':2*len(TRACE)+10}
    incoming=UploadSink(store,'project','user','new.ftrace',limits=limits)
    incoming.write(TRACE)
    assert prepare_dataset(store,incoming.finish()['id'])['entries']
    assert external.read_bytes()==TRACE
    # Identical content at a different stored path consumes real space too.
    another=UploadSink(store,'project','user','another.ftrace',limits=limits)
    another.write(TRACE);another.finish()
    # External references consume no local bytes; the third real local file does.
    third=UploadSink(store,'project','user','third.ftrace',limits=limits)
    with pytest.raises(WorkbenchError,match='capacity_exceeded'):third.write(TRACE)


def test_cleaned_upload_metadata_does_not_consume_preparation_quota(environment):
    store, _ = environment
    limits = {'max_project_bytes': len(TRACE) + 10, 'max_files': 1}
    old = UploadSink(store, 'project', 'user', 'old.ftrace', limits=limits)
    old.write(TRACE)
    previous = old.finish()
    old.destination.unlink()
    from perfsage.workbench.input_capacity import forget_removed
    forget_removed(store,[old.destination])
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET status='cleaned' WHERE id=?", (previous['id'],))
        db.execute('UPDATE assets SET available=0 WHERE dataset_id=?', (previous['id'],))
    new = UploadSink(store, 'project', 'user', 'new.ftrace', limits=limits)
    new.write(TRACE)
    manifest = prepare_dataset(store, new.finish()['id'])
    assert len(manifest['entries']) == 1
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0] == 2


def test_uploaded_zip_expands_multiple_traces_and_retries_without_duplicate_assets(environment,tmp_path):
    store,_=environment
    archive=tmp_path/'bundle.zip'
    with ZipFile(archive,'w') as zipped:
        zipped.writestr('capture/one.ftrace',TRACE);zipped.writestr('capture/two.ftrace',TRACE)
        zipped.writestr('README.txt','not a trace')
    sink=UploadSink(store,'project','user','bundle.zip');sink.write(archive.read_bytes())
    uploaded=sink.finish()
    manifest=prepare_dataset(store,uploaded['id'])
    assert len(manifest['entries'])==2 and not manifest['errors']
    assert {row['name'] for row in manifest['entries']}=={'capture/one.ftrace','capture/two.ftrace'}
    assert all(row['format']=='text_ftrace' for row in manifest['entries'])
    assert prepare_dataset(store,uploaded['id'])==manifest
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]==3


@pytest.mark.parametrize('name',['../escape.ftrace','/escape.ftrace','C:/escape.ftrace','CON.ftrace'])
def test_uploaded_zip_rejects_unsafe_members(environment,tmp_path,name):
    store,_=environment;archive=tmp_path/'bad.zip'
    with ZipFile(archive,'w') as zipped:zipped.writestr(name,TRACE)
    sink=UploadSink(store,'project','user','bad.zip');sink.write(archive.read_bytes());uploaded=sink.finish()
    with pytest.raises(WorkbenchError,match='invalid_archive_path'):prepare_dataset(store,uploaded['id'])
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]==1
    assert not list((store.project_dir('project')/'uploads').glob('zip-*'))


def test_uploaded_zip_enforces_expanded_budget_and_cancellation(environment,tmp_path):
    store,_=environment;archive=tmp_path/'bundle.zip'
    from zipfile import ZIP_DEFLATED
    with ZipFile(archive,'w',compression=ZIP_DEFLATED) as zipped:zipped.writestr('one.ftrace',TRACE*100)
    sink=UploadSink(store,'project','user','bundle.zip',limits={'max_project_bytes':2000});sink.write(archive.read_bytes());uploaded=sink.finish()
    with pytest.raises(WorkbenchError,match='capacity_exceeded'):prepare_dataset(store,uploaded['id'])
    with pytest.raises(WorkbenchError,match='cancelled'):prepare_dataset(store,uploaded['id'],cancelled=lambda:True)
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0]==1


def test_expanded_zip_bytes_count_against_next_upload(environment,tmp_path):
    store,_=environment;archive=tmp_path/'bundle.zip'
    from zipfile import ZIP_DEFLATED
    with ZipFile(archive,'w',compression=ZIP_DEFLATED) as zipped:zipped.writestr('one.ftrace',TRACE*10)
    sink=UploadSink(store,'project','user','bundle.zip',limits={'max_project_bytes':3000});sink.write(archive.read_bytes())
    prepare_dataset(store,sink.finish()['id'])
    next_upload=UploadSink(store,'project','user','next.ftrace',limits={'max_project_bytes':3000})
    with pytest.raises(WorkbenchError,match='capacity_exceeded'):next_upload.write(b'x'*2000)
    assert not next_upload.temporary.exists()


def test_uploaded_zip_cancel_during_extraction_cleans_staging(environment,tmp_path):
    store,_=environment;archive=tmp_path/'bundle.zip'
    with ZipFile(archive,'w') as zipped:zipped.writestr('one.ftrace',TRACE)
    sink=UploadSink(store,'project','user','bundle.zip');sink.write(archive.read_bytes());uploaded=sink.finish()
    calls=[]
    def cancelled():
        calls.append(1)
        return len(calls)>=6
    with pytest.raises(WorkbenchError,match='cancelled'):prepare_dataset(store,uploaded['id'],cancelled=cancelled)
    assert not list((store.project_dir('project')/'uploads').glob('zip-*'))
    assert len(prepare_dataset(store,uploaded['id'])['entries'])==1


@pytest.fixture
def environment(tmp_path):
    store = Store(tmp_path / 'workspace').initialize()
    root = tmp_path / 'approved'
    root.mkdir()
    with store.db(write=True) as db:
        db.execute("INSERT INTO users(id,username,password_hash) VALUES('user','user','not-a-password')")
        db.execute("INSERT INTO projects(id,name,created) VALUES('project','Synthetic',0)")
        db.execute("INSERT INTO projects(id,name,created) VALUES('other','Other',0)")
        db.execute("INSERT INTO members(project_id,user_id,role,raw_read) VALUES('project','user','analyst',1)")
        db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)', ('root', 'project', str(root), 'Synthetic'))
    return store, root


def admit(store, sources, limits=None):
    request = dict(sources=sources)
    if limits:
        request['limits'] = limits
    with store.db(write=True) as db:
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                   ('dataset', 'project', 'user', 'accepted', encode(request), 0))
    return 'dataset'


@pytest.mark.parametrize('max_files,allowed', [(None,True),(12000,True),(11999,False)])
def test_shared_registration_across_batches_above_old_file_limit(environment,max_files,allowed):
    store,root=environment
    trace=root/'new.ftrace';trace.write_bytes(TRACE)
    with store.db(write=True) as db:
        db.execute("INSERT INTO datasets(id,project_id,creator,status,request,created) "
                   "VALUES('previous','project','user','ready','{}',0)")
        db.executemany('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,kind,root_id) '
                       'VALUES(?,?,?,?,?,?,?,?,?)',
                       [('old-'+str(i),'previous','project','old.ftrace',str(root/'old.ftrace'),
                         len(TRACE),'target','trace','root') for i in range(11999)])
    limits=None if max_files is None else dict(max_files=max_files)
    dataset=admit(store,[dict(root_id='root',relative_path='new.ftrace')],limits)
    if allowed:
        manifest=prepare_dataset(store,dataset)
        assert len(manifest['entries'])==1 and not manifest['errors']
        with store.db() as db:
            assert db.execute('SELECT COUNT(*) FROM assets WHERE available=1').fetchone()[0]==12000
    else:
        with pytest.raises(WorkbenchError,match='file_limit_exceeded'):
            prepare_dataset(store,dataset)
        with store.db() as db:
            assert db.execute('SELECT COUNT(*) FROM assets WHERE available=1').fetchone()[0]==11999
    assert trace.read_bytes()==TRACE


def test_shared_directory_size_and_file_size_do_not_consume_upload_quota(environment):
    store,root=environment
    (root/'hitrace').mkdir();root=root/'hitrace'
    for index in range(3):(root/('%d.sys'%index)).write_bytes(TRACE)
    dataset=admit(store,[dict(root_id='root',relative_path='.')],
                  dict(max_upload_bytes=8,max_project_bytes=16,max_files=10))
    manifest=prepare_dataset(store,dataset)
    assert len(manifest['entries'])==3 and not manifest['errors']
    from perfsage.workbench.local_input_inventory import project_asset_sizes
    with store.db() as db:assert project_asset_sizes(db,'project')=={}
    assert all((root/('%d.sys'%index)).read_bytes()==TRACE for index in range(3))
    sink=UploadSink(store,'project','user','too-large.sys',limits={'max_upload_bytes':8})
    with pytest.raises(WorkbenchError,match='upload_too_large'):sink.write(TRACE)


def test_regular_directory_filters_unrelated_files_before_admission(environment):
    store,root=environment
    (root/'hitrace').mkdir();root=root/'hitrace'
    (root/'real.sys').write_bytes(TRACE)
    for name in ('notes.txt','operations.json','io_map.csv','analysis.sqlite'):
        (root/name).write_text('not trace')
    (root/'report.html').write_text('<!doctype html><title>Report</title>')
    cached=root/'stage-cache';cached.mkdir();(cached/'copy.sys').write_bytes(TRACE)
    task=admit(store,[dict(root_id='root',relative_path='.',kind='trace')])
    manifest=prepare_dataset(store,task)
    assert [row['name'] for row in manifest['entries']]==['real.sys']
    assert not manifest['errors']


def test_shared_preparation_freezes_scoped_auxiliary_inventory(environment,monkeypatch):
    store,root=environment
    from test_prepared_metadata import install_tools
    install_tools(store,root.parent/'tools')
    for case in ('music_1','music_2'):
        for folder in ('hitrace','casesteptime','inode'):(root/case/folder).mkdir(parents=True)
        (root/case/'hitrace'/'one.sys').write_bytes(TRACE)
        (root/case/'casesteptime'/'case_stepinfo.txt').write_text('[]')
        (root/case/'inode'/'map.json').write_text('{}')
        (root/case/'debug.log').write_text('irrelevant')
    for index in range(20):(root/('irrelevant-%d'%index)).mkdir()
    dataset=admit(store,[dict(root_id='root',relative_path='.')],dict(max_files=6))
    manifest=prepare_dataset(store,dataset)
    assert len(manifest['entries'])==6 and not manifest['errors']
    traces=[entry for entry in manifest['entries'] if entry['kind']=='trace']
    for entry in traces:
        context=entry['prepared_context'];case=Path(entry['path']).parent.parent
        assert context['data_directory']==str(case)
        assert context['operation_files']==[str(case/'casesteptime'/'case_stepinfo.txt')]
        assert context['io_map_files']==[str(case/'inode'/'map.json')]
    monkeypatch.setattr('perfsage.workbench.inputs.os.scandir',lambda *_:pytest.fail('retry rescanned'))
    assert prepare_dataset(store,dataset)==manifest


def test_explicit_legacy_root_auxiliary_catalog_is_available_without_losing_case_scope(environment):
    store,root=environment
    from test_prepared_metadata import install_tools
    install_tools(store,root.parent/'tools')
    capture=root/'music_1'/'hitrace';capture.mkdir(parents=True)
    (capture/'one.sys').write_bytes(TRACE)
    catalog=root/'stepinfo.json';catalog.write_text('[]')
    dataset=admit(store,[dict(root_id='root',relative_path='.'),
                       dict(root_id='root',relative_path='stepinfo.json',kind='operations')])
    entries=prepare_dataset(store,dataset)['entries']
    context=next(row['prepared_context'] for row in entries if row['kind']=='trace')
    assert context['data_directory']==str(capture.parent)
    assert context['operation_files']==[str(catalog)]


@pytest.mark.parametrize('relative', ['../escape', '/absolute', '\\absolute', 'C:\\file', 'C:relative', '\\\\server\\share', '\\\\?\\C:\\file', '\\\\.\\pipe\\name', 'a:stream', 'a/../b', 'a//b', 'CON', 'aux.txt', 'file.', 'file ', '\x00'])
def test_path_escapes_rejected(environment, relative):
    _, root = environment
    with pytest.raises(WorkbenchError):
        resolve_relative(root, relative)


def test_relative_file_and_root(environment):
    _, root = environment
    (root / 'sub').mkdir()
    file = root / 'sub' / 'one.trace'
    file.write_bytes(TRACE)
    assert resolve_relative(root, 'sub\\one.trace') == file
    assert resolve_relative(root, '.') == root


def test_symlink_rejected(environment, tmp_path):
    _, root = environment
    outside = tmp_path / 'outside'
    outside.mkdir()
    link = root / 'alias'
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip('Host account cannot create symbolic links')
    with pytest.raises(WorkbenchError, match='path_alias_forbidden'):
        resolve_relative(root, 'alias')


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows junction semantics')
def test_windows_junction_rejected(environment, tmp_path):
    _, root = environment
    outside = tmp_path / 'outside'
    outside.mkdir()
    junction = root / 'junction'
    result = subprocess.run(['cmd', '/c', 'mklink', '/J', str(junction), str(outside)], capture_output=True)
    if result.returncode:
        pytest.skip('Junction creation unavailable')
    try:
        with pytest.raises(WorkbenchError, match='path_alias_forbidden'):
            resolve_relative(root, 'junction')
    finally:
        junction.rmdir()
    assert outside.is_dir()


def test_upload_stream_publishes_only_when_finished(environment):
    store, _ = environment
    sink = UploadSink(store, 'project', 'user', 'uploaded.trace')
    sink.write(TRACE[:20])
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0] == 0
    sink.write(TRACE[20:])
    result = sink.finish()
    manifest = prepare_dataset(store, result['id'])
    assert manifest['complete'] and len(manifest['entries']) == 1
    entry = manifest['entries'][0]
    assert entry['asset_id'] == result['asset_id']
    assert entry['size'] == len(TRACE) and entry['side'] == 'target'
    assert entry['name'] == 'uploaded.trace'
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0] == 1
    assert validate_manifest_entry(store, 'project', entry).read_bytes() == TRACE
    with pytest.raises(WorkbenchError, match='resource_not_found'):
        validate_manifest_entry(store, 'other', entry)


def test_upload_abort_and_empty_upload_have_no_records(environment):
    store, _ = environment
    sink = UploadSink(store, 'project', 'user', 'one.trace')
    sink.write(TRACE)
    sink.abort()
    assert not sink.temporary.exists()
    sink = UploadSink(store, 'project', 'user', 'two.trace')
    with pytest.raises(WorkbenchError, match='empty_upload'):
        sink.finish()
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0] == 0


@pytest.mark.parametrize('revoke', ["UPDATE users SET enabled=0"])
def test_upload_revocation_before_finish_cannot_register(environment, revoke):
    store, _ = environment
    sink = UploadSink(store, 'project', 'user', 'revoked.trace')
    sink.write(TRACE)
    with store.db(write=True) as db:
        db.execute(revoke)
    with pytest.raises(WorkbenchError, match='resource_not_found'):
        sink.finish()
    assert not sink.temporary.exists() and not sink.destination.exists()
    with store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM datasets').fetchone()[0] == 0
        assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0] == 0


def test_upload_limit_aborts_and_capacity_is_shared(environment):
    store, _ = environment
    limits = dict(max_upload_bytes=10, max_project_bytes=10)
    a = UploadSink(store, 'project', 'user', 'a.trace', limits=limits)
    b = UploadSink(store, 'project', 'user', 'b.trace', limits=limits)
    a.write(b'123456')
    with pytest.raises(WorkbenchError, match='capacity_exceeded'):
        b.write(b'12345')
    assert not b.temporary.exists()
    with pytest.raises(WorkbenchError, match='upload_too_large'):
        a.write(b'12345')
    assert not a.temporary.exists()


def test_default_streaming_upload_accepts_over_400_mib(environment):
    store,_=environment
    sink=UploadSink(store,'project','user','synthetic-large.ftrace')
    block=b'# synthetic upload capacity test\n' + b' '*(1024*1024-33)
    # Real bounded chunks and disk writes; do not allocate the full input.
    digest=hashlib.sha256()
    try:
        for _ in range(401):sink.write(block);digest.update(block)
        accepted=sink.finish()
        assert sink.size>400*1024*1024
        with store.db() as db:
            row=db.execute('SELECT size,sha256 FROM assets WHERE id=?',(accepted['asset_id'],)).fetchone()
        assert row['size']==sink.size and row['sha256']==digest.hexdigest()
    finally:
        sink.abort()
        sink.destination.unlink(missing_ok=True)


def test_upload_disk_full_aborts(environment, monkeypatch):
    store, _ = environment
    sink = UploadSink(store, 'project', 'user', 'full.trace')
    stream = sink.stream
    class FullDisk:
        def write(self, value):
            raise OSError(errno.ENOSPC, 'synthetic disk full')
        def close(self):
            stream.close()
    sink.stream = FullDisk()
    with pytest.raises(WorkbenchError) as caught:
        sink.write(TRACE)
    assert caught.value.status == 507 and not sink.temporary.exists()


def test_directory_partial_failure_sides_and_distinct_observations(environment):
    store, root = environment
    (root / 'target').mkdir()
    (root / 'baseline').mkdir()
    for side in ('target','baseline'):(root/side/'hitrace').mkdir()
    (root / 'target' / 'hitrace' / 'a.sys').write_bytes(TRACE)
    (root / 'baseline' / 'hitrace' / 'a.sys').write_bytes(TRACE)
    (root / 'target' / 'unknown.bin').write_bytes(b'unrecognized')
    dataset = admit(store, [dict(root_id='root', relative_path='target', side='target'),
                            dict(root_id='root', relative_path='baseline', side='baseline')])
    manifest = prepare_dataset(store, dataset)
    assert [entry['side'] for entry in manifest['entries']] == ['target', 'baseline']
    assert len({entry['asset_id'] for entry in manifest['entries']}) == 2
    # Shared .sys uses the existing side-qualified immutable source identity,
    # not a content digest; target and baseline remain distinct observations.
    assert len({entry['sha256'] for entry in manifest['entries']}) == 2
    assert all(entry['file_identity']['kind']=='immutable_shared/1' for entry in manifest['entries'])
    assert not manifest['errors']  # Unrelated directory members are not failed inputs.
    with store.db() as db:
        row = db.execute('SELECT status,error_code FROM datasets WHERE id=?', (dataset,)).fetchone()
        assert row['status'] == 'ready' and not row['error_code']


def test_retry_never_enumerates_a_published_directory(environment):
    store, root = environment
    (root/'hitrace').mkdir();root=root/'hitrace'
    (root / 'a.sys').write_bytes(TRACE)
    dataset = admit(store, [dict(root_id='root', relative_path='.')])
    first = prepare_dataset(store, dataset)
    (root / 'b.sys').write_bytes(TRACE + b'\n')
    second = prepare_dataset(store, dataset)
    assert second == first and len(second['entries']) == 1
    (root / 'a.sys').write_bytes(TRACE + b'changed')
    assert prepare_dataset(store,dataset)==first


def test_cancelled_hash_keeps_frozen_selection(environment):
    store, root = environment
    (root/'hitrace').mkdir();root=root/'hitrace'
    (root / 'a.sys').write_bytes(TRACE)
    dataset = admit(store, [dict(root_id='root', relative_path='.')])
    def cancelled():
        with store.db() as db:
            row = db.execute('SELECT manifest FROM datasets WHERE id=?', (dataset,)).fetchone()
        return row[0] is not None
    with pytest.raises(WorkbenchError, match='cancelled'):
        prepare_dataset(store, dataset, cancelled)
    (root / 'b.sys').write_bytes(TRACE)
    result = prepare_dataset(store, dataset)
    assert len(result['entries']) == 1 and result['entries'][0]['name'] == 'a.sys'


def test_cancel_during_enumeration_and_file_limit(environment):
    store, root = environment
    (root/'hitrace').mkdir();root=root/'hitrace'
    for index in range(6):
        (root / ('%d.sys' % index)).write_bytes(TRACE)
    dataset = admit(store, [dict(root_id='root', relative_path='.')], dict(max_files=3))
    with pytest.raises(WorkbenchError, match='file_limit_exceeded'):
        prepare_dataset(store, dataset)
    with pytest.raises(WorkbenchError, match='cancelled'):
        prepare_dataset(store, dataset, lambda: True)


def test_first_trace_hash_is_recorded_without_freshness_checks(environment,monkeypatch):
    import perfsage.workbench.inputs as inputs
    store,root=environment
    path=root/'a.trace';path.write_bytes(TRACE)
    dataset=admit(store,[dict(root_id='root',relative_path='a.trace')])
    monkeypatch.setattr(inputs,'_hash',lambda *a:pytest.fail('freshness hash wrapper'))
    result=prepare_dataset(store,dataset)
    assert result['entries'][0]['sha256']==hashlib.sha256(TRACE).hexdigest()


@pytest.mark.parametrize('change,wait_count', [
    ('stable', 0), ('new_file', 2), ('remove_noise', 1), ('append', 2), ('remove_selected', 2),
    ('replace_directory', 0),
])
def test_shared_discovery_waits_only_after_a_directory_change(environment, monkeypatch, change, wait_count):
    from contextlib import contextmanager
    from perfsage.workbench import inputs
    store, root = environment
    folder = root / 'hitrace'
    folder.mkdir()
    (folder / 'one.sys').write_bytes(TRACE)
    (folder / 'two.ftrace').write_bytes(TRACE)
    (folder / 'sync.tmp').touch()
    dataset = admit(store, [dict(root_id='root', relative_path='.')])
    original = os.scandir
    scans = []
    waits = []

    @contextmanager
    def changing_directory(path):
        with original(path) as entries:
            yield entries
        if path != folder:
            return
        scans.append(path)
        if len(scans) > 1 or change == 'stable':
            return
        if change == 'replace_directory':
            folder.rename(root / 'original')
            folder.mkdir()
        elif change == 'new_file':
            (folder / 'late.sys').write_bytes(TRACE)
        elif change == 'remove_selected':
            (folder / 'one.sys').unlink()
        elif change == 'append':
            with (folder / 'one.sys').open('ab') as stream:
                stream.write(TRACE)
        else:
            (folder / 'sync.tmp').unlink()
        # Make the timestamp change deterministic even on coarse filesystems.
        os.utime(folder, (1700000000, 1700000000))

    monkeypatch.setattr(os, 'scandir', changing_directory)
    monkeypatch.setattr(inputs, '_wait_for_shared_scan', lambda seconds, cancelled: waits.append(seconds))
    if change == 'replace_directory':
        with pytest.raises(WorkbenchError, match='input_changed'):
            prepare_dataset(store, dataset)
        assert not waits
        with store.db() as db:
            assert db.execute('SELECT manifest FROM datasets WHERE id=?', (dataset,)).fetchone()[0] is None
        return
    manifest = prepare_dataset(store, dataset, workers=2)
    assert manifest['complete'] and not manifest['errors']
    expected = ['one.sys', 'two.ftrace']
    if change == 'new_file':
        expected.insert(0, 'late.sys')
    if change == 'remove_selected':
        expected.remove('one.sys')
    assert [item['name'] for item in manifest['entries']] == expected
    if change == 'append':
        assert manifest['entries'][0]['size'] == 2 * len(TRACE)
    assert prepare_dataset(store, dataset) == manifest
    assert waits == [300] * wait_count and len(scans) == wait_count + 1


def test_uploaded_input_reuses_download_identity_before_prepare(environment):
    store, _ = environment
    sink = UploadSink(store, 'project', 'user', 'uploaded.trace')
    sink.write(TRACE)
    upload = sink.finish()
    sink.destination.write_bytes(TRACE.replace(b'demo', b'fake')+b'\n')
    result=prepare_dataset(store,upload['id'])
    with store.db() as db:registered=db.execute('SELECT sha256 FROM assets WHERE id=?',(upload['asset_id'],)).fetchone()[0]
    assert result['entries'][0]['sha256']==registered
    assert validate_manifest_entry(store,'project',result['entries'][0])==sink.destination


def test_revoked_root_and_cross_project_are_not_authorized(environment):
    store, root = environment
    (root / 'a.trace').write_bytes(TRACE)
    dataset = admit(store, [dict(root_id='root', relative_path='a.trace')])
    manifest = prepare_dataset(store, dataset)
    with pytest.raises(WorkbenchError, match='resource_not_found'):
        validate_manifest_entry(store, 'other', manifest['entries'][0])
    with store.db(write=True) as db:
        db.execute('UPDATE import_roots SET revision=revision+1 WHERE id=?', ('root',))
    with pytest.raises(WorkbenchError, match='import_root_changed'):
        validate_manifest_entry(store, 'project', manifest['entries'][0])
    with store.db(write=True) as db:
        db.execute("UPDATE import_roots SET path='' WHERE id=?", ('root',))
    with pytest.raises(WorkbenchError, match='resource_not_found'):
        validate_manifest_entry(store, 'project', manifest['entries'][0])


def workbook(path, trace='a.trace'):
    headers = ['trace_path', 'start_ms', 'end_ms', 'application_name']
    values = [trace, '1', '20', 'demo']
    rows = []
    for number, values in enumerate((headers, values), 1):
        cells = ''.join('<c r="%s%d" t="inlineStr"><is><t>%s</t></is></c>' % (column, number, value) for column, value in zip('ABCD', values))
        rows.append('<row r="%d">%s</row>' % (number, cells))
    with ZipFile(path, 'w') as archive:
        archive.writestr('xl/workbook.xml', '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet r:id="one"/></sheets></workbook>')
        archive.writestr('xl/_rels/workbook.xml.rels', '<Relationships><Relationship Id="one" Target="worksheets/sheet1.xml"/></Relationships>')
        archive.writestr('xl/worksheets/sheet1.xml', '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>%s</sheetData></worksheet>' % ''.join(rows))


def test_window_decode_does_not_download_and_reuses_units(environment, monkeypatch):
    import perfsage.vnext.window_inputs as windows
    _, root = environment
    path = root / 'windows.xlsx'
    workbook(path)
    monkeypatch.setattr(windows, 'urlopen', lambda *args: pytest.fail('must never download'))
    result = decode_windows(path)
    assert result[0]['trace'] == 'a.trace'
    assert windows.read_windows(path)[0]['trace'] == str(root / 'a.trace')
    assert result[0]['start_ms'] == 1 and result[0]['end_ms'] == 20
    workbook(path, 'https://example.invalid/private.trace')
    with pytest.raises(WorkbenchError, match='window_remote_source_forbidden'):
        decode_windows(path)


def test_metrics_and_structured_windows_are_explicit_kinds(environment):
    store, root = environment
    (root / 'metrics.json').write_text('[]', encoding='utf-8')
    windows = [dict(trace='asset-example', application_name='demo', start_ms=1, end_ms=2)]
    (root / 'windows.json').write_text(json.dumps(windows), encoding='utf-8')
    dataset = admit(store, [dict(root_id='root', relative_path='metrics.json', kind='metrics'),
                            dict(root_id='root', relative_path='windows.json', kind='windows')])
    result = prepare_dataset(store, dataset)
    assert [entry['kind'] for entry in result['entries']] == ['metrics', 'windows']
    windows[0]['unit'] = 'us'
    (root / 'invalid.json').write_text(json.dumps(windows), encoding='utf-8')
    with pytest.raises(WorkbenchError) as error:
        decode_windows(root / 'invalid.json')
    assert error.value.code=='invalid_windows'


def test_malformed_excel_has_a_stable_input_error(environment):
    _, root = environment
    path = root / 'bad.xlsx'
    path.write_bytes(b'not an Excel file')
    with pytest.raises(WorkbenchError) as error:
        decode_windows(path)
    assert error.value.code=='invalid_windows' and '时间窗' in error.value.message


def test_excel_preparation_preserves_safe_row_diagnostic(environment,monkeypatch):
    store,root=environment
    path=root/'invalid.xlsx';path.write_bytes(b'synthetic workbook')
    def invalid(*args,**kwargs):
        raise WorkbenchError('invalid_windows',message='Excel row 2: end_ms must exceed start_ms')
    from perfsage.workbench import inputs
    monkeypatch.setattr(inputs,'decode_windows',invalid)
    dataset=admit(store,[dict(root_id='root',relative_path='invalid.xlsx',kind='windows')])
    result=prepare_dataset(store,dataset)
    assert result['errors'][0]['message']=='Excel row 2: end_ms must exceed start_ms'


def test_trace_zip_reuses_bounded_engine_container_rules(environment):
    store, root = environment
    with ZipFile(root / 'ok.zip', 'w') as archive:
        archive.writestr('../one.trace', TRACE)
    with ZipFile(root / 'ambiguous.zip', 'w') as archive:
        archive.writestr('one.trace', TRACE)
        archive.writestr('two.trace', TRACE)
    dataset = admit(store, [dict(root_id='root',relative_path=name) for name in ('ok.zip','ambiguous.zip')])
    result = prepare_dataset(store, dataset)
    assert len(result['entries']) == 1 and result['entries'][0]['format'] == 'zip_text_ftrace'
    assert result['errors'][0]['error_code'] == 'unsupported_trace_format'
    assert not (root.parent / 'one.trace').exists()
