"""Login identities for a shared workspace; legacy roles are inert metadata.

The scheduler notification is advisory: cancellation intent is committed before
it is sent, so a failed notification cannot undo permission revocation.
"""
import hashlib
import hmac
import json
import secrets
import sqlite3
import time

from argon2 import PasswordHasher, Type
from argon2.exceptions import VerificationError, InvalidHashError

from .contracts import WorkbenchError
from .storage import audit, identity


def _public(row):
    return {key: (bool(row[key]) if key in ('enabled', 'admin', 'must_change') else row[key])
            for key in ('id', 'username', 'enabled', 'admin', 'must_change', 'revision')}


def _digest(token):
    if not isinstance(token, str) or not token:
        raise WorkbenchError('unauthenticated', 401)
    try:
        return hashlib.sha256(token.encode('utf-8')).hexdigest()
    except UnicodeError:
        raise WorkbenchError('unauthenticated', 401) from None


def _identifier(value, code='invalid_id', status=422):
    if not isinstance(value, str) or not value or len(value) > 128:
        raise WorkbenchError(code, status)
    try:
        value.encode('utf-8')
    except UnicodeError:
        raise WorkbenchError(code, status) from None
    return value


class Auth:
    DEFAULT_USERNAME = 'guest'
    DEFAULT_PASSWORD = 'guest123'
    SESSION_SECONDS = 8 * 3600
    RATE_SECONDS = 300
    RATE_ATTEMPTS = 10

    def __init__(self, store, on_revoke=None):
        self.store, self.on_revoke = store, on_revoke
        self.hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1,
                                     hash_len=32, salt_len=16, type=Type.ID)
        self._dummy_hash = self.hasher.hash(secrets.token_urlsafe(32))

    @staticmethod
    def _password(password):
        if not isinstance(password, str) or not 1 <= len(password) <= 1024:
            raise WorkbenchError('invalid_password', message='密码不能为空，且不能超过 1024 个字符')
        try:
            password.encode('utf-8')
        except UnicodeError:
            raise WorkbenchError('invalid_password') from None
        return password

    @staticmethod
    def _actor(db, user, allow_change=False):
        if not isinstance(user, dict) or type(user.get('revision')) is not int:
            raise WorkbenchError('unauthenticated', 401)
        _identifier(user.get('id'), 'unauthenticated', 401)
        row = db.execute('SELECT * FROM users WHERE id=?',
                         ((user or {}).get('id'),)).fetchone()
        if not row or not row['enabled'] or row['revision'] != user.get('revision'):
            raise WorkbenchError('unauthenticated', 401)
        if row['must_change'] and not allow_change:
            raise WorkbenchError('password_change_required', 403)
        return row

    @staticmethod
    def _member(db, user_id, project_id, capability):
        # Compatibility adapter: membership rows no longer grant/restrict access.
        _identifier(user_id)
        _identifier(project_id)
        if not isinstance(capability, str):
            raise WorkbenchError('invalid_capability')
        if capability not in {'read','analyze','report.read','evidence.read','task.read',
                              'dataset.read','history.read','log.read','task.submit',
                              'dataset.write','raw_trace.read'}:
            raise WorkbenchError('capability_retired', 410)
        if not db.execute('SELECT 1 FROM projects WHERE id=?', (project_id,)).fetchone():
            raise WorkbenchError('not_found', 404)
        return {'project_id': project_id, 'user_id': user_id, 'role': 'shared', 'raw_read': True}

    def create_user(self, username, password, admin=False, must_change=False, actor=None):
        return self._create_user(username,password,admin,must_change,actor)

    def register(self,username,password,rate_key):
        key='register:'+hashlib.sha256(str(rate_key).encode()).hexdigest()
        now=time.time()
        with self.store.db(write=True) as db:
            row=db.execute('SELECT * FROM login_attempts WHERE key=?',(key,)).fetchone()
            count=row['count'] if row and now-row['window_begin']<self.RATE_SECONDS else 0
            if count>=self.RATE_ATTEMPTS:raise WorkbenchError('registration_rate_limited',429,retryable=True)
            db.execute('INSERT OR REPLACE INTO login_attempts VALUES(?,?,?)',(key,count+1,row['window_begin'] if count else now))
        return self._create_user(username,password,False,False,None,self_registration=True)

    def _create_user(self, username, password, admin, must_change, actor, self_registration=False):
        if type(admin) is not bool or type(must_change) is not bool:
            raise WorkbenchError('invalid_fields')
        if not isinstance(username, str) or not username.strip() or len(username) > 128:
            raise WorkbenchError('invalid_username')
        username = username.strip()
        try:
            username.encode('utf-8')
        except UnicodeError:
            raise WorkbenchError('invalid_username') from None
        hashed = self.hasher.hash(self._password(password))
        with self.store.db(write=True) as db:
            if db.execute('SELECT 1 FROM users LIMIT 1').fetchone():
                if not self_registration:self._actor(db, actor)
            elif actor is not None:
                raise WorkbenchError('initial_account_required', 409)
            user_id = identity('usr')
            try:
                db.execute('INSERT INTO users(id,username,password_hash,admin,must_change) VALUES(?,?,?,?,?)',
                           (user_id, username, hashed, bool(admin), bool(must_change)))
            except sqlite3.IntegrityError:
                raise WorkbenchError('username_exists', 409) from None
            audit(db, user_id if self_registration else (actor or {}).get('id'), 'user.register' if self_registration else 'user.create', user_id,
                  details={'admin': bool(admin), 'must_change': bool(must_change)})
            return _public(db.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone())

    def login(self, username, password, rate_key):
        if not isinstance(username, str) or not isinstance(password, str) or len(password) > 1024:
            raise WorkbenchError('invalid_credentials', 401)
        username = username.strip()
        try:
            username.encode('utf-8')
            password.encode('utf-8')
        except UnicodeError:
            raise WorkbenchError('invalid_credentials', 401) from None
        now = time.time()
        keys = ['peer:' + hashlib.sha256(str(rate_key).encode()).hexdigest(),
                'user:' + hashlib.sha256(username.encode()).hexdigest()]
        limited = False
        with self.store.db(write=True) as db:
            for key in keys:
                row = db.execute('SELECT * FROM login_attempts WHERE key=?', (key,)).fetchone()
                count = row['count'] if row and now - row['window_begin'] < self.RATE_SECONDS else 0
                begin = row['window_begin'] if count else now
                limited = limited or count >= self.RATE_ATTEMPTS
                db.execute('INSERT OR REPLACE INTO login_attempts VALUES(?,?,?)',
                           (key, count + 1, begin))
            row = db.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
            snapshot = dict(row) if row else None
            if limited:
                audit(db, None, 'login.rate_limit')
        if limited:
            raise WorkbenchError('login_rate_limited', 429, retryable=True)
        if snapshot is None and username == self.DEFAULT_USERNAME and password == self.DEFAULT_PASSWORD:
            # Provision once through the normal identity/session flow. Never reset
            # an existing account, including one renamed, disabled or rekeyed.
            hashed = self.hasher.hash(password)
            with self.store.db(write=True) as db:
                if not db.execute("SELECT 1 FROM settings WHERE key='default_login_account'").fetchone():
                    user_id = identity('usr')
                    inserted = db.execute('INSERT OR IGNORE INTO users(id,username,password_hash) VALUES(?,?,?)',
                                          (user_id, username, hashed)).rowcount
                    if inserted:
                        db.execute("INSERT INTO settings(key,value) VALUES('default_login_account',?)", (user_id,))
                        audit(db, None, 'user.default_create', user_id)
                row = db.execute('SELECT * FROM users WHERE username=?', (username,)).fetchone()
                snapshot = dict(row) if row else None
        try:
            valid = self.hasher.verify(snapshot['password_hash'] if snapshot else self._dummy_hash, password)
        except (VerificationError, InvalidHashError):
            valid = False
        if not valid or not snapshot or not snapshot['enabled']:
            with self.store.db(write=True) as db:
                audit(db, None, 'login.failed')
            raise WorkbenchError('invalid_credentials', 401)
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        with self.store.db(write=True) as db:
            current = db.execute('SELECT * FROM users WHERE id=?', (snapshot['id'],)).fetchone()
            if not current or not current['enabled'] or current['revision'] != snapshot['revision']:
                raise WorkbenchError('invalid_credentials', 401)
            db.execute('INSERT INTO sessions VALUES(?,?,?,?,?)',
                       (_digest(token), current['id'], now + self.SESSION_SECONDS, csrf, current['revision']))
            audit(db, current['id'], 'login.success')
            return {'token': token, 'csrf': csrf, 'user': _public(current)}

    def authenticate(self, token):
        with self.store.db() as db:
            row = db.execute('SELECT u.*,s.expires,s.user_revision FROM sessions s '
                             'JOIN users u ON u.id=s.user_id WHERE s.digest=?', (_digest(token),)).fetchone()
            if not row or not row['enabled'] or row['expires'] <= time.time() or row['revision'] != row['user_revision']:
                raise WorkbenchError('unauthenticated', 401)
            return _public(row)

    def check_mutation(self, token, csrf, origin, allowed_origins):
        """HTTP supplies its explicit Origin allowlist; no substring matching."""
        user = self.authenticate(token)
        with self.store.db() as db:
            row = db.execute('SELECT csrf FROM sessions WHERE digest=?', (_digest(token),)).fetchone()
        if (not row or not isinstance(csrf, str) or not csrf.isascii()
                or not hmac.compare_digest(row['csrf'], csrf)
                or not isinstance(origin, str) or not origin or origin not in allowed_origins):
            raise WorkbenchError('csrf_rejected', 403)
        return user

    def logout(self, token):
        with self.store.db(write=True) as db:
            row = db.execute('SELECT user_id FROM sessions WHERE digest=?', (_digest(token),)).fetchone()
            db.execute('DELETE FROM sessions WHERE digest=?', (_digest(token),))
            if row:
                audit(db, row['user_id'], 'logout')

    def authorize(self, user, project_id, capability):
        with self.store.db() as db:
            actor = self._actor(db, user)
            return self._member(db, actor['id'], project_id, capability)

    def require_account(self, user):
        """Legacy name: every authenticated account can manage the shared service."""
        with self.store.db() as db:
            return _public(self._actor(db, user))

    def require_admin(self, user):
        # Legacy API spelling; there is no administrator privilege.
        return self.require_account(user)

    def list_projects(self, user):
        with self.store.db() as db:
            self._actor(db, user)
            return [dict(row) for row in db.execute(
                'SELECT id,name,revision FROM projects ORDER BY created,id')]

    def create_project(self, user, name, admin_user_id=None):
        if admin_user_id is not None: _identifier(admin_user_id)
        if not isinstance(name, str) or not name.strip() or len(name) > 200:
            raise WorkbenchError('invalid_project_name')
        try:
            name.encode('utf-8')
        except UnicodeError:
            raise WorkbenchError('invalid_project_name') from None
        with self.store.db(write=True) as db:
            actor = self._actor(db, user)
            project_id = identity('prj')
            db.execute('INSERT INTO projects(id,name,created) VALUES(?,?,?)', (project_id, name.strip(), time.time()))
            audit(db, actor['id'], 'project.create', project_id, project_id,
                  {'admin_user_id': admin_user_id})
            return dict(db.execute('SELECT * FROM projects WHERE id=?', (project_id,)).fetchone())

    def ensure_workspace(self, user):
        """Pin an existing storage scope, or create one once, without moving history."""
        with self.store.db(write=True) as db:
            actor = self._actor(db, user)
            setting = db.execute("SELECT value FROM settings WHERE key='portal_workspace'").fetchone()
            row = db.execute('SELECT * FROM projects WHERE id=?', (setting['value'],)).fetchone() if setting else None
            if row is None:
                row = db.execute('SELECT * FROM projects ORDER BY created,id LIMIT 1').fetchone()
                if row is None:
                    key = identity('prj')
                    db.execute('INSERT INTO projects(id,name,created) VALUES(?,?,?)', (key, '共享工作区', time.time()))
                    audit(db, actor['id'], 'workspace.create', key, key)
                    row = db.execute('SELECT * FROM projects WHERE id=?', (key,)).fetchone()
                db.execute("INSERT OR REPLACE INTO settings(key,value) VALUES('portal_workspace',?)", (row['id'],))
            return dict(row)

    def get_member(self, user, project_id, user_id):
        self.require_account(user)
        raise WorkbenchError('membership_retired', 410)

    @staticmethod
    def _retain_enabled_account(db):
        # Authentication remains usable even after account disable operations.
        if not db.execute('SELECT 1 FROM users WHERE enabled=1 LIMIT 1').fetchone():
            raise WorkbenchError('last_enabled_account', 409)

    @staticmethod
    def _cancel(db, user_id, project_id=None):
        sql = "SELECT id,creator,projection FROM jobs WHERE status NOT IN ('completed','partial','failed','cancelled')"
        args = []
        if project_id is not None:
            sql += ' AND project_id=?'
            args.append(project_id)
        revoked = []
        for job in db.execute(sql, args):
            try:
                projection = json.loads(job['projection'] or '{}')
            except (TypeError, ValueError):
                projection = {}
            actor = projection.get('resume_actor', job['creator']) if isinstance(projection, dict) else job['creator']
            if actor == user_id:
                revoked.append((time.time(), job['id']))
        from .job_authority import request_cancel
        for timestamp,job_id in revoked:request_cancel(db,job_id,now=timestamp)

    def _notify(self, user_id, project_id=None):
        if self.on_revoke:
            try:
                self.on_revoke(user_id, project_id)
            except Exception:
                # Persistent intent remains authoritative; do not report rollback.
                with self.store.db(write=True) as db:
                    audit(db, None, 'revocation.notification_failed', user_id, project_id)

    def set_member(self, user, project_id, user_id, role, raw_read, revision):
        self.require_account(user)
        raise WorkbenchError('membership_retired', 410)

    def disable_user(self, user, user_id, platform_successor=None, project_successors=None):
        _identifier(user_id)
        if platform_successor is not None or project_successors:
            raise WorkbenchError('membership_retired', 410)
        with self.store.db(write=True) as db:
            actor = self._actor(db, user)
            if not db.execute('SELECT 1 FROM users WHERE id=?', (user_id,)).fetchone():
                raise WorkbenchError('not_found', 404)
            db.execute('UPDATE users SET enabled=0,revision=revision+1 WHERE id=?', (user_id,))
            self._retain_enabled_account(db)
            db.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
            self._cancel(db, user_id)
            audit(db, actor['id'], 'user.disable', user_id)
        self._notify(user_id)

    def set_admin(self, user, user_id, admin, revision):
        self.require_account(user)
        raise WorkbenchError('roles_retired', 410)

    def reset_password(self, user, user_id, password, must_change=True):
        _identifier(user_id)
        if type(must_change) is not bool:
            raise WorkbenchError('invalid_fields')
        hashed = self.hasher.hash(self._password(password))
        with self.store.db(write=True) as db:
            actor = self._actor(db, user)
            if not db.execute('SELECT 1 FROM users WHERE id=?', (user_id,)).fetchone():
                raise WorkbenchError('not_found', 404)
            db.execute('UPDATE users SET password_hash=?,must_change=?,revision=revision+1 WHERE id=?',
                       (hashed, bool(must_change), user_id))
            db.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
            audit(db, actor['id'], 'password.reset', user_id)

    def change_password(self, user, current_password, new_password):
        if not isinstance(current_password, str) or len(current_password) > 1024:
            raise WorkbenchError('invalid_credentials', 401)
        try:
            current_password.encode('utf-8')
        except UnicodeError:
            raise WorkbenchError('invalid_credentials', 401) from None
        with self.store.db() as db:
            actor = dict(self._actor(db, user, allow_change=True))
        try:
            self.hasher.verify(actor['password_hash'], current_password)
        except (VerificationError, InvalidHashError, TypeError):
            raise WorkbenchError('invalid_credentials', 401) from None
        hashed = self.hasher.hash(self._password(new_password))
        with self.store.db(write=True) as db:
            self._actor(db, user, allow_change=True)
            db.execute('UPDATE users SET password_hash=?,must_change=0,revision=revision+1 WHERE id=?',
                       (hashed, actor['id']))
            db.execute('DELETE FROM sessions WHERE user_id=?', (actor['id'],))
            audit(db, actor['id'], 'password.change', actor['id'])

    def recover_local_admin(self, username, password):
        """CLI-only recovery under the trusted local workspace boundary.

        Possession of filesystem access to this workspace is the authority;
        HTTP must never expose this method. The dispatcher lock is held across
        validation and commit, so a stopped service cannot start midway through
        recovery. Existing roles, enabled state, and background tasks stay intact.
        """
        from .processes import DispatcherLock
        if not isinstance(username, str) or not username.strip():
            raise WorkbenchError('invalid_username')
        try:
            username.encode('utf-8')
        except UnicodeError:
            raise WorkbenchError('invalid_username') from None
        password = self._password(password)
        lock = DispatcherLock(self.store.root / 'scheduler.lock')
        try:
            try:
                lock.acquire()
            except RuntimeError:
                raise WorkbenchError('service_must_be_stopped', 409,
                                     message='请先停止工作台服务，再执行本机管理员恢复') from None
            with self.store.db() as db:
                target = db.execute('SELECT * FROM users WHERE username=?',(username.strip(),)).fetchone()
                if not target or not target['enabled']:
                    raise WorkbenchError('admin_recovery_unavailable',404,
                                         message='只可恢复已经存在且有效的账号')
            hashed = self.hasher.hash(password)
            with self.store.db(write=True) as db:
                target = db.execute('SELECT * FROM users WHERE username=?', (username.strip(),)).fetchone()
                if not target or not target['enabled']:
                    raise WorkbenchError('admin_recovery_unavailable', 404,
                                         message='只可恢复已经存在且有效的账号')
                db.execute('UPDATE users SET password_hash=?,revision=revision+1 WHERE id=?',
                           (hashed, target['id']))
                db.execute('DELETE FROM sessions WHERE user_id=?', (target['id'],))
                audit(db, None, 'admin.local_recovery', target['id'],
                      details={'before_revision': target['revision'], 'revision': target['revision'] + 1})
                return _public(db.execute('SELECT * FROM users WHERE id=?', (target['id'],)).fetchone())
        finally:
            lock.close()
