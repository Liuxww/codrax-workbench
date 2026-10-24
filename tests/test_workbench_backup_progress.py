from zipfile import ZipFile,ZIP_STORED
import pytest
from perfsage.workbench.operations import backup,restore
from perfsage.workbench.storage import Store
from perfsage.workbench.backup_progress import BackupProgress


def test_full_stored_backup_has_chunk_progress_and_restores(tmp_path):
    store=Store(tmp_path/'workspace').initialize()
    path=store.root/'projects/p/large.ftrace';path.parent.mkdir(parents=True)
    content=b'trace\n'*600000;path.write_bytes(content)
    events=[];archive=tmp_path/'backup.zip'
    result=backup(store,archive,full=True,compression='stored',progress=events.append)
    assert {'starting','snapshot','scan','write','complete'} <= {e['phase'] for e in events}
    writing=[e for e in events if e['phase']=='write']
    assert any(0<e['bytes']<e['total_bytes'] for e in writing)
    assert [e['bytes'] for e in writing]==sorted(e['bytes'] for e in writing)
    assert events[-1]['bytes']==events[-1]['total_bytes']==result['bytes']
    assert events[-1]['files']==result['files']
    with ZipFile(archive) as source:assert all(i.compress_type==ZIP_STORED for i in source.infolist())
    restore(archive,tmp_path/'clone')
    assert (tmp_path/'clone/projects/p/large.ftrace').read_bytes()==content


def test_progress_failure_removes_partial_archive_and_releases_lock(tmp_path):
    store=Store(tmp_path/'workspace').initialize();archive=tmp_path/'backup.zip'
    def fail(event):
        if event['phase']=='write' and event['bytes']:raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError,match='cancelled'):backup(store,archive,progress=fail)
    assert not archive.exists()
    backup(store,archive)
    assert archive.exists()


def test_console_progress_throttles_and_always_reports_completion():
    now=[0];messages=[];report=BackupProgress(clock=lambda:now[0],emit=messages.append)
    event=dict(phase='write',bytes=0,total_bytes=2097152,files=0,total_files=1)
    report(event)
    now[0]=0.5;report(dict(event,bytes=1048576))
    assert len(messages)==1
    now[0]=1;report(dict(event,bytes=1048576))
    assert '50.0%' in messages[-1] and '1.0 MiB/s' in messages[-1]
    report(dict(event,phase='complete',bytes=2097152,files=1))
    assert '完成 100.0%' in messages[-1] and '文件 1/1' in messages[-1]


def test_backup_cli_accepts_stored_progress(tmp_path,capsys):
    from perfsage.workbench.cli import main
    Store(tmp_path/'workspace').initialize()
    main(['--workspace',str(tmp_path/'workspace'),'backup',str(tmp_path/'backup.zip'),
          '--compression','stored','--progress'])
    output=capsys.readouterr().out
    assert '数据库快照' in output and '完成 100.0%' in output
