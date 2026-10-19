"""Synthetic service metadata; never read a user's configuration or Trace."""
from concurrent.futures import ThreadPoolExecutor
import json
import time

import pytest

from perfsage.workbench.auth import Auth
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.storage import Store


PASSWORD = 'synthetic-test-secret-A'


@pytest.fixture
def env(tmp_path):
    store = Store(tmp_path).initialize()
    notifications = []
    auth = Auth(store, lambda *args: notifications.append(args))
    admin = auth.create_user('operator', PASSWORD, admin=True)
    one = auth.create_user('one', PASSWORD, actor=admin)
    two = auth.create_user('two', PASSWORD, actor=admin)
    first = auth.create_project(admin, 'First', one['id'])
    second = auth.create_project(admin, 'Second', two['id'])
    return auth, store, admin, one, two, first, second, notifications


def denied(call, status):
    with pytest.raises(WorkbenchError) as caught:
        call()
    assert caught.value.status == status
    return caught.value.code


def job(store, project, creator, status='running'):
    with store.db(write=True) as db:
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,created,updated) '
                   'VALUES(?,?,?,?,?,?,?,?,?,?)',
                   ('job-' + creator['id'], project['id'], creator['id'], 'analysis', creator['id'], 'digest', '{}', status, time.time(), time.time()))


def test_password_hash_and_bootstrap(env):
    auth, store, admin, one, *_ = env
    with store.db() as db:
        hashed = db.execute('SELECT password_hash FROM users WHERE id=?', (one['id'],)).fetchone()[0]
        audit_text = json.dumps([dict(row) for row in db.execute('SELECT * FROM audit')])
    assert hashed.startswith('$argon2id$v=19$m=65536,t=3,p=1$')
    assert PASSWORD not in audit_text and 'password_hash' not in one
    denied(lambda: auth.create_user('rogue', PASSWORD, admin=True), 401)
    assert auth.create_user('shared-new', PASSWORD, actor=one)['username']=='shared-new'
    denied(lambda: auth.create_user('one', PASSWORD, actor=admin), 409)




def test_session_csrf_origin_logout_and_expiry(env):
    auth, store, _, one, _, first, *_ = env
    session = auth.login('one', PASSWORD, 'loopback')
    second_session = auth.login('one', PASSWORD, 'loopback')
    assert session['token'] != second_session['token']
    assert auth.authenticate(session['token']) == one
    assert auth.check_mutation(session['token'], session['csrf'], 'http://127.0.0.1:8000',
                               ['http://127.0.0.1:8000']) == one
    for csrf, origin in [('bad', 'http://127.0.0.1:8000'), (session['csrf'], 'http://evil'), (session['csrf'], None)]:
        denied(lambda: auth.check_mutation(session['token'], csrf, origin, ['http://127.0.0.1:8000']), 403)
    job(store, first, one)
    auth.logout(session['token'])
    denied(lambda: auth.authenticate(session['token']), 401)
    with store.db(write=True) as db:
        db.execute('UPDATE sessions SET expires=0')
        assert db.execute('SELECT cancel_requested FROM jobs').fetchone()[0] == 0
        assert session['token'] not in json.dumps([dict(r) for r in db.execute('SELECT * FROM sessions')])
    denied(lambda: auth.authenticate(second_session['token']), 401)


def test_rate_limit_persists_failed_attempts(env):
    auth, store, *_ = env
    auth.RATE_ATTEMPTS = 2
    for _ in range(2):
        denied(lambda: auth.login('missing', PASSWORD, 'peer'), 401)
    denied(lambda: auth.login('one', PASSWORD, 'peer'), 429)
    denied(lambda: auth.login('missing', PASSWORD, 'different-peer'), 429)
    with store.db(write=True) as db:
        assert db.execute('SELECT max(count) FROM login_attempts').fetchone()[0] >= 3
        db.execute('UPDATE login_attempts SET window_begin=0')
    assert auth.login('one', PASSWORD, 'peer')['user']['username'] == 'one'


def test_all_accounts_share_projects_and_trace_access_without_members(env):
    auth,store,admin,one,two,first,second,_=env
    with store.db(write=True) as db:
        # Legacy rows are retained during migration, but cannot restrict access.
        db.execute("INSERT INTO members VALUES(?,?,?,?,?)",(first['id'],one['id'],'viewer',0,1))
    for account in (admin,one,two):
        assert [p['id'] for p in auth.list_projects(account)]==[first['id'],second['id']]
        assert auth.require_admin(account)==account
        for project in (first,second):
            for action in ('read','analyze','raw_trace.read','task.submit'):
                assert auth.authorize(account,project['id'],action)['raw_read']
    third=auth.create_project(two,'No membership required')
    assert auth.authorize(one,third['id'],'read')
    with store.db() as db:assert db.execute('SELECT count(*) FROM members WHERE project_id=?',(third['id'],)).fetchone()[0]==0


def test_retired_membership_operations_do_not_change_records_or_stop_jobs(env):
    auth,store,_,one,two,first,*_=env
    job(store,first,one)
    assert denied(lambda:auth.set_member(two,first['id'],one['id'],None,False,1),410)=='membership_retired'
    assert denied(lambda:auth.get_member(two,first['id'],one['id']),410)=='membership_retired'
    assert denied(lambda:auth.set_admin(two,one['id'],False,1),410)=='roles_retired'
    with store.db() as db:
        assert db.execute('SELECT count(*) FROM members').fetchone()[0]==0
        assert db.execute('SELECT cancel_requested FROM jobs').fetchone()[0]==0


def test_disable_tracks_current_execution_actor_and_preserves_last_login(env):
    auth,store,admin,one,two,first,*_=env
    job(store,first,one)
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET projection=?',(json.dumps({'resume_actor':two['id']}),))
    auth.disable_user(two,one['id'])
    with store.db() as db:assert db.execute('SELECT cancel_requested FROM jobs').fetchone()[0]==0
    auth.disable_user(admin,two['id'])
    with store.db() as db:assert db.execute('SELECT cancel_requested FROM jobs').fetchone()[0]==1
    assert denied(lambda:auth.disable_user(admin,admin['id']),409)=='last_enabled_account'
    assert auth.login('operator',PASSWORD,'last-enabled')['user']['id']==admin['id']


def test_concurrent_disable_cannot_remove_all_login_accounts(env):
    auth,store,admin,one,two,*_=env
    auth.disable_user(admin,two['id'])
    def disable(account):
        try:auth.disable_user(account,account['id']);return 'disabled'
        except WorkbenchError as exc:return exc.code
    with ThreadPoolExecutor(max_workers=2) as executor:results=list(executor.map(disable,(admin,one)))
    assert sorted(results)==['disabled','last_enabled_account']
    with store.db() as db:assert db.execute('SELECT count(*) FROM users WHERE enabled=1').fetchone()[0]==1


def test_shared_auth_keeps_identity_and_identifier_validation(env):
    auth,_,_,one,_,first,*_=env
    for bad in ([],{},False,2**100,'','\ud800'):
        denied(lambda:auth.authorize(one,bad,'read'),422)
        denied(lambda:auth.disable_user(one,bad),422)
    for actor in (None,{},[],{'id':[], 'revision':1}):denied(lambda:auth.list_projects(actor),401)
    denied(lambda:auth.authorize(one,'missing','read'),404)
    denied(lambda:auth.authorize(one,first['id'],{}),422)


def test_password_reset_and_mandatory_change(env):
    auth, store, admin, one, _, first, *_ = env
    session = auth.login('one', PASSWORD, 'peer')
    job(store, first, one)
    auth.reset_password(admin, one['id'], 'synthetic-test-secret-B')
    denied(lambda: auth.authenticate(session['token']), 401)
    reset = auth.login('one', 'synthetic-test-secret-B', 'peer')['user']
    denied(lambda: auth.authorize(reset, first['id'], 'read'), 403)
    denied(lambda: auth.change_password(reset, 'incorrect', 'synthetic-test-secret-C'), 401)
    auth.change_password(reset, 'synthetic-test-secret-B', 'synthetic-test-secret-C')
    new = auth.login('one', 'synthetic-test-secret-C', 'peer')['user']
    assert not new['must_change']
    assert auth.authorize(new, first['id'], 'read')
    with store.db() as db:
        assert db.execute('SELECT cancel_requested FROM jobs').fetchone()[0] == 0


def test_late_login_cannot_publish_session_after_password_reset(env, monkeypatch):
    auth, store, admin, *_ = env
    original_verify = type(auth.hasher).verify
    def verify_then_reset(hasher, hashed, password):
        result = original_verify(hasher, hashed, password)
        with store.db() as db:
            user_id = db.execute("SELECT id FROM users WHERE username='one'").fetchone()[0]
        auth.reset_password(admin, user_id, 'synthetic-test-secret-B')
        return result
    monkeypatch.setattr(type(auth.hasher), 'verify', verify_then_reset)
    denied(lambda: auth.login('one', PASSWORD, 'peer'), 401)
    with store.db() as db:
        assert db.execute('SELECT count(*) FROM sessions').fetchone()[0] == 0




















def test_local_admin_recovery_revokes_session_but_preserves_tasks_and_roles(env):
    auth, store, admin, one, _, first, _, notifications = env
    session = auth.login('operator', PASSWORD, 'peer')
    unrelated_session = auth.login('one', PASSWORD, 'peer')
    job(store, first, one)
    with store.db() as db:
        before_users = [dict(row) for row in db.execute('SELECT id,enabled,admin,must_change FROM users ORDER BY id')]
        before_members = [dict(row) for row in db.execute('SELECT * FROM members ORDER BY project_id,user_id')]
    recovered = auth.recover_local_admin('operator', 'synthetic-recovered-secret')
    assert recovered['id'] == admin['id'] and recovered['revision'] == admin['revision'] + 1
    denied(lambda: auth.authenticate(session['token']), 401)
    assert auth.authenticate(unrelated_session['token']) == one
    denied(lambda: auth.login('operator', PASSWORD, 'peer'), 401)
    assert auth.login('operator', 'synthetic-recovered-secret', 'peer')['user'] == recovered
    with store.db() as db:
        assert before_users == [dict(row) for row in db.execute('SELECT id,enabled,admin,must_change FROM users ORDER BY id')]
        assert before_members == [dict(row) for row in db.execute('SELECT * FROM members ORDER BY project_id,user_id')]
        assert db.execute('SELECT cancel_requested FROM jobs').fetchone()[0] == 0
        recovery = dict(db.execute("SELECT * FROM audit WHERE action='admin.local_recovery'").fetchone())
        assert recovery['actor'] is None
        assert 'synthetic-recovered-secret' not in json.dumps(recovery)
    assert notifications == []
    from perfsage.workbench.processes import DispatcherLock
    lock = DispatcherLock(store.root / 'scheduler.lock')
    try:
        lock.acquire()
    finally:
        lock.close()


@pytest.mark.parametrize('username', ['missing', 'disabled-admin'])
def test_local_admin_recovery_rejects_unknown_ordinary_and_disabled_users(env, username):
    auth, store, admin, *_ = env
    disabled = auth.create_user('disabled-admin', PASSWORD, admin=True, actor=admin)
    auth.disable_user(admin, disabled['id'])
    denied(lambda: auth.recover_local_admin(username, 'synthetic-recovered-secret'), 404)
    with store.db() as db:
        assert db.execute("SELECT count(*) FROM audit WHERE action='admin.local_recovery'").fetchone()[0] == 0
    from perfsage.workbench.processes import DispatcherLock
    lock = DispatcherLock(store.root / 'scheduler.lock')
    try:
        lock.acquire()
    finally:
        lock.close()


def test_local_admin_recovery_requires_stopped_dispatcher_and_releases_on_exception(env, monkeypatch):
    auth, store, admin, *_ = env
    from perfsage.workbench.processes import DispatcherLock
    active = DispatcherLock(store.root / 'scheduler.lock')
    active.acquire()
    try:
        assert denied(lambda: auth.recover_local_admin('operator', 'synthetic-recovered-secret'), 409) == 'service_must_be_stopped'
    finally:
        active.close()
    original_hash = type(auth.hasher).hash
    def fail_hash(*args, **kwargs):
        raise RuntimeError('synthetic hasher failure')
    monkeypatch.setattr(type(auth.hasher), 'hash', fail_hash)
    with pytest.raises(RuntimeError, match='synthetic hasher failure'):
        auth.recover_local_admin('operator', 'synthetic-recovered-secret')
    monkeypatch.setattr(type(auth.hasher), 'hash', original_hash)
    active.acquire()
    active.close()
    with store.db() as db:
        assert db.execute('SELECT revision FROM users WHERE id=?', (admin['id'],)).fetchone()[0] == admin['revision']






def test_default_login_does_not_replace_existing_credentials(tmp_path):
    auth = Auth(Store(tmp_path).initialize())
    account = auth.create_user('guest', 'private')
    assert denied(lambda: auth.login('guest', 'guest123', 'peer'), 401) == 'invalid_credentials'
    assert auth.login('guest', 'private', 'peer')['user'] == account


def test_default_login_preserves_password_changes_and_disabling(tmp_path):
    auth = Auth(Store(tmp_path).initialize())
    operator = auth.create_user('operator', PASSWORD)
    account = auth.login('guest', 'guest123', 'peer')['user']
    auth.change_password(account, 'guest123', 'x')
    denied(lambda: auth.login('guest', 'guest123', 'peer'), 401)
    account = auth.login('guest', 'x', 'peer')['user']
    auth.disable_user(operator, account['id'])
    denied(lambda: auth.login('guest', 'x', 'peer'), 401)
    denied(lambda: auth.login('guest', 'guest123', 'peer'), 401)


def test_concurrent_default_login_provisions_one_identity(tmp_path):
    store = Store(tmp_path).initialize()
    auth = Auth(store)
    with ThreadPoolExecutor(max_workers=2) as executor:
        sessions = list(executor.map(lambda peer: auth.login('guest', 'guest123', peer), ['one', 'two']))
    assert sessions[0]['user'] == sessions[1]['user']
    assert sessions[0]['token'] != sessions[1]['token']
    with store.db() as db:
        assert db.execute('SELECT count(*) FROM users').fetchone()[0] == 1
