"""CLI lifecycle failures must release ownership and never create credentials."""
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys

from perfsage.workbench.auth import Auth
from perfsage.workbench.processes import DispatcherLock
from perfsage.workbench.storage import Store


def invoke(workspace, port):
    environment=dict(os.environ, PYTHONUTF8='1', PYTHONPATH=str(Path(__file__).resolve().parents[1]/'src'))
    return subprocess.run([sys.executable,'-m','perfsage.workbench.cli','--workspace',str(workspace),'serve','--port',str(port)],
                          env=environment,capture_output=True,encoding='utf-8',timeout=30)


def test_uninitialized_cli_never_starts_anonymous_service(tmp_path):
    result=invoke(tmp_path/'uninitialized',8765)
    assert result.returncode!=0 and 'init' in result.stderr
    with Store(tmp_path/'uninitialized').db() as db:
        assert db.execute('SELECT count(*) FROM users').fetchone()[0]==0


def test_occupied_port_releases_dispatcher_ownership(tmp_path):
    store=Store(tmp_path/'occupied').initialize()
    Auth(store).create_user('synthetic-admin',secrets.token_urlsafe(24),admin=True)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));listener.listen(1)
        result=invoke(store.root,listener.getsockname()[1])
    assert result.returncode!=0 and 'bind' in result.stderr.lower()
    lock=DispatcherLock(store.root/'scheduler.lock')
    try:lock.acquire()
    finally:lock.close()
    with store.db() as db:assert db.execute('SELECT count(*) FROM attempts').fetchone()[0]==0


def test_default_profile_label_preserves_existing_configuration(tmp_path):
    from perfsage.workbench.cli import basic_profile
    store=Store(tmp_path).initialize()
    basic_profile(store)
    with store.db(write=True) as db:
        first=dict(db.execute('SELECT * FROM profiles').fetchone())
        assert first['name']=='默认分析'
        db.execute("UPDATE profiles SET name='基础规则（无模型）' WHERE id=?",(first['id'],))
    basic_profile(store)
    with store.db() as db:
        rows=db.execute('SELECT * FROM profiles').fetchall()
        assert len(rows)==1
        assert rows[0]['id']==first['id']
        assert rows[0]['config']==first['config']
        assert rows[0]['revision']==first['revision']
