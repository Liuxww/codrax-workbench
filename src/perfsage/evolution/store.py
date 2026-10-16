"""Persistent source inventory, at-most-once research budget and release records."""
from contextlib import contextmanager
from pathlib import Path
import sqlite3
import time
import json
import hashlib


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()


class EvolutionStore:
    def __init__(self,root,*,readonly=False):
        self.root=Path(root).resolve();self.readonly=readonly
        if not readonly:self.root.mkdir(parents=True,exist_ok=True)
        self.path=self.root/'evolution.sqlite'
        if readonly:
            if not self.path.is_file():raise ValueError('evolution catalog unavailable')
            return
        with self.db(write=True) as db:
            db.execute('CREATE TABLE IF NOT EXISTS files(repo TEXT,path TEXT,revision TEXT,blob TEXT,inventory TEXT,PRIMARY KEY(repo,path))')
            db.execute('CREATE TABLE IF NOT EXISTS research(id TEXT PRIMARY KEY,day TEXT,reserved INTEGER,status TEXT,payload TEXT)')
            db.execute('CREATE INDEX IF NOT EXISTS research_day ON research(day)')
            db.execute('CREATE TABLE IF NOT EXISTS releases(id TEXT PRIMARY KEY,candidate TEXT,artifacts TEXT,evaluation TEXT,actor TEXT,created REAL)')
            db.execute('CREATE TABLE IF NOT EXISTS pending(id TEXT PRIMARY KEY,payload TEXT,status TEXT,next_at REAL)')
            db.execute('CREATE TABLE IF NOT EXISTS candidates(id TEXT PRIMARY KEY,mechanism TEXT,status TEXT,payload TEXT,review TEXT,created REAL)')
            db.execute('CREATE TABLE IF NOT EXISTS implementation_tasks(id TEXT PRIMARY KEY,payload TEXT,created REAL)')

    @contextmanager
    def db(self,write=False):
        if write and self.readonly:raise ValueError('read-only evolution catalog')
        connection=sqlite3.connect(self.path.as_uri()+'?mode=ro',uri=True,timeout=30) if self.readonly else sqlite3.connect(str(self.path),timeout=30)
        connection.row_factory=sqlite3.Row
        try:
            connection.execute('BEGIN IMMEDIATE' if write else 'BEGIN');yield connection;connection.commit()
        except BaseException:connection.rollback();raise
        finally:connection.close()

    def known(self,repo):
        with self.db() as db:return {row['path']:dict(row) for row in db.execute('SELECT * FROM files WHERE repo=?',(repo,))}

    def record_source(self,repo,path,revision,blob,inventory):
        with self.db(write=True) as db:db.execute('INSERT INTO files VALUES(?,?,?,?,?) ON CONFLICT(repo,path) DO UPDATE SET '
            'revision=excluded.revision,blob=excluded.blob,inventory=excluded.inventory',
            (repo,path,revision,blob,json.dumps(inventory,ensure_ascii=False)))

    def reserve(self,identity,tokens,*,daily_tokens,daily_calls,now=None):
        if type(tokens) is not int or tokens<1:raise ValueError('positive request reservation required')
        if any(value is not None and (type(value) is not int or value<1) for value in (daily_tokens,daily_calls)):
            raise ValueError('daily research budgets must be positive integers or null (unlimited)')
        day=time.strftime('%Y-%m-%d',time.gmtime(time.time() if now is None else now))
        with self.db(write=True) as db:
            if db.execute('SELECT 1 FROM research WHERE id=?',(identity,)).fetchone():return False
            if db.execute("SELECT 1 FROM research WHERE day=? AND status='budget_overrun'",(day,)).fetchone():return False
            used=db.execute('SELECT COUNT(*) AS calls,COALESCE(SUM(reserved),0) AS tokens FROM research WHERE day=?',(day,)).fetchone()
            if daily_calls is not None and used['calls']>=daily_calls:return False
            if daily_tokens is not None and used['tokens']+tokens>daily_tokens:return False
            db.execute("INSERT INTO research VALUES(?,?,?,'reserved',NULL)",(identity,day,tokens))
        return True

    def research_status(self,identity):
        with self.db() as db:
            row=db.execute('SELECT status FROM research WHERE id=?',(identity,)).fetchone()
        return row['status'] if row else None

    def enqueue(self,change):
        with self.db(write=True) as db:db.execute("INSERT INTO pending VALUES(?,?,'pending',0) ON CONFLICT(id) DO NOTHING",
            (digest(change),json.dumps(change,ensure_ascii=False)))

    def pending(self,limit=8):
        with self.db() as db:return [dict(row) for row in db.execute(
            "SELECT id,payload FROM pending WHERE status='pending' AND next_at<=? ORDER BY next_at,id LIMIT ?",(time.time(),limit))]

    def queue_outcome(self,identity,status,*,retry=False):
        with self.db(write=True) as db:db.execute('UPDATE pending SET status=?,next_at=? WHERE id=?',
            ('pending' if retry else status,time.time()+3600 if retry else 0,identity))

    def finish(self,identity,status,payload):
        # Failed/unknown calls keep their reservation; no implicit retry/refund.
        with self.db(write=True) as db:
            changed=db.execute("UPDATE research SET status=?,payload=? WHERE id=? AND status='reserved'",
                (status,json.dumps(payload,ensure_ascii=False),identity)).rowcount
            if changed!=1:raise ValueError('research outcome already recorded')

    def save_candidate(self,proposal,review):
        identity=digest(proposal)
        with self.db(write=True) as db:
            db.execute('INSERT INTO candidates VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET '
                'status=excluded.status,review=excluded.review',
                (identity,proposal['mechanism_id'],review['status'],json.dumps(proposal,ensure_ascii=False),
                 json.dumps(review,ensure_ascii=False),time.time()))
        return identity

    def candidate_summaries(self):
        with self.db() as db:return [dict(row) for row in db.execute(
            'SELECT id,mechanism,status,review,created FROM candidates ORDER BY mechanism,id')]

    def candidate(self,identity):
        with self.db() as db:
            row=db.execute('SELECT * FROM candidates WHERE id=?',(identity,)).fetchone()
        if row is None:raise ValueError('unknown candidate')
        return dict(row)

    def save_implementation_task(self,task):
        identity=digest(task)
        with self.db(write=True) as db:db.execute('INSERT INTO implementation_tasks VALUES(?,?,?) ON CONFLICT(id) DO NOTHING',
            (identity,json.dumps(task,ensure_ascii=False),time.time()))
        return identity

    def implementation_task(self,identity):
        with self.db() as db:row=db.execute('SELECT payload FROM implementation_tasks WHERE id=?',(identity,)).fetchone()
        if row is None:raise ValueError('unknown implementation task')
        return json.loads(row[0])

    def pending_export(self,limit=24):
        # Include delayed items, so model budgets do not block manual research.
        with self.db() as db:return [dict(row) for row in db.execute(
            "SELECT id,payload FROM pending WHERE status='pending' ORDER BY next_at,id LIMIT ?",(limit,))]

    def publish(self,candidate,artifacts,evaluation,actor):
        if not actor or evaluation.get('candidate_digest')!=digest(candidate) or evaluation.get('status')!='passed':
            raise ValueError('approval is not bound to an accepted candidate')
        if not evaluation.get('independent_corpus') or not evaluation.get('counterexample_tests'):
            raise ValueError('independent and counterexample verification required')
        if evaluation.get('artifact_digests')!=artifacts:raise ValueError('evaluated artifacts differ')
        identity=digest(dict(candidate=digest(candidate),artifacts=artifacts,evaluation=digest(evaluation)))
        with self.db(write=True) as db:
            db.execute('INSERT INTO releases VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING',
                (identity,digest(candidate),json.dumps(artifacts,sort_keys=True),json.dumps(evaluation,sort_keys=True),actor,time.time()))
        # This is an approval record, not a write into a running analysis process.
        return identity
