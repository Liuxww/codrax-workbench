"""Small metadata catalog; bulk facts remain stage artifacts."""
import json
import hashlib
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from time import time,monotonic,sleep
from . import problem_identity


SCHEMA='''
CREATE TABLE IF NOT EXISTS run(run_id TEXT PRIMARY KEY,status TEXT,created REAL,updated REAL,config TEXT,input_manifest TEXT);
CREATE TABLE IF NOT EXISTS stage(run_id TEXT,stage TEXT,status TEXT,artifact TEXT,error TEXT,elapsed_ms REAL,updated REAL,PRIMARY KEY(run_id,stage));
CREATE TABLE IF NOT EXISTS event(id INTEGER PRIMARY KEY AUTOINCREMENT,run_id TEXT,stage TEXT,status TEXT,payload TEXT,created REAL);
CREATE TABLE IF NOT EXISTS finding_history(run_id TEXT,group_id TEXT,mechanism TEXT,function TEXT,status TEXT,impact REAL,payload TEXT,created REAL,
    PRIMARY KEY(run_id,group_id));
CREATE TABLE IF NOT EXISTS investigation_plan(plan_key TEXT,revision INTEGER,request_id TEXT UNIQUE,payload TEXT,created REAL,
 PRIMARY KEY(plan_key,revision));
CREATE TABLE IF NOT EXISTS investigation_result(action_id TEXT PRIMARY KEY,plan_key TEXT,revision INTEGER,payload TEXT,created REAL);
'''

LOCK_WAIT_SECONDS=30


def is_database_contention(error):
    """Recognize SQLite BUSY/LOCKED, including Python 3.8–3.10 errors."""
    if not isinstance(error,sqlite3.OperationalError):return False
    code=getattr(error,'sqlite_errorcode',None)
    return ((code & 255) in (5,6) if isinstance(code,int) else
            any(reason in str(error).lower() for reason in ('locked','busy')))


def _acquire_transaction(connection):
    """Retry acquisition only; never replay a yielded transaction body."""
    deadline=monotonic()+LOCK_WAIT_SECONDS
    for operation in (lambda:connection.execute('BEGIN IMMEDIATE'),):
        while True:
            remaining=max(0,deadline-monotonic())
            # A short SQLite wait keeps the application deadline bounded even
            # when the driver waits; immediate BUSY/LOCKED returns also retry.
            connection.execute('PRAGMA busy_timeout='+str(int(min(.1,remaining)*1000)))
            try:
                operation()
                break
            except sqlite3.OperationalError as exc:
                if not is_database_contention(exc) or monotonic()>=deadline:raise
                connection.rollback()
                sleep(min(.02,max(0,deadline-monotonic())))
    connection.execute('PRAGMA busy_timeout=30000')


class Catalog:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        # Public reads may be the first operation (for example a fresh
        # investigation plan). Prepare the schema before opening read-only
        # connections; initialized catalogs only check their version marker.
        self.initialize()
    def initialize(self,extra_schema=''):
        """Migrate once, outside ordinary metadata transactions and reads."""
        required={'catalog/1'}
        if extra_schema:required.add('extra/'+hashlib.sha256(extra_schema.encode('utf-8')).hexdigest())
        if self.path.is_file():
            with self.db(write=False) as db:
                marker=db.execute("SELECT 1 FROM sqlite_master WHERE name='catalog_initialized'").fetchone()
                ready={row[0] for row in db.execute('SELECT version FROM catalog_initialized')} if marker else set()
            if required<=ready:return
        connection=sqlite3.connect(str(self.path),timeout=30)
        try:
            deadline=monotonic()+LOCK_WAIT_SECONDS
            # executescript commits a pending Python transaction first. Put
            # BEGIN inside the script, after the journal-mode configuration,
            # so all DDL, migrations and version markers commit together.
            for operation in (
                lambda:connection.execute('PRAGMA journal_mode=WAL'),
                lambda:connection.executescript('BEGIN IMMEDIATE;\n'+SCHEMA+problem_identity.SCHEMA+extra_schema),
            ):
                while True:
                    connection.execute('PRAGMA busy_timeout='+str(int(min(.1,max(0,deadline-monotonic()))*1000)))
                    try:
                        operation()
                        break
                    except sqlite3.OperationalError as exc:
                        # A started migration is never replayed after a body
                        # error. The outer rollback removes all its changes.
                        if connection.in_transaction or not is_database_contention(exc) or monotonic()>=deadline:raise
                        sleep(min(.02,max(0,deadline-monotonic())))
            connection.execute('PRAGMA busy_timeout=30000')
            problem_identity.migrate(connection)
            connection.execute('CREATE TABLE IF NOT EXISTS catalog_initialized(version TEXT PRIMARY KEY)')
            connection.executemany('INSERT OR IGNORE INTO catalog_initialized(version) VALUES(?)',[(version,) for version in required])
            connection.commit()
        except Exception:
            connection.rollback();raise
        finally:connection.close()
    @contextmanager
    def db(self,write=True):
        if write:self.initialize()
        connection=(sqlite3.connect(str(self.path),timeout=30) if write else
                    sqlite3.connect(self.path.resolve().as_uri()+'?mode=ro',uri=True,timeout=30))
        try:
            if write:_acquire_transaction(connection)
            yield connection
            if write:connection.commit()
        except Exception:
            connection.rollback();raise
        finally:connection.close()
    def create(self,run_id,config,manifest):
        now=time()
        with self.db() as db:db.execute('INSERT OR REPLACE INTO run VALUES(?,?,?,?,?,?)',(run_id,'imported',now,now,json.dumps(config),manifest))
    def stage(self,run_id,stage,status,artifact=None,error=None,elapsed_ms=None):
        now=time()
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO stage VALUES(?,?,?,?,?,?,?)',(run_id,stage,status,artifact,error,elapsed_ms,now))
            db.execute('INSERT INTO event(run_id,stage,status,payload,created) VALUES(?,?,?,?,?)',(run_id,stage,status,json.dumps(dict(artifact=artifact,error=error,elapsed_ms=elapsed_ms)),now))
            run_status=(status if stage=='complete' or status in ('failed','cancelled') else 'running')
            db.execute('UPDATE run SET status=?,updated=? WHERE run_id=?',(run_status,now,run_id))
    def stages(self,run_id):
        with self.db(write=False) as db:
            return [dict(stage=r[0],status=r[1],artifact=r[2],error=r[3],elapsed_ms=r[4]) for r in db.execute('SELECT stage,status,artifact,error,elapsed_ms FROM stage WHERE run_id=? ORDER BY updated',(run_id,))]

    def annotate_history(self,run_id,groups,selected_run_ids=None,findings=None):
        selected=list(dict.fromkeys(str(value) for value in (selected_run_ids or []) if str(value).strip()))
        self._migrate_legacy_history()
        with self.db(write=False) as db:
            for group in groups:
                if findings is not None:
                    members=set(group.get('members') or [])
                    rows=[row for row in findings if row['observation_id'] in members]
                    def common(key):
                        values={(row.get('scope') or {}).get(key) for row in rows}
                        return next(iter(values)) if len(values)==1 else None
                    definitions={(row.get('metric_definition_id'),row.get('definition_revision')) for row in rows}
                    definition=next(iter(definitions)) if len(definitions)==1 else (None,None)
                    group['history_identity']=dict(platform=common('platform'),application=common('application'),
                        metric_definition=({'id':definition[0],'revision':definition[1]} if all(definition) else None),
                        object=group.get('function') or group.get('cause'),rule_version=group.get('revision'))
                group['history']=problem_identity.match(db,group,selected)
        return groups

    def _migrate_legacy_history(self):
        # Late legacy imports remain weak identities. Check read-only first;
        # ordinary history reads must not acquire a writer for an empty migration.
        with self.db(write=False) as db:
            pending=db.execute('SELECT 1 FROM finding_history h WHERE NOT EXISTS '
                '(SELECT 1 FROM problem_revision r WHERE r.run_id=h.run_id AND r.group_id=h.group_id) LIMIT 1').fetchone()
        if pending:
            with self.db() as db:problem_identity.migrate(db)

    def save_groups(self,run_id,groups):
        now=time()
        with self.db() as db:
            problem_identity.save(db,run_id,groups)
            db.executemany('INSERT OR IGNORE INTO finding_history VALUES(?,?,?,?,?,?,?,?)',[
                (run_id,g['id'],g['mechanism'],g.get('function'),g['status'],float(g.get('affected_metric_count',0)),json.dumps(g),now)
                for g in groups])
            for group in groups:
                for candidate in (group.get('history') or {}).get('candidates') or []:
                    previous=candidate['revision_id']
                    request_id=problem_identity.stable_id('history-recheck',[run_id,group['problem_revision_id'],previous])
                    # Identity retrieval is not a mechanism validation. Persist
                    # the attempted comparison without promoting its judgment.
                    problem_identity.review(db,request_id,group['problem_revision_id'],run_id,
                        dict(previous_revision_id=previous,match_version=problem_identity.VERSION,
                             identity=group.get('history_identity') or {}),
                        'insufficient',dict(previous_revision_id=previous,match_status=candidate['status'],
                                            result_revision_id=group['problem_revision_id']))

    def review_problem(self,request_id,revision_id,dataset_id,context,status,payload):
        with self.db() as db:return problem_identity.review(db,request_id,revision_id,dataset_id,context,status,payload)

    def selected_problem_revisions(self,selected_run_ids):
        """No selection means no historical query, including absent current groups."""
        return self.selected_problem_revision_snapshot(selected_run_ids)['revisions']

    def selected_problem_revision_snapshot(self,selected_run_ids):
        """Read selected revisions and their directory provenance in one snapshot.

        Records below are storage observations; completeness is decided by C++.
        A missing run is distinct from a present run with an empty directory.
        """
        from .contracts import stable_id
        selected=list(dict.fromkeys(selected_run_ids or []))
        catalog_id=stable_id('history-catalog',str(self.path.resolve()))
        if not selected:return dict(schema='history-revision-catalog/1',
            catalog_id=catalog_id,selected_runs=[],revisions=[],runs=[])
        self._migrate_legacy_history()  # Existing explicit migration, before the read transaction.
        with self.db(write=False) as db:
            db.execute('BEGIN')  # sqlite SELECT alone does not retain one read snapshot.
            rows=db.execute('SELECT r.revision_id,r.problem_id,r.run_id,r.signature,r.payload,r.created '
                'FROM problem_revision r WHERE r.run_id IN ('+','.join('?' for _ in selected)+') '
                'AND NOT EXISTS (SELECT 1 FROM problem_revision n WHERE n.run_id=r.run_id AND n.group_id=r.group_id '
                'AND (n.created>r.created OR (n.created=r.created AND n.rowid>r.rowid))) '
                'ORDER BY r.run_id,r.group_id',selected).fetchall()
            revisions=[dict(revision_id=r[0],problem_id=r[1],run_id=r[2],signature=json.loads(r[3]),
                            group=json.loads(r[4])) for r in rows]
            marks=','.join('?' for _ in selected)
            runs={r[0]:dict(status=r[1],updated=r[2]) for r in db.execute(
                'SELECT run_id,status,updated FROM run WHERE run_id IN ('+marks+')',selected)}
            stages={(r[0],r[1]):dict(status=r[2],artifact=r[3],updated=r[4]) for r in db.execute(
                "SELECT run_id,stage,status,artifact,updated FROM stage WHERE stage IN ('analyze','complete') "
                'AND run_id IN ('+marks+')',selected)}
            by_run={run_id:[] for run_id in selected}
            records_by_run={run_id:[] for run_id in selected}
            for row,stored in zip(revisions,rows):
                by_run[row['run_id']].append(row['revision_id'])
                records_by_run[row['run_id']].append(dict(revision_id=stored[0],created=stored[5]))
            records=[dict(run_id=run_id,run_record=runs.get(run_id),
                analysis_stage=stages.get((run_id,'analyze')),
                publication_stage=stages.get((run_id,'complete')),
                revision_ids=by_run[run_id],revision_records=records_by_run[run_id]) for run_id in selected]
            return dict(schema='history-revision-catalog/1',catalog_id=catalog_id,
                selected_runs=selected,revisions=revisions,runs=records)

    def problem_review_receipt(self,request_id):
        with self.db(write=False) as db:
            row=db.execute('SELECT status,payload FROM problem_review WHERE request_id=?',(request_id,)).fetchone()
            return dict(status=row[0],payload=json.loads(row[1]),replayed=True) if row else None

    def record_lineage(self,event_id,kind,parents,children,payload,undo_of=None):
        with self.db() as db:return problem_identity.lineage(db,event_id,kind,parents,children,payload,undo_of)

    def problem_snapshot(self,problem_id):
        """Replay merge aliases and explicit undo without rewriting old revisions."""
        self._migrate_legacy_history()
        with self.db(write=False) as db:
            events=[dict(event_id=r[0],kind=r[1],parents=json.loads(r[2]),children=json.loads(r[3]),undo_of=r[4])
                    for r in db.execute('SELECT event_id,kind,parents,children,undo_of FROM problem_lineage ORDER BY created')]
            undone={event['undo_of'] for event in events if event['kind']=='undo_merge'}
            aliases={parent:event['children'][0] for event in events if event['kind']=='merge' and event['event_id'] not in undone
                     for parent in event['parents']}
            def canonical(pid):
                seen=set()
                while pid in aliases and pid not in seen:seen.add(pid);pid=aliases[pid]
                return pid
            root=canonical(problem_id)
            ids={r[0] for r in db.execute('SELECT problem_id FROM problem') if canonical(r[0])==root}
            revisions=[dict(revision_id=r[0],problem_id=r[1],run_id=r[2],payload=json.loads(r[3]))
                       for r in db.execute('SELECT revision_id,problem_id,run_id,payload FROM problem_revision') if r[1] in ids]
            observations={identity for row in revisions for identity in row['payload'].get('members') or []}
            return dict(problem_id=problem_id,canonical_problem_id=root,aliases=sorted(ids),revisions=revisions,
                        observation_ids=sorted(observations),lineage=[e for e in events if ids&set(e['parents']+e['children'])])

    def investigation_plan(self,key):
        with self.db(write=False) as db:
            row=db.execute('SELECT revision,payload FROM investigation_plan WHERE plan_key=? ORDER BY revision DESC LIMIT 1',(key,)).fetchone()
            return (row[0],json.loads(row[1])) if row else (0,{})

    def publish_investigation(self,key,expected,request_id,payload):
        with self.db() as db:
            prior=db.execute('SELECT plan_key,revision,payload FROM investigation_plan WHERE request_id=?',(request_id,)).fetchone()
            encoded=json.dumps(payload,sort_keys=True)
            if prior:
                if prior[0]!=key or prior[2]!=encoded:raise ValueError('plan idempotency conflict')
                return prior[1],True
            current=db.execute('SELECT COALESCE(MAX(revision),0) FROM investigation_plan WHERE plan_key=?',(key,)).fetchone()[0]
            if current!=expected:return current,False
            db.execute('INSERT INTO investigation_plan VALUES(?,?,?,?,?)',(key,current+1,request_id,encoded,time()))
            return current+1,True

    def record_investigation_result(self,key,revision,action_id,payload):
        with self.db() as db:
            db.execute('INSERT OR IGNORE INTO investigation_result VALUES(?,?,?,?,?)',
                       (action_id,key,revision,json.dumps(payload,sort_keys=True),time()))

    def investigation_result(self,action_id):
        with self.db(write=False) as db:
            row=db.execute('SELECT payload FROM investigation_result WHERE action_id=?',(action_id,)).fetchone()
        return json.loads(row[0]) if row else None
