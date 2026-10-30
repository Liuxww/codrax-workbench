"""Collector is independent of the app, bounded and never admits a SQL writer."""
import importlib.util
import os
from pathlib import Path
import sqlite3
from contextlib import closing

SCRIPT=Path(__file__).resolve().parents[1]/'deploy/workbench-linux/diagnose_database_locks.py'
spec=importlib.util.spec_from_file_location('database_lock_diagnostics',SCRIPT)
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def test_os_locks_match_database_and_shm_inodes(tmp_path,monkeypatch):
    # Windows fixture exercises Linux /proc text; no Linux syscall proof claimed.
    if not hasattr(os,'major'):
        monkeypatch.setattr(os,'major',lambda device:8,raising=False)
        monkeypatch.setattr(os,'minor',lambda device:1,raising=False)
    workspace=tmp_path/'data';workspace.mkdir()
    proc=tmp_path/'proc';proc.mkdir()
    lines=[]
    for index,name in enumerate(('service.sqlite','service.sqlite-shm')):
        path=workspace/name;path.touch();info=path.stat()
        key='%02x:%02x:%s'%(os.major(info.st_dev),os.minor(info.st_dev),info.st_ino)
        lines.append('%s: POSIX ADVISORY WRITE %s %s 120 120'%(index,100+index,key))
    # Blocked requests must be marked separately from owners.
    lines.append('3: -> POSIX ADVISORY WRITE 201 '+key+' 120 120')
    lines.append('4: POSIX ADVISORY WRITE 999 08:01:999999999 0 EOF')
    (proc/'locks').write_text('\n'.join(lines))
    rows=module.lock_rows(workspace,proc)
    assert [row['pid'] for row in rows]==[100,101,201]
    assert [row['waiting'] for row in rows]==[False,False,True]
    assert rows[1]['path']==str(workspace/'service.sqlite-shm')


def test_sql_probe_is_readonly_even_while_writer_is_active(tmp_path):
    path=tmp_path/'service.sqlite'
    with closing(sqlite3.connect(path)) as writer:
        writer.execute('PRAGMA journal_mode=WAL')
        writer.execute('CREATE TABLE jobs(id,status,attempt,pid,updated)')
        writer.execute("INSERT INTO jobs VALUES('job','running',1,123,0)")
        writer.commit()
        writer.execute('BEGIN IMMEDIATE')
        writer.execute("UPDATE jobs SET attempt=2")
        value=module.database_state(tmp_path)
        assert value['journal_mode']=='wal'
        assert value['jobs'][0]['attempt']==1
        writer.rollback()


def test_missing_database_is_not_created(tmp_path):
    assert 'error' in module.database_state(tmp_path)
    assert list(tmp_path.iterdir())==[]


def test_log_context_preserves_traceback_and_is_bounded(tmp_path):
    path=tmp_path/'worker.log'
    path.write_text('unrelated\n'*1000+'Traceback\ncaller.py line 99\n'
                    'database is locked\ncleanup_catalog_changed\n')
    value=module.error_context(path)
    assert 'Traceback' in value and 'caller.py line 99' in value
    assert len(value)<=80
