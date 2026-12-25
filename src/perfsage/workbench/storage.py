"""Service metadata only; engine tables remain owned by the task facade."""
from contextlib import contextmanager, nullcontext
import json
import logging
import os
from pathlib import Path
import sqlite3
import time
import threading
import traceback
import uuid

from .identifiers import dated_identity

WRITE_LOCK_WAIT_SECONDS = 30
LOG = logging.getLogger(__name__)


def is_write_admission_timeout(error):
    """Distinguish bounded admission failure from an error in owned SQL work."""
    return (isinstance(error, sqlite3.OperationalError) and
            getattr(error, '_perfsage_write_admission_timeout', False) is True)


def _acquire_write(db, cancelled,wait_seconds=None):
    """Bound admission waits; the transaction body is never replayed."""
    started=time.monotonic()
    deadline = started + (WRITE_LOCK_WAIT_SECONDS if wait_seconds is None else wait_seconds)
    for statement in ('PRAGMA journal_mode=WAL', 'BEGIN IMMEDIATE'):
        while True:
            if cancelled is not None and cancelled():
                from .contracts import WorkbenchError
                raise WorkbenchError('cancelled', 409)
            remaining = max(0, deadline - time.monotonic())
            db.execute('PRAGMA busy_timeout=' + str(int(min(.1, remaining) * 1000)))
            try:
                db.execute(statement)
                break
            except sqlite3.OperationalError as error:
                code = getattr(error, 'sqlite_errorcode', None)
                contention = isinstance(code, int) and (code & 255) in (
                    getattr(sqlite3, 'SQLITE_BUSY', 5), getattr(sqlite3, 'SQLITE_LOCKED', 6))
                if code is None:
                    # Python 3.8-3.10 SQLite errors lack sqlite_errorcode. Match
                    # only SQLite's canonical lock messages, not arbitrary
                    # OperationalError text or transaction-body failures.
                    contention = str(error).partition(':')[0].strip().lower() in (
                        'database is locked', 'database table is locked', 'database schema is locked')
                if not contention:
                    raise
                if time.monotonic() >= deadline:
                    # Preserve the original SQLite exception/code for storage
                    # and worker callers. Only HTTP composition translates it.
                    error._perfsage_write_admission_timeout = True
                    if wait_seconds == 0:
                        raise  # A nonblocking writer probe expects contention.
                    databases=db.execute('PRAGMA database_list').fetchall()
                    path=next((row[2] for row in databases if row[1]=='main'),'<unknown>')
                    LOG.warning('stage=service_write status=lock_timeout path=%s statement=%s '
                                'wait_seconds=%.3f pid=%s thread=%s caller=%s',
                                path,statement,time.monotonic()-started,os.getpid(),threading.get_ident(),
                                traceback.extract_stack(limit=6)[:-1],exc_info=True)
                    raise
                time.sleep(min(.02, max(0, deadline - time.monotonic())))
    db.execute('PRAGMA busy_timeout=10000')
    if cancelled is not None and cancelled():
        from .contracts import WorkbenchError
        raise WorkbenchError('cancelled', 409)

SCHEMA_VERSION = 10
TABLES = [
'''CREATE TABLE users(id TEXT PRIMARY KEY,username TEXT UNIQUE NOT NULL,password_hash TEXT NOT NULL,
 enabled INTEGER NOT NULL DEFAULT 1,admin INTEGER NOT NULL DEFAULT 0,must_change INTEGER NOT NULL DEFAULT 0,
 revision INTEGER NOT NULL DEFAULT 1)''',
'''CREATE TABLE sessions(digest TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),
 expires REAL NOT NULL,csrf TEXT NOT NULL,user_revision INTEGER NOT NULL)''',
'''CREATE TABLE projects(id TEXT PRIMARY KEY,name TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1,created REAL NOT NULL)''',
'''CREATE TABLE members(project_id TEXT REFERENCES projects(id),user_id TEXT REFERENCES users(id),
 role TEXT NOT NULL CHECK(role IN ('admin','analyst','viewer')),raw_read INTEGER NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1,PRIMARY KEY(project_id,user_id))''',
'''CREATE TABLE import_roots(id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id),path TEXT NOT NULL,
 label TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1)''',
'''CREATE TABLE profiles(id TEXT PRIMARY KEY,project_id TEXT,name TEXT NOT NULL,config TEXT NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1)''',
'''CREATE TABLE datasets(id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id),creator TEXT REFERENCES users(id),
 status TEXT NOT NULL,request TEXT NOT NULL,manifest TEXT,revision INTEGER NOT NULL DEFAULT 1,
 error_code TEXT,created REAL NOT NULL)''',
'''CREATE TABLE assets(id TEXT PRIMARY KEY,dataset_id TEXT REFERENCES datasets(id),project_id TEXT REFERENCES projects(id),
 name TEXT NOT NULL,storage_path TEXT NOT NULL,sha256 TEXT,size INTEGER NOT NULL,side TEXT NOT NULL,
 kind TEXT NOT NULL DEFAULT 'trace',root_id TEXT,relative_path TEXT,available INTEGER NOT NULL DEFAULT 1)''',
'''CREATE TABLE jobs(id TEXT PRIMARY KEY,project_id TEXT REFERENCES projects(id),creator TEXT REFERENCES users(id),
 kind TEXT NOT NULL,request_key TEXT NOT NULL,request_digest TEXT NOT NULL,request TEXT NOT NULL,status TEXT NOT NULL,
 dataset_id TEXT,engine_request_id TEXT UNIQUE,engine_run_id TEXT,cancel_requested INTEGER NOT NULL DEFAULT 0,
 explicit_resume INTEGER NOT NULL DEFAULT 0,attempt INTEGER NOT NULL DEFAULT 0,error_code TEXT,projection TEXT,
 pid INTEGER,start_identity TEXT,created REAL NOT NULL,updated REAL NOT NULL,
 UNIQUE(project_id,creator,request_key))''',
'''CREATE TABLE attempts(id TEXT PRIMARY KEY,job_id TEXT REFERENCES jobs(id),number INTEGER NOT NULL,
 pid INTEGER,start_identity TEXT,phase TEXT,status TEXT NOT NULL,started REAL NOT NULL,finished REAL,reason TEXT,
 UNIQUE(job_id,number))''',
'''CREATE TABLE artifacts(id TEXT PRIMARY KEY,job_id TEXT REFERENCES jobs(id),project_id TEXT REFERENCES projects(id),
 name TEXT NOT NULL,path TEXT NOT NULL,media_type TEXT NOT NULL,access TEXT NOT NULL,sha256 TEXT,
 state TEXT NOT NULL DEFAULT 'published',UNIQUE(job_id,name))''',
'''CREATE TABLE evidence(id TEXT PRIMARY KEY,job_id TEXT REFERENCES jobs(id),project_id TEXT REFERENCES projects(id),
 asset_id TEXT REFERENCES assets(id),source_id TEXT,scope TEXT NOT NULL,label TEXT NOT NULL)''',
'''CREATE TABLE audit(id INTEGER PRIMARY KEY AUTOINCREMENT,actor TEXT,project_id TEXT,action TEXT NOT NULL,
 object_id TEXT,details TEXT NOT NULL,created REAL NOT NULL)''',
'''CREATE TABLE login_attempts(key TEXT PRIMARY KEY,count INTEGER NOT NULL,window_begin REAL NOT NULL)''',
'''CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT NOT NULL)''',
'CREATE INDEX jobs_queue ON jobs(status,created)',
'CREATE INDEX jobs_project ON jobs(project_id,created)',
'CREATE INDEX audit_project ON audit(project_id,id)',
]

# Performance-only, backwards-compatible indexes. Install before the service
# admits concurrent work; never build them in upload or analysis transactions.
WRITE_INDEXES = (
    'CREATE INDEX IF NOT EXISTS attempts_finished ON attempts(finished,job_id)',
    'CREATE INDEX IF NOT EXISTS evidence_job ON evidence(job_id)',
    'CREATE INDEX IF NOT EXISTS evidence_asset ON evidence(asset_id)',
    'CREATE INDEX IF NOT EXISTS assets_dataset ON assets(dataset_id)',
    'CREATE INDEX IF NOT EXISTS assets_dataset_project_name ON assets(dataset_id,project_id,name)',
    'CREATE INDEX IF NOT EXISTS assets_storage_available ON assets(storage_path,available)',
    'CREATE INDEX IF NOT EXISTS assets_project_available_path ON assets(project_id,available,storage_path)',
    'CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id)',
    'CREATE INDEX IF NOT EXISTS audit_object_action ON audit(object_id,action,id)',
    "CREATE INDEX IF NOT EXISTS datasets_list ON datasets(created DESC,id DESC) WHERE status!='deleted'",
    "CREATE INDEX IF NOT EXISTS datasets_project_list ON datasets(project_id,created DESC,id DESC) WHERE status!='deleted'",
    'CREATE INDEX IF NOT EXISTS jobs_list ON jobs(created DESC,id DESC)',
    "CREATE INDEX IF NOT EXISTS jobs_dataset_prepare ON jobs(dataset_id,created DESC) WHERE kind='prepare'",
)


def identity(prefix, *, created=None):
    if prefix in ('prj', 'dataset', 'job'):
        return dated_identity(prefix, time.time() if created is None else created)
    return prefix + '-' + uuid.uuid4().hex


def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)


def cleanup_exempt(db,kind,key):
    return db.execute('SELECT 1 FROM settings WHERE key=?',(f'cleanup-exempt:{kind}:{key}',)).fetchone() is not None


def audit(db,actor,action,object_id=None,project_id=None,details=None):
    db.execute('INSERT INTO audit(actor,project_id,action,object_id,details,created) VALUES(?,?,?,?,?,?)',
               (actor,project_id,action,object_id,encode(details or {}),time.time()))


class Store:
    def __init__(self,workspace):
        self.root=Path(workspace).resolve()
        self.path=self.root/'service.sqlite'
        from .artifact_reads import ArtifactReadCache
        self.artifact_reads=ArtifactReadCache()
        self.online_report_reads=ArtifactReadCache(max_entries=4)
        self.online_layouts=ArtifactReadCache()
        self.online_parts=ArtifactReadCache(max_entries=8)

    def runtime_storage(self, *, db=None):
        if db is None:
            with self.db() as db:
                return self.runtime_storage(db=db)
        row=db.execute("SELECT value FROM settings WHERE key='runtime-storage'").fetchone()
        return json.loads(row[0]) if row else {}

    def check_storage_layout(self,db,value):
        """Compare validated placement with the frozen workspace, including before an update."""
        from ..runtime_storage import TUNING, SHARDS
        if value is None:return
        prior=db.execute("SELECT value FROM settings WHERE key='runtime-storage'").fetchone()
        if not prior:return
        previous=json.loads(prior[0])
        # Queue tuning only affects new jobs. Existing roots and writer limits are frozen.
        def layout(settings):
            return {key:item for key,item in settings.items() if key not in TUNING}
        expected=layout(value)
        # An initial opt-in affects new tasks only. Existing runs retain their frozen paths.
        if 'shared_traces' not in previous:expected.pop('shared_traces',None)
        for key in SHARDS.values():
            if key not in previous:expected.pop(key,None)
        if 'shared_traces_roots' in value and 'shared_traces_roots' not in previous and 'shared_traces' not in value and 'shared_traces' in previous:
            expected['shared_traces']=previous['shared_traces']
        if layout(previous)!=expected:
            raise ValueError('storage layout changed; migrate the workspace explicitly')
        return previous

    def configure_storage(self,value):
        from ..runtime_storage import validate_storage
        if value is None:return
        value=validate_storage(value or {})
        with self.db(write=True) as db:
            previous=self.check_storage_layout(db,value)
            if previous is not None and previous!=value:
                db.execute("UPDATE settings SET value=? WHERE key='runtime-storage'",(encode(value),))
            if previous is None and value:
                db.execute("INSERT INTO settings(key,value) VALUES('runtime-storage',?)",(encode(value),))

    def initialize(self,*,recover=True):
        self.root.mkdir(parents=True,exist_ok=True)
        with self.db(write=True) as db:
            version=db.execute('PRAGMA user_version').fetchone()[0]
            # The v11 pilot only added optional replay history. Keep it readable in place.
            if version>SCHEMA_VERSION and version!=11:raise ValueError('unsupported service schema')
            if version==0:
                for statement in TABLES:db.execute(statement)
                db.execute('PRAGMA user_version=1')
            if version<2:
                db.execute('CREATE TABLE result_archives(job_id TEXT PRIMARY KEY REFERENCES jobs(id),state TEXT NOT NULL,object_key TEXT,manifest TEXT,finished_bytes INTEGER NOT NULL DEFAULT 0,total_bytes INTEGER NOT NULL DEFAULT 0,error_code TEXT,updated REAL NOT NULL)')
                db.execute('PRAGMA user_version=2')
            if version<3:
                db.execute('CREATE TABLE IF NOT EXISTS assistant_conversations(id TEXT PRIMARY KEY,owner TEXT NOT NULL REFERENCES users(id),title TEXT NOT NULL,snapshot TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1,pinned INTEGER NOT NULL DEFAULT 0,archived INTEGER NOT NULL DEFAULT 0,updated REAL NOT NULL)')
                db.execute('CREATE INDEX IF NOT EXISTS assistant_conversations_owner ON assistant_conversations(owner,archived,pinned,updated)')
                db.execute('PRAGMA user_version=3')
            if version<4:
                # Backups/legacy upgrades may already contain the column while
                # their version marker still precedes this migration.
                columns={row['name'] for row in db.execute('PRAGMA table_info(jobs)')}
                if 'scheduled_at' not in columns:
                    db.execute('ALTER TABLE jobs ADD COLUMN scheduled_at REAL')
                db.execute('PRAGMA user_version=4')
            if version<5:
                columns={row['name'] for row in db.execute('PRAGMA table_info(jobs)')}
                if 'control_revision' not in columns:
                    db.execute('ALTER TABLE jobs ADD COLUMN control_revision INTEGER NOT NULL DEFAULT 1')
                db.execute('CREATE TABLE IF NOT EXISTS job_intents(message_id TEXT PRIMARY KEY,job_id TEXT NOT NULL '
                    'REFERENCES jobs(id) ON DELETE CASCADE,revision INTEGER NOT NULL,action TEXT NOT NULL,'
                    'delivered INTEGER NOT NULL DEFAULT 0,last_attempt REAL NOT NULL DEFAULT 0,created REAL NOT NULL,UNIQUE(job_id,revision,action))')
                db.execute('CREATE INDEX IF NOT EXISTS job_intents_pending ON job_intents(action,delivered,last_attempt,created,message_id)')
                from .job_intents import enqueue
                for row in db.execute("SELECT id,control_revision,status,cancel_requested FROM jobs WHERE "
                        "status IN ('accepted','queued','ready') OR cancel_requested=1").fetchall():
                    if row['cancel_requested']:enqueue(db,row['id'],row['control_revision'],'cancel')
                    elif row['status'] in ('accepted','queued','ready'):enqueue(db,row['id'],row['control_revision'],'start')
                db.execute('PRAGMA user_version=5')
            for statement in WRITE_INDEXES:db.execute(statement)
            from .upload_session_storage import initialize as initialize_upload_receipts
            initialize_upload_receipts(db)
            from .report_index import initialize as initialize_report_indexes
            initialize_report_indexes(db)
            from .report_issues import initialize as initialize_report_issues
            initialize_report_issues(db)
            db.execute('CREATE TABLE IF NOT EXISTS artifact_file_stamps('
                       'artifact_id TEXT PRIMARY KEY REFERENCES artifacts(id) ON DELETE CASCADE,'
                       'path TEXT NOT NULL,sha256 TEXT NOT NULL,size INTEGER NOT NULL,mtime_ns INTEGER NOT NULL)')
            db.execute("""CREATE TABLE IF NOT EXISTS analysis_requests(
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
                creator TEXT NOT NULL REFERENCES users(id), creator_revision INTEGER NOT NULL,
                request_key TEXT NOT NULL, request_digest TEXT NOT NULL, parameters TEXT NOT NULL,
                job_id TEXT, error_stage TEXT, error_code TEXT,
                UNIQUE(creator, request_key))""")
            db.execute("""CREATE INDEX IF NOT EXISTS pending_analysis_requests ON analysis_requests(id)
                WHERE job_id IS NULL AND error_code IS NULL""")
            if version<6:db.execute('PRAGMA user_version=6')
            from .version_trace_receipts import initialize as initialize_version_trace_receipts
            initialize_version_trace_receipts(db)
            if version<7:db.execute('PRAGMA user_version=7')
            if version<8:
                from .input_capacity import initialize as initialize_input_capacity
                initialize_input_capacity(db,self.root)
                db.execute('PRAGMA user_version=8')
            if version<9:
                from .dataset_views import manifest_summary,save_manifest_summary
                db.execute('CREATE TABLE dataset_manifest_summaries(dataset_id TEXT PRIMARY KEY '
                           'REFERENCES datasets(id) ON DELETE CASCADE,summary TEXT NOT NULL)')
                for row in db.execute("SELECT id,manifest FROM datasets WHERE manifest IS NOT NULL ORDER BY id"):
                    save_manifest_summary(db,row['id'],manifest_summary(json.loads(row['manifest'] or '{}')))
                db.execute('PRAGMA user_version=9')
            if version<10:
                db.execute('CREATE TABLE IF NOT EXISTS personal_skills(id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(id), name TEXT NOT NULL, body TEXT NOT NULL, version INTEGER NOT NULL)')
                db.execute('CREATE INDEX IF NOT EXISTS personal_skills_owner ON personal_skills(owner,name)')
                db.execute('CREATE TABLE IF NOT EXISTS inquiry_methods(id TEXT PRIMARY KEY, owner TEXT NOT NULL REFERENCES users(id), job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE, snapshot TEXT NOT NULL)')
                db.execute('PRAGMA user_version=10')
        from .input_capacity import recover_stopped_writers
        if recover:recover_stopped_writers(self)
        return self

    @contextmanager
    def db(self,write=False,*,cancelled=None,write_wait_seconds=None):
        db=(sqlite3.connect(str(self.path),timeout=10) if write else
            sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=10))
        db.row_factory=sqlite3.Row
        from .input_capacity import functions as capacity_functions
        capacity_functions(db)
        started=None
        try:
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA busy_timeout=10000')
            if write:_acquire_write(db,cancelled,write_wait_seconds)
            started=time.monotonic()
            yield db
            if write:db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            if write and started is not None and time.monotonic()-started>=1:
                LOG.warning('stage=service_write status=long_transaction path=%s elapsed_seconds=%.3f '
                            'pid=%s thread=%s caller=%s',self.path,
                            time.monotonic()-started,os.getpid(),threading.get_ident(),traceback.extract_stack(limit=4)[:-1])
            db.close()

    def project_dir(self,project_id,*,db=None):
        # IDs are resolved through metadata before callers obtain a directory.
        with nullcontext(db) if db is not None else self.db() as db:
            if not db.execute('SELECT 1 FROM projects WHERE id=?',(project_id,)).fetchone():
                raise ValueError('unknown project')
        root=self.root/'projects'/project_id
        root.mkdir(parents=True,exist_ok=True)
        return root
