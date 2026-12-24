"""Persist online views before serving even while the service writer is busy."""
from contextlib import closing
import logging
import sqlite3
from threading import Event, Lock
import time

import anyio

from .storage import audit, is_write_admission_timeout

LOG = logging.getLogger(__name__)


class ReportAudit:
    def __init__(self, store):
        self.store = store
        self.path = store.root / 'report-audit.sqlite'
        self._writer = None
        self._lock = Lock()
        self.pending = Event()
        if self.path.exists():
            self.pending.set()

    def record(self, actor, artifact, project):
        created = time.time()
        if not self.pending.is_set():
            try:
                with self.store.db(write=True, write_wait_seconds=0) as db:
                    audit(db, actor, 'artifact.online', artifact, project)
                return
            except sqlite3.OperationalError as error:
                if not is_write_admission_timeout(error):
                    raise

        # Keep the WAL open across a burst. Closing the last connection after
        # each request would checkpoint and remove it on the response path.
        with self._lock:
            if self._writer is None:
                writer = sqlite3.connect(str(self.path), check_same_thread=False, isolation_level=None)
                try:
                    writer.execute('PRAGMA journal_mode=WAL')
                    writer.execute('PRAGMA synchronous=FULL')
                    writer.execute('''CREATE TABLE IF NOT EXISTS pending(
                        id INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT DEFAULT (hex(randomblob(16))),
                        actor TEXT, artifact TEXT, project TEXT, created REAL)''')
                except sqlite3.Error:
                    writer.close()
                    raise
                self._writer = writer
            self._writer.execute('INSERT INTO pending(actor,artifact,project,created) VALUES(?,?,?,?)',
                                 (actor, artifact, project, created))
            self.pending.set()

    def close(self):
        with self._lock:
            if self._writer is not None:
                self._writer.close()
                self._writer = None

    def flush(self, *, wait=True):
        if not self.pending.is_set():
            return
        with closing(sqlite3.connect(str(self.path))) as queue:
            while True:
                # Serialize consumers with the existing service writer. Never
                # hold a queue transaction while waiting for the service DB.
                with self.store.db(write=True, write_wait_seconds=None if wait else 0) as db:
                    rows = queue.execute('SELECT id,token,actor,artifact,project,created '
                                         'FROM pending ORDER BY id LIMIT 256').fetchall()
                    if not rows:
                        break
                    # A restart after commit but before DELETE replays the same
                    # prefix. The receipt and audit rows commit together.
                    last = db.execute("SELECT json_extract(value,'$') FROM settings WHERE key='report-audit-receipt'").fetchone()
                    start = next((i+1 for i,row in enumerate(rows) if last and row[1]==last[0]), 0)
                    db.executemany("INSERT INTO audit(actor,object_id,project_id,created,action,details) "
                                   "VALUES(?,?,?,?,'artifact.online','{}')", (row[2:] for row in rows[start:]))
                    db.execute("INSERT OR REPLACE INTO settings VALUES('report-audit-receipt',json_quote(?))", (rows[-1][1],))
                with queue:
                    queue.execute('DELETE FROM pending WHERE id<=?', (rows[-1][0],))
                if len(rows)<256:
                    break
            with self._lock:
                if not queue.execute('SELECT 1 FROM pending LIMIT 1').fetchone():
                    self.pending.clear()

    async def run(self):
        while True:
            if self.pending.is_set():
                try:
                    await anyio.to_thread.run_sync(lambda: self.flush(wait=False))
                except sqlite3.Error as error:
                    self.pending.set()
                    if not is_write_admission_timeout(error):
                        LOG.exception('stage=report_audit status=delivery_pending')
            await anyio.sleep(1)
