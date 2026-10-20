"""Durable task records for the opt-in analysis engine, isolated from production."""
from contextlib import contextmanager, nullcontext
import hashlib
import json
from pathlib import Path
import sqlite3
import logging
import os
from threading import Lock, RLock
from weakref import WeakValueDictionary


_DB_LOCKS = WeakValueDictionary()
_DB_LOCKS_GUARD = Lock()


def _database_lock(path):
    # Different application tasks construct separate AnalysisState instances
    # for the same file. Instance locks cannot protect their transactions.
    key = os.path.normcase(str(path.resolve()))
    with _DB_LOCKS_GUARD:
        lock = _DB_LOCKS.get(key)
        if lock is None:
            lock = RLock()
            _DB_LOCKS[key] = lock
        return lock


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def fingerprint(value):
    return hashlib.sha256(encode(value).encode('utf-8')).hexdigest()


class AnalysisState:
    def __init__(self, path, dataset):
        if not str(dataset).strip():
            raise ValueError('dataset identity is required')
        self.path, self.dataset = Path(path), str(dataset)
        self._db_lock = _database_lock(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS graph_cache(dataset TEXT, cache_key TEXT, payload TEXT,
                    PRIMARY KEY(dataset,cache_key));
                CREATE TABLE IF NOT EXISTS frame_ledger(dataset TEXT, frame_key TEXT, scope TEXT,
                    status TEXT, route TEXT, detail TEXT, PRIMARY KEY(dataset,frame_key));
                CREATE TABLE IF NOT EXISTS graph_decisions(dataset TEXT, problem TEXT, evidence TEXT,
                    selection TEXT, PRIMARY KEY(dataset,problem,evidence));
            ''')

    @contextmanager
    def db(self, *, readonly=False):
        # Serialize writers/schema initialization, not read-only cache hits.
        # SQLite still arbitrates actual read/write locks; mode=ro prevents a
        # query path from accidentally modifying the catalog.
        with (nullcontext() if readonly else self._db_lock):
            db = None
            try:
                db = (sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)
                      if readonly else sqlite3.connect(str(self.path),timeout=30))
                with db:
                    yield db
            except sqlite3.OperationalError as exc:
                logging.getLogger('perfsage.pipeline').error(
                    'stage=analysis_state status=failed database=%s dataset=%s pid=%d error=%s '
                    'hint=check_other_processes_using_this_database_and_local_disk_access',
                    self.path.resolve(), self.dataset, os.getpid(), exc)
                raise
            finally:
                if db is not None:
                    db.close()

    def get(self, key):
        return self.get_many([key]).get(key)

    def get_many(self, keys):
        keys=list(dict.fromkeys(keys))
        if not keys: return {}
        found={}
        # Stay below SQLite's common bound-variable limit.
        with self.db(readonly=True) as db:
            for start in range(0,len(keys),800):
                chunk=keys[start:start+800]
                marks=','.join('?' for _ in chunk)
                rows=db.execute('SELECT cache_key,payload FROM graph_cache WHERE dataset=? AND cache_key IN ('+marks+')',
                                [self.dataset]+chunk).fetchall()
                found.update((key,json.loads(payload)) for key,payload in rows)
        return found

    def put(self, key, value):
        self.put_many({key:value})

    def put_many(self, values):
        if not values: return
        rows=[(self.dataset,key,encode(value)) for key,value in values.items()]
        with self.db() as db:
            db.executemany('INSERT OR REPLACE INTO graph_cache VALUES(?,?,?)',rows)

    def register_frames(self, entries):
        """Exact catalog only: no implicit additions/removals within a dataset run."""
        keys = [r['frame_key'] for r in entries]
        if any(not isinstance(k, str) or not k.strip() for k in keys) or len(keys) != len(set(keys)):
            raise ValueError('catalog frame identities must be nonempty and unique')
        with self.db() as db:
            old = dict(db.execute('SELECT frame_key,scope FROM frame_ledger WHERE dataset=?', (self.dataset,)))
            if old and set(old) != set(keys):
                raise ValueError('catalog changed: use a new dataset identity; do not silently drop frames')
            for row in entries:
                scope = encode(row['scope'])
                if row['frame_key'] in old and old[row['frame_key']] != scope:
                    raise ValueError('catalog scope changed: use a new dataset identity')
                db.execute('INSERT OR IGNORE INTO frame_ledger VALUES(?,?,?,?,?,?)',
                    (self.dataset, row['frame_key'], scope, 'pending', 'deterministic_check', '{}'))

    def mark_frame(self, key, status, route, detail=None):
        if status not in {'pending', 'explained', 'phenomenon', 'failed'}:
            raise ValueError('invalid frame processing status')
        if route not in {'deterministic_check', 'trace_facts', 'codrax'}:
            raise ValueError('invalid frame route')
        with self.db() as db:
            result = db.execute('UPDATE frame_ledger SET status=?,route=?,detail=? WHERE dataset=? AND frame_key=?',
                (status, route, encode(detail or {}), self.dataset, key))
            if result.rowcount != 1:
                raise ValueError('frame is not registered in the target catalog')

    def coverage(self):
        with self.db(readonly=True) as db:
            rows = db.execute('SELECT frame_key,status,route,detail FROM frame_ledger WHERE dataset=? ORDER BY frame_key',
                              (self.dataset,)).fetchall()
        counts = {s: sum(r[1] == s for r in rows) for s in ('pending', 'explained', 'phenomenon', 'failed')}
        return dict(total=len(rows), planned=len(rows), counts=counts,
            frames=[dict(frame_key=r[0], status=r[1], route=r[2], detail=json.loads(r[3])) for r in rows])

    def decisions(self, problem):
        with self.db(readonly=True) as db:
            return dict(db.execute('SELECT evidence,selection FROM graph_decisions WHERE dataset=? AND problem=?',
                                   (self.dataset, problem)))

    def reserve_decision(self, problem, evidence, limit=2):
        # Reserve before network I/O. An interrupted call must not be repeated forever.
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = list(db.execute('SELECT evidence FROM graph_decisions WHERE dataset=? AND problem=?',
                                   (self.dataset, problem)))
            if len(rows) >= limit or evidence in {r[0] for r in rows}:
                return False
            db.execute('INSERT INTO graph_decisions VALUES(?,?,?,?)', (self.dataset, problem, evidence, ''))
        return True

    def save_decision(self, problem, evidence, selection):
        with self.db() as db:
            db.execute('UPDATE graph_decisions SET selection=? WHERE dataset=? AND problem=? AND evidence=?',
                       (selection, self.dataset, problem, evidence))
