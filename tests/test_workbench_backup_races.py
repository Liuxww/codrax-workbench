import json
from pathlib import Path
from zipfile import ZipFile
import pytest
from perfsage.workbench import operations
from perfsage.workbench.storage import Store
from perfsage.workbench.contracts import WorkbenchError


@pytest.mark.parametrize('stage',['walk','size','write','open'])
def test_disappearing_managed_file_is_skipped_without_invalid_member(tmp_path,monkeypatch,stage):
    store=Store(tmp_path/'workspace').initialize()
    path=store.root/'projects/p/gone.ftrace';path.parent.mkdir(parents=True)
    path.write_bytes(b'gone')
    keep=path.with_name('keep.ftrace');keep.write_bytes(b'keep')
    events=[]
    original_stat=Path.stat;calls=[0]
    if stage=='size':
        def stat(candidate,*args,**kwargs):
                # First explicit stat counts capacity after directory discovery.
            if candidate==path:
                calls[0]+=1
                if calls[0]==1:path.unlink()
            return original_stat(candidate,*args,**kwargs)
        monkeypatch.setattr(Path,'stat',stat)
    if stage=='walk':
        original_walk=operations.os.walk
        def walk(*args,**kwargs):
            for current,dirs,files in original_walk(*args,**kwargs):
                if current==str(path.parent) and path.exists():path.unlink()
                yield current,dirs,files
        monkeypatch.setattr(operations.os,'walk',walk)
    if stage=='open':
        original_open=Path.open
        def open_file(candidate,*args,**kwargs):
            if candidate==path:path.unlink()
            return original_open(candidate,*args,**kwargs)
        monkeypatch.setattr(Path,'open',open_file)
    def progress(event):
        events.append(event)
        if stage=='write' and event['phase']=='write' and not event['bytes'] and path.exists():path.unlink()
    archive=tmp_path/'backup.zip'
    result=operations.backup(store,archive,full=True,progress=progress)
    assert result['skipped']==1
    with ZipFile(archive) as zipped:
        names=set(zipped.namelist())
        assert 'projects/p/gone.ftrace' not in names
        assert zipped.read('projects/p/keep.ftrace')==b'keep'
        manifest=json.loads(zipped.read('backup-manifest.json'))
        assert manifest['skipped']==['projects/p/gone.ftrace']
        assert names=={r['path'] for r in manifest['files']}|{'backup-manifest.json'}
    assert events[-1]['bytes']==events[-1]['total_bytes']==result['bytes']
    assert events[-1]['files']==events[-1]['total_files']==result['files']
    operations.restore(archive,tmp_path/'restored')


def test_stat_permission_error_is_not_silently_skipped(tmp_path,monkeypatch):
    store=Store(tmp_path/'workspace').initialize()
    path=store.root/'projects/p/private.ftrace';path.parent.mkdir(parents=True);path.write_bytes(b'data')
    original=Path.stat
    def stat(candidate,*args,**kwargs):
        if candidate==path:raise PermissionError('denied')
        return original(candidate,*args,**kwargs)
    monkeypatch.setattr(Path,'stat',stat)
    with pytest.raises(WorkbenchError,match='input_unavailable') as error:
        operations.backup(store,tmp_path/'backup.zip',full=True)
    assert isinstance(error.value.__cause__,PermissionError)
    assert not (tmp_path/'backup.zip').exists()


def test_required_service_snapshot_is_not_skipped(tmp_path,monkeypatch):
    store=Store(tmp_path/'workspace').initialize();original=Path.stat
    def stat(candidate,*args,**kwargs):
        if candidate.name=='service.sqlite' and candidate!=store.path:raise FileNotFoundError('missing snapshot')
        return original(candidate,*args,**kwargs)
    monkeypatch.setattr(Path,'stat',stat)
    with pytest.raises(FileNotFoundError):operations.backup(store,tmp_path/'backup.zip')
    assert not (tmp_path/'backup.zip').exists()


def test_disappearing_after_copy_still_rejects_inconsistent_backup(tmp_path,monkeypatch):
    store=Store(tmp_path/'workspace').initialize()
    path=store.root/'projects/p/gone.ftrace';path.parent.mkdir(parents=True);path.write_bytes(b'gone')
    # Trigger the race after the actual source stream closes, independent of
    # platform-specific path validation/stat counts (which may happen earlier).
    original=Path.open
    class DisappearingStream:
        def __init__(self,stream):self.stream=stream
        def __enter__(self):self.stream.__enter__();return self
        def __exit__(self,*args):
            self.stream.__exit__(*args)
            path.unlink()
        def read(self,*args):return self.stream.read(*args)
    def open_file(candidate,*args,**kwargs):
        stream=original(candidate,*args,**kwargs)
        return DisappearingStream(stream) if candidate==path else stream
    monkeypatch.setattr(Path,'open',open_file)
    archive=tmp_path/'backup.zip'
    with pytest.raises(WorkbenchError,match='backup_input_changed'):
        operations.backup(store,archive,full=True)
    assert not archive.exists()
