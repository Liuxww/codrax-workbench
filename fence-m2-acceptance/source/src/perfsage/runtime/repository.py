"""One commit authority for tasks, fenced work units, grants and workflow intents."""
from dataclasses import asdict
import json
import math
import time

from .contracts import (CommitRef,ObjectRef,TaskRecord,WorkLease,WorkUnit,
                        content_digest,encode)


class Conflict(RuntimeError):pass
class StaleLease(Conflict):pass
class ModelCircuitOpen(ValueError):pass


SCHEMA=(
    'CREATE TABLE IF NOT EXISTS runtime_unit_timing(unit_id TEXT PRIMARY KEY,started_at DOUBLE PRECISION,'
    'finished_at DOUBLE PRECISION,stage TEXT NOT NULL)',
    'CREATE INDEX IF NOT EXISTS runtime_unit_timing_finish ON runtime_unit_timing(finished_at)',
    'CREATE TABLE IF NOT EXISTS runtime_node_heartbeat(node_id TEXT PRIMARY KEY,last_seen DOUBLE PRECISION NOT NULL,metrics TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS runtime_task(task_id TEXT PRIMARY KEY,request_key TEXT UNIQUE NOT NULL,'
    'request_ref TEXT NOT NULL,revision BIGINT NOT NULL,request_revision BIGINT NOT NULL,status TEXT NOT NULL,'
    'cancel_revision BIGINT,published_commit_ref TEXT,plan_digest TEXT)',
    'CREATE TABLE IF NOT EXISTS runtime_unit(unit_id TEXT PRIMARY KEY,task_id TEXT NOT NULL REFERENCES runtime_task(task_id),'
    'descriptor TEXT NOT NULL,descriptor_digest TEXT NOT NULL,status TEXT NOT NULL,owner_id TEXT,node_id TEXT,'
    'fence_epoch BIGINT NOT NULL DEFAULT 0,expires_at DOUBLE PRECISION,grant_ref TEXT)',
    'CREATE INDEX IF NOT EXISTS runtime_unit_task ON runtime_unit(task_id,status)',
    'CREATE TABLE IF NOT EXISTS runtime_unit_schedule(unit_id TEXT PRIMARY KEY REFERENCES runtime_unit(unit_id),'
    'task_id TEXT NOT NULL,semantic_ordinal BIGINT NOT NULL)',
    'CREATE INDEX IF NOT EXISTS runtime_schedule_order ON runtime_unit_schedule(task_id,semantic_ordinal,unit_id)',
    'CREATE TABLE IF NOT EXISTS runtime_dependency(unit_id TEXT NOT NULL REFERENCES runtime_unit(unit_id),'
    'dependency_id TEXT NOT NULL REFERENCES runtime_unit(unit_id),PRIMARY KEY(unit_id,dependency_id))',
    'CREATE TABLE IF NOT EXISTS runtime_node(node_id TEXT PRIMARY KEY,workers BIGINT NOT NULL,'
    'memory_bytes BIGINT NOT NULL,storage_bytes BIGINT NOT NULL,state TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS runtime_quota(access_domain TEXT PRIMARY KEY,workers BIGINT NOT NULL,'
    'memory_bytes BIGINT NOT NULL,storage_bytes BIGINT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS runtime_grant(grant_ref TEXT PRIMARY KEY,unit_id TEXT NOT NULL,node_id TEXT NOT NULL,'
    'owner_id TEXT NOT NULL,fence_epoch BIGINT NOT NULL,access_domain TEXT NOT NULL,workers BIGINT NOT NULL,memory_bytes BIGINT NOT NULL,'
    'storage_bytes BIGINT NOT NULL,state TEXT NOT NULL)',
    'CREATE INDEX IF NOT EXISTS runtime_grant_node ON runtime_grant(node_id,state)',
    'CREATE INDEX IF NOT EXISTS runtime_grant_quota ON runtime_grant(state,access_domain)',
    'CREATE TABLE IF NOT EXISTS runtime_commit(commit_id TEXT PRIMARY KEY,unit_id TEXT UNIQUE NOT NULL,'
    'content_digest TEXT NOT NULL,artifacts TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS runtime_outbox(message_id TEXT PRIMARY KEY,task_id TEXT NOT NULL,'
    'revision BIGINT NOT NULL,action TEXT NOT NULL,payload TEXT NOT NULL,delivered BIGINT NOT NULL DEFAULT 0)',
    'CREATE INDEX IF NOT EXISTS runtime_outbox_pending ON runtime_outbox(delivered,task_id,revision,message_id)',
    'CREATE TABLE IF NOT EXISTS runtime_population(task_id TEXT NOT NULL REFERENCES runtime_task(task_id),'
    'request_revision BIGINT NOT NULL,source_digest TEXT NOT NULL,ref TEXT NOT NULL,PRIMARY KEY(task_id,request_revision))',
    'CREATE TABLE IF NOT EXISTS runtime_investigation_plan(task_id TEXT NOT NULL REFERENCES runtime_task(task_id),'
    'request_revision BIGINT NOT NULL,population_ref TEXT NOT NULL,policy_digest TEXT NOT NULL,ref TEXT NOT NULL,'
    'PRIMARY KEY(task_id,request_revision))',
    'CREATE INDEX IF NOT EXISTS runtime_investigation_plan_ref ON runtime_investigation_plan(ref)',
    'CREATE TABLE IF NOT EXISTS runtime_investigation_item(plan_key TEXT NOT NULL,observation_id TEXT NOT NULL,'
    'source_id TEXT NOT NULL,state TEXT NOT NULL,execution_digest TEXT,unit_id TEXT,owner_id TEXT,fence_epoch BIGINT,'
    'result_ref TEXT,PRIMARY KEY(plan_key,observation_id))',
    'CREATE TABLE IF NOT EXISTS runtime_model_health(profile_key TEXT PRIMARY KEY,'
    'finished BIGINT NOT NULL DEFAULT 0,timeouts BIGINT NOT NULL DEFAULT 0,opened BIGINT NOT NULL DEFAULT 0)',
    'CREATE TABLE IF NOT EXISTS runtime_model_outcome(plan_key TEXT NOT NULL,observation_id TEXT NOT NULL,'
    'profile_key TEXT NOT NULL,outcome TEXT NOT NULL,PRIMARY KEY(plan_key,observation_id))',
    'CREATE TABLE IF NOT EXISTS runtime_investigation_model(plan_key TEXT NOT NULL,observation_id TEXT NOT NULL,'
    'profile_key TEXT NOT NULL,PRIMARY KEY(plan_key,observation_id))',
)


def _task(row):
    if row is None:raise KeyError('unknown task')
    return TaskRecord(row['task_id'],ObjectRef(**json.loads(row['request_ref'])),row['revision'],
        row['request_revision'],row['status'],row['cancel_revision'],row['published_commit_ref'])


def _commit(row):
    return (CommitRef(row['commit_id'],row['unit_id'],row['content_digest'],
        tuple(ObjectRef(**value) for value in json.loads(row['artifacts']))) if row else None)


def _unit(descriptor):
    value=json.loads(descriptor)
    value['input_refs']=tuple(ObjectRef(**ref) for ref in value['input_refs'])
    value['dependencies']=tuple(value['dependencies'])
    if value['budget_slice_ref']:value['budget_slice_ref']=ObjectRef(**value['budget_slice_ref'])
    if value['case_execution']:value['case_execution']=tuple(value['case_execution'])
    return WorkUnit(**value)


class DurableTaskRepository:
    def __init__(self,database,*,clock=time.time):self.database=database;self.clock=clock

    def initialize(self):
        with self.database.transaction(write=True) as db:
            for statement in SCHEMA:db.execute(statement)
            # One-time metadata projection for previously registered plans.
            # Normal scheduler polls never decode the complete plan again.
            rows=db.execute('SELECT u.unit_id,u.task_id,u.descriptor FROM runtime_unit u '
                'LEFT JOIN runtime_unit_schedule s ON s.unit_id=u.unit_id WHERE s.unit_id IS NULL').fetchall()
            for row in rows:
                unit=_unit(row['descriptor'])
                self._schedule(db,unit)
        return self

    def _schedule(self,db,unit):
        db.execute('INSERT INTO runtime_unit_schedule VALUES(?,?,?) ON CONFLICT(unit_id) DO NOTHING',
            (unit.unit_id,unit.task_id,unit.semantic_ordinal))
        if unit.dependencies:
            db.executemany('INSERT INTO runtime_dependency VALUES(?,?) ON CONFLICT(unit_id,dependency_id) DO NOTHING',
                [(unit.unit_id,dependency) for dependency in unit.dependencies])

    def _read_task(self,db,task_id,lock=False):
        return db.execute('SELECT * FROM runtime_task WHERE task_id=?'+
            (self.database.row_lock if lock else ''),(task_id,)).fetchone()

    def _intent(self,db,task,action,payload):
        message='intent-'+content_digest([task.task_id,task.revision,action])
        db.execute('INSERT INTO runtime_outbox(message_id,task_id,revision,action,payload) VALUES(?,?,?,?,?) '
            'ON CONFLICT(message_id) DO NOTHING',(message,task.task_id,task.revision,action,encode(payload)))

    def create_idempotent(self,key,request_ref):
        if not isinstance(key,str) or not key:raise ValueError('idempotency key required')
        task_id='task-'+content_digest([request_ref.access_domain,key])
        scoped_key=encode([request_ref.access_domain,key])
        with self.database.transaction(write=True) as db:
            created=db.execute('INSERT INTO runtime_task(task_id,request_key,request_ref,revision,request_revision,status) '
                'VALUES(?,?,?,1,1,?) ON CONFLICT(request_key) DO NOTHING',
                (task_id,scoped_key,encode(asdict(request_ref)),'accepted')).rowcount
            task=_task(self._read_task(db,task_id,True))
            if task.request_ref!=request_ref:raise Conflict('idempotency key has different input')
            if created:self._intent(db,task,'start',dict(request_ref=asdict(request_ref)))
            return task

    def load(self,task_id):
        with self.database.transaction() as db:return _task(self._read_task(db,task_id))

    def dependency_results(self,unit_id):
        with self.database.transaction() as db:
            row=db.execute('SELECT task_id,descriptor FROM runtime_unit WHERE unit_id=?',(unit_id,)).fetchone()
            if not row:raise KeyError('unknown work unit')
            unit=_unit(row['descriptor'])
            rows=db.execute('SELECT c.* FROM runtime_commit c JOIN runtime_unit u ON u.unit_id=c.unit_id WHERE u.task_id=?',
                            (row['task_id'],)).fetchall()
            commits={row['unit_id']:_commit(row) for row in rows}
            if not set(unit.dependencies)<=set(commits):raise Conflict('dependency commits are incomplete')
            return tuple(commits[identity] for identity in unit.dependencies)

    def request_cancel(self,task_id,expected_revision):
        with self.database.transaction(write=True) as db:
            task=_task(self._read_task(db,task_id,True))
            if task.cancel_revision is not None:return task
            if task.revision!=expected_revision:raise Conflict('task revision changed')
            if task.status in ('completed','failed','cancelled'):return task
            db.execute('UPDATE runtime_task SET revision=revision+1,cancel_revision=revision+1,status=? WHERE task_id=?',
                ('cancelling',task_id))
            task=_task(self._read_task(db,task_id))
            self._intent(db,task,'cancel',dict(cancel_revision=task.cancel_revision))
            return task

    def register_unit(self,unit):
        descriptor=asdict(unit);payload=encode(descriptor);digest=content_digest(descriptor)
        # DAG edges are durable metadata, transported separately by reference.
        # The executable descriptor body still has the original RPC limit.
        body=dict(descriptor,dependencies=())
        if len(encode(body).encode('utf8'))>65536:raise ValueError('work descriptor exceeds 64 KiB')
        if unit.stage!='result-assembly' and len(payload.encode('utf8'))>65536:
            raise ValueError('work descriptor exceeds 64 KiB')
        if len(payload.encode('utf8'))>8*1024*1024:raise ValueError('work dependency metadata exceeds 8 MiB')
        with self.database.transaction(write=True) as db:
            task=_task(self._read_task(db,unit.task_id,True))
            if task.cancel_revision is not None or task.status in ('completed','failed','cancelled') or unit.request_revision!=task.request_revision:
                raise Conflict('work plan no longer current')
            refs=unit.input_refs+((unit.budget_slice_ref,) if unit.budget_slice_ref else ())
            if any(ref.access_domain!=task.request_ref.access_domain for ref in refs):
                raise PermissionError('work input access domain differs from task')
            sealed=self._read_task(db,unit.task_id)['plan_digest']
            existing=db.execute('SELECT descriptor_digest FROM runtime_unit WHERE unit_id=?',(unit.unit_id,)).fetchone()
            if sealed and existing is None:raise Conflict('work plan is sealed')
            for offset in range(0,len(unit.dependencies),512):
                page=unit.dependencies[offset:offset+512]
                rows=db.execute('SELECT u.unit_id,u.task_id,s.semantic_ordinal FROM runtime_unit u '
                    'LEFT JOIN runtime_unit_schedule s ON s.unit_id=u.unit_id WHERE u.unit_id IN ('+
                    ','.join('?' for _ in page)+')',page).fetchall()
                parents={row['unit_id']:row for row in rows}
                for dependency in page:
                    parent=parents.get(dependency)
                    if parent is None or parent['task_id']!=unit.task_id:
                        raise Conflict('dependencies must be registered in the same task')
                    if parent['semantic_ordinal'] is None or parent['semantic_ordinal']>=unit.semantic_ordinal:
                        raise Conflict('dependencies must precede the unit in the frozen plan')
            db.execute('INSERT INTO runtime_unit(unit_id,task_id,descriptor,descriptor_digest,status) '
                'VALUES(?,?,?,?,?) ON CONFLICT(unit_id) DO NOTHING',
                (unit.unit_id,unit.task_id,payload,digest,'ready'))
            current=db.execute('SELECT descriptor_digest FROM runtime_unit WHERE unit_id=?',(unit.unit_id,)).fetchone()
            if current['descriptor_digest']!=digest:raise Conflict('stable unit has different plan')
            self._schedule(db,unit)
        return unit.unit_id

    def seal_plan(self,task_id,request_revision,unit_ids):
        expected=tuple(sorted(unit_ids))
        if not expected or len(set(expected))!=len(expected):raise ValueError('nonempty unique plan required')
        digest=content_digest(expected)
        with self.database.transaction(write=True) as db:
            row=self._read_task(db,task_id,True);task=_task(row)
            if task.cancel_revision is not None or task.request_revision!=request_revision:
                raise Conflict('plan request is no longer current')
            actual=tuple(value['unit_id'] for value in db.execute(
                'SELECT unit_id FROM runtime_unit WHERE task_id=? ORDER BY unit_id',(task_id,)).fetchall())
            if actual!=expected or (row['plan_digest'] and row['plan_digest']!=digest):
                raise Conflict('plan contents changed')
            db.execute('UPDATE runtime_task SET plan_digest=? WHERE task_id=?',(digest,task_id))
        return digest

    def register_node(self,node_id,demand):
        with self.database.transaction(write=True) as db:
            db.execute('INSERT INTO runtime_node(node_id,workers,memory_bytes,storage_bytes,state) VALUES(?,?,?,?,?) '
                'ON CONFLICT(node_id) DO UPDATE SET workers=excluded.workers,memory_bytes=excluded.memory_bytes,'
                'storage_bytes=excluded.storage_bytes',(node_id,demand.workers,demand.memory_bytes,demand.storage_bytes,'healthy'))

    def heartbeat_node(self,node_id,metrics=None):
        raw=encode(metrics or {})
        if len(raw.encode())>4096:raise ValueError('node metrics exceed 4 KiB')
        with self.database.transaction(write=True) as db:
            if not db.execute('SELECT 1 FROM runtime_node WHERE node_id=?',(node_id,)).fetchone():raise KeyError('unknown node')
            db.execute('INSERT INTO runtime_node_heartbeat VALUES(?,?,?) ON CONFLICT(node_id) DO UPDATE '
                'SET last_seen=excluded.last_seen,metrics=excluded.metrics',(node_id,self.clock(),raw))

    def configure_quota(self,access_domain,demand):
        """Deployment supplies '*' for the global limit and project domains as needed."""
        with self.database.transaction(write=True) as db:
            db.execute('INSERT INTO runtime_quota VALUES(?,?,?,?) ON CONFLICT(access_domain) DO UPDATE '
                'SET workers=excluded.workers,memory_bytes=excluded.memory_bytes,storage_bytes=excluded.storage_bytes',
                (access_domain,demand.workers,demand.memory_bytes,demand.storage_bytes))

    def claim(self,unit_id,owner_id,node_id,demand,*,ttl=60):
        if not owner_id or not node_id or not math.isfinite(ttl) or ttl<=0:raise ValueError('lease owner and positive finite TTL required')
        with self.database.transaction(write=True) as db:
            row=db.execute('SELECT task_id FROM runtime_unit WHERE unit_id=?',(unit_id,)).fetchone()
            if not row:raise KeyError('unknown unit')
            task=_task(self._read_task(db,row['task_id'],True))
            if self._read_task(db,task.task_id)['plan_digest'] is None:return None
            unit=db.execute('SELECT * FROM runtime_unit WHERE unit_id=?'+self.database.row_lock,(unit_id,)).fetchone()
            if task.cancel_revision is not None or task.status in ('completed','failed','cancelled') or unit['status']=='committed':return None
            descriptor=json.loads(unit['descriptor'])
            if descriptor['request_revision']!=task.request_revision:return None
            if unit['status']=='leased':
                if unit['expires_at']<=self.clock():
                    db.execute("UPDATE runtime_grant SET state='quarantined' WHERE grant_ref=?",(unit['grant_ref'],))
                    db.execute("UPDATE runtime_unit SET status='recovery_required' WHERE unit_id=?",(unit_id,))
                return None
            if unit['status']=='recovery_required':return None
            if db.execute('SELECT 1 FROM runtime_dependency d LEFT JOIN runtime_commit c ON c.unit_id=d.dependency_id '
                'WHERE d.unit_id=? AND c.unit_id IS NULL LIMIT 1',(unit_id,)).fetchone():return None
            domain=task.request_ref.access_domain
            for quota_domain in dict.fromkeys(('*',domain)):
                quota=db.execute('SELECT * FROM runtime_quota WHERE access_domain=?'+self.database.row_lock,
                    (quota_domain,)).fetchone()
                if quota is None:continue
                occupied=db.execute("SELECT COALESCE(SUM(workers),0) AS workers,COALESCE(SUM(memory_bytes),0) AS memory_bytes,"
                    "COALESCE(SUM(storage_bytes),0) AS storage_bytes FROM runtime_grant WHERE state!='released' "
                    "AND (?='*' OR access_domain=?)",(quota_domain,quota_domain)).fetchone()
                if any(occupied[field]+getattr(demand,field)>quota[field] for field in ('workers','memory_bytes','storage_bytes')):return None
            node=db.execute('SELECT * FROM runtime_node WHERE node_id=?'+self.database.row_lock,(node_id,)).fetchone()
            if not node or node['state']!='healthy':return None
            used=db.execute("SELECT COALESCE(SUM(workers),0) AS workers,COALESCE(SUM(memory_bytes),0) AS memory_bytes,"
                "COALESCE(SUM(storage_bytes),0) AS storage_bytes FROM runtime_grant WHERE node_id=? AND state!='released'",(node_id,)).fetchone()
            if any(used[field]+getattr(demand,field)>node[field] for field in ('workers','memory_bytes','storage_bytes')):return None
            epoch=unit['fence_epoch']+1;expires=self.clock()+ttl
            db.execute('INSERT INTO runtime_unit_timing(unit_id,started_at,stage) VALUES(?,?,?) '
                'ON CONFLICT(unit_id) DO UPDATE SET started_at=excluded.started_at',
                (unit_id,self.clock(),descriptor['stage']))
            grant='grant-'+content_digest([unit_id,owner_id,epoch])
            db.execute('INSERT INTO runtime_grant VALUES(?,?,?,?,?,?,?,?,?,?)',
                (grant,unit_id,node_id,owner_id,epoch,domain,demand.workers,demand.memory_bytes,demand.storage_bytes,'active'))
            db.execute("UPDATE runtime_unit SET status='leased',owner_id=?,node_id=?,fence_epoch=?,expires_at=?,grant_ref=? WHERE unit_id=?",
                (owner_id,node_id,epoch,expires,grant,unit_id))
            db.execute("UPDATE runtime_task SET status='running' WHERE task_id=? AND status='accepted'",(task.task_id,))
            return WorkLease(unit_id,owner_id,node_id,epoch,expires,grant,demand.workers)

    def load_unit(self,unit_id):
        with self.database.transaction() as db:
            row=db.execute('SELECT descriptor FROM runtime_unit WHERE unit_id=?',(unit_id,)).fetchone()
        if not row:raise KeyError('unknown unit')
        return _unit(row['descriptor'])

    def list_units(self,task_id):
        with self.database.transaction() as db:
            rows=db.execute('SELECT unit_id,descriptor FROM runtime_unit WHERE task_id=? ORDER BY unit_id',(task_id,)).fetchall()
        return sorted((_unit(row['descriptor']) for row in rows),
            key=lambda unit:(unit.semantic_ordinal,unit.unit_id))

    def committed_units(self,task_id):
        with self.database.transaction() as db:
            return frozenset(row['unit_id'] for row in db.execute(
                'SELECT c.unit_id FROM runtime_commit c JOIN runtime_unit u ON u.unit_id=c.unit_id WHERE u.task_id=?',
                (task_id,)).fetchall())

    def result_snapshot(self,task_id):
        """One statement freezes task revision and ordered immutable commits."""
        with self.database.transaction() as db:
            rows=db.execute('SELECT t.*,u.descriptor,c.unit_id,c.commit_id,c.content_digest,c.artifacts '
                'FROM runtime_task t LEFT JOIN runtime_unit u ON u.task_id=t.task_id '
                'LEFT JOIN runtime_unit_schedule s ON s.unit_id=u.unit_id '
                'LEFT JOIN runtime_commit c ON c.unit_id=u.unit_id WHERE t.task_id=? '
                'ORDER BY s.semantic_ordinal,u.unit_id',(task_id,)).fetchall()
        if not rows:raise KeyError('unknown task')
        return _task(rows[0]),tuple((_unit(row['descriptor']),_commit(row) if row['commit_id'] is not None else None)
            for row in rows if row['descriptor'] is not None)

    def save_population_snapshot(self,task_id,request_revision,commits,ref):
        """Fence an immutable measurement snapshot; object IO already finished."""
        if ref.schema_version!='codrax-population-snapshot/1':raise ValueError('invalid population snapshot schema')
        digest=content_digest(commits)
        with self.database.transaction(write=True) as db:
            row=self._read_task(db,task_id,True);task=_task(row)
            if (not row['plan_digest'] or task.request_revision!=request_revision or task.cancel_revision is not None
                    or task.status in ('cancelled','failed')):raise Conflict('population snapshot request is no longer current')
            if ref.access_domain!=task.request_ref.access_domain:raise PermissionError('population snapshot domain differs')
            rows=db.execute('SELECT u.unit_id,u.descriptor,c.commit_id,c.content_digest FROM runtime_unit u '
                'JOIN runtime_unit_schedule s ON s.unit_id=u.unit_id LEFT JOIN runtime_commit c ON c.unit_id=u.unit_id '
                'WHERE u.task_id=? ORDER BY s.semantic_ordinal,u.unit_id',(task_id,)).fetchall()
            actual=[(value['unit_id'],value['commit_id'],value['content_digest']) for value in rows
                if json.loads(value['descriptor'])['stage']=='trace-analysis']
            if not actual or any(value[1] is None for value in actual) or content_digest(actual)!=digest:
                raise Conflict('population snapshot must cover every committed Trace unit')
            db.execute('INSERT INTO runtime_population VALUES(?,?,?,?) ON CONFLICT(task_id,request_revision) DO NOTHING',
                (task_id,request_revision,digest,encode(asdict(ref))))
            saved=db.execute('SELECT source_digest,ref FROM runtime_population WHERE task_id=? AND request_revision=?',
                (task_id,request_revision)).fetchone()
            if saved['source_digest']!=digest or json.loads(saved['ref'])!=asdict(ref):
                raise Conflict('frozen population differs from committed snapshot')
        return ref

    def population_snapshot(self,task_id,request_revision):
        with self.database.transaction() as db:
            row=db.execute('SELECT t.*,p.ref AS population_ref FROM runtime_task t LEFT JOIN runtime_population p '
                'ON p.task_id=t.task_id AND p.request_revision=t.request_revision WHERE t.task_id=?',(task_id,)).fetchone()
        task=_task(row)
        if task.request_revision!=request_revision or task.cancel_revision is not None or task.status in ('cancelled','failed'):
            raise Conflict('population snapshot request is no longer current')
        return task,ObjectRef(**json.loads(row['population_ref'])) if row['population_ref'] else None

    def investigation_plan(self,task_id,request_revision,policy_digest):
        task,population=self.population_snapshot(task_id,request_revision)
        with self.database.transaction() as db:
            row=db.execute('SELECT * FROM runtime_investigation_plan WHERE task_id=? AND request_revision=?',
                (task_id,request_revision)).fetchone()
        if row is None:return None
        if population is None or row['policy_digest']!=policy_digest or json.loads(row['population_ref'])!=asdict(population):
            raise Conflict('frozen investigation policy differs; use a new request')
        return ObjectRef(**json.loads(row['ref']))

    def save_investigation_plan(self,task_id,request_revision,population,policy_digest,ref,*,selected=()):
        if ref.schema_version!='codrax-investigation-plan/1':raise ValueError('invalid investigation plan schema')
        if len({row[0] for row in selected})!=len(selected):raise ValueError('duplicate selected observation')
        with self.database.transaction(write=True) as db:
            task=_task(self._read_task(db,task_id,True))
            if task.request_revision!=request_revision or task.cancel_revision is not None or task.status in ('cancelled','failed'):
                raise Conflict('investigation request is no longer current')
            if ref.access_domain!=task.request_ref.access_domain:raise PermissionError('investigation plan domain differs')
            saved=db.execute('SELECT ref FROM runtime_population WHERE task_id=? AND request_revision=?',
                (task_id,request_revision)).fetchone()
            if not saved or json.loads(saved['ref'])!=asdict(population):raise Conflict('investigation population is not frozen')
            values=(task_id,request_revision,encode(asdict(population)),policy_digest,encode(asdict(ref)))
            db.execute('INSERT INTO runtime_investigation_plan VALUES(?,?,?,?,?) '
                'ON CONFLICT(task_id,request_revision) DO NOTHING',values)
            row=db.execute('SELECT * FROM runtime_investigation_plan WHERE task_id=? AND request_revision=?',
                (task_id,request_revision)).fetchone()
            if (row['population_ref'],row['policy_digest'],row['ref'])!=values[2:]:
                raise Conflict('frozen investigation plan differs')
            key=content_digest(asdict(ref))
            existing=db.execute('SELECT observation_id,source_id FROM runtime_investigation_item WHERE plan_key=? '
                'ORDER BY observation_id',(key,)).fetchall()
            if existing and [(row['observation_id'],row['source_id']) for row in existing]!=sorted(selected):
                raise Conflict('frozen selected identities differ')
            if selected:
                db.executemany("INSERT INTO runtime_investigation_item(plan_key,observation_id,source_id,state) "
                    "VALUES(?,?,?,'reserved') ON CONFLICT(plan_key,observation_id) DO NOTHING",
                    [(key,observation,source) for observation,source in selected])
        return ref

    def _consumer(self,db,lease,plan):
        row=db.execute('SELECT task_id FROM runtime_unit WHERE unit_id=?',(lease.unit_id,)).fetchone()
        if not row:raise StaleLease('consumer unit missing')
        parent=db.execute('SELECT task_id,request_revision FROM runtime_investigation_plan WHERE ref=?',
            (encode(asdict(plan)),)).fetchone()
        if not parent:raise PermissionError('investigation plan is not registered')
        tasks={identity:_task(self._read_task(db,identity,True)) for identity in sorted({row['task_id'],parent['task_id']})}
        task=tasks[row['task_id']];origin=tasks[parent['task_id']]
        if origin.request_revision!=parent['request_revision'] or origin.cancel_revision is not None or origin.status in ('cancelled','failed'):
            raise StaleLease('investigation origin no longer current')
        if task.request_ref.schema_version!='codrax-deepening-task/1' or task.task_id==origin.task_id:
            raise PermissionError('consumption requires a separate deepening task')
        row=db.execute('SELECT * FROM runtime_unit WHERE unit_id=?'+self.database.row_lock,(lease.unit_id,)).fetchone()
        unit=_unit(row['descriptor'])
        grant=db.execute('SELECT state FROM runtime_grant WHERE grant_ref=?',(lease.grant_ref,)).fetchone()
        if (unit.request_revision!=task.request_revision or task.cancel_revision is not None or task.status in ('cancelled','failed','completed')
                or row['status']!='leased' or row['owner_id']!=lease.owner_id or row['fence_epoch']!=lease.fence_epoch
                or row['grant_ref']!=lease.grant_ref or row['expires_at']<=self.clock() or not grant or grant['state']!='active'):
            raise StaleLease('consumer owner or request no longer current')
        if unit.stage!='frame-deepening' or unit.budget_slice_ref!=plan or plan.access_domain!=task.request_ref.access_domain:
            raise PermissionError('consumer does not own this frozen plan')
        return content_digest([asdict(task.request_ref),[asdict(ref) for ref in unit.input_refs]])

    def begin_investigation(self,lease,plan,observation_id,source_id,*,profile=None):
        with self.database.transaction(write=True) as db:
            execution=self._consumer(db,lease,plan);key=content_digest(asdict(plan))
            row=db.execute('SELECT * FROM runtime_investigation_item WHERE plan_key=? AND observation_id=?'+
                self.database.row_lock,(key,observation_id)).fetchone()
            if not row or row['source_id']!=source_id:raise PermissionError('observation was not reserved')
            if row['state']=='complete':
                if row['execution_digest']!=execution:raise Conflict('completed investigation has different execution input')
                return ObjectRef(**json.loads(row['result_ref']))
            if row['state']!='reserved':raise Conflict('investigation already started; outcome requires reconciliation')
            if profile is not None:
                if profile.schema_version!='codrax-model-profile/1' or profile.access_domain!=plan.access_domain:
                    raise PermissionError('model profile schema or domain differs')
                profile_key=content_digest(asdict(profile))
                db.execute('INSERT INTO runtime_model_health(profile_key) VALUES(?) ON CONFLICT(profile_key) DO NOTHING',(profile_key,))
                health=db.execute('SELECT opened FROM runtime_model_health WHERE profile_key=?'+self.database.row_lock,(profile_key,)).fetchone()
                if health['opened']:raise ModelCircuitOpen('model timeout circuit is open; reservation remains unconsumed')
                db.execute('INSERT INTO runtime_investigation_model VALUES(?,?,?)',(key,observation_id,profile_key))
            db.execute("UPDATE runtime_investigation_item SET state='running',execution_digest=?,unit_id=?,owner_id=?,fence_epoch=? "
                'WHERE plan_key=? AND observation_id=?',(execution,lease.unit_id,lease.owner_id,lease.fence_epoch,key,observation_id))
        return None

    def record_model_outcome(self,lease,plan,observation_id,profile,outcome):
        if outcome not in ('completed','failed','long-timeout'):raise ValueError('invalid model outcome')
        if profile.schema_version!='codrax-model-profile/1' or profile.access_domain!=plan.access_domain:
            raise PermissionError('model profile schema or domain differs')
        key=content_digest(asdict(plan));profile_key=content_digest(asdict(profile))
        with self.database.transaction(write=True) as db:
            self._consumer(db,lease,plan)
            row=db.execute('SELECT * FROM runtime_investigation_item WHERE plan_key=? AND observation_id=?'+
                self.database.row_lock,(key,observation_id)).fetchone()
            if (not row or row['unit_id']!=lease.unit_id or row['owner_id']!=lease.owner_id or row['fence_epoch']!=lease.fence_epoch
                    or row['state'] not in ('running','complete')):raise StaleLease('outcome has no current invocation')
            binding=db.execute('SELECT profile_key FROM runtime_investigation_model WHERE plan_key=? AND observation_id=?',
                (key,observation_id)).fetchone()
            if not binding or binding['profile_key']!=profile_key:raise PermissionError('outcome profile differs from admitted invocation')
            saved=db.execute('SELECT * FROM runtime_model_outcome WHERE plan_key=? AND observation_id=?',(key,observation_id)).fetchone()
            if saved:
                if saved['profile_key']!=profile_key or saved['outcome']!=outcome:raise Conflict('model outcome cannot be rewritten')
                return
            db.execute('INSERT INTO runtime_model_health(profile_key) VALUES(?) ON CONFLICT(profile_key) DO NOTHING',(profile_key,))
            health=db.execute('SELECT * FROM runtime_model_health WHERE profile_key=?'+self.database.row_lock,(profile_key,)).fetchone()
            finished=health['finished']+1;timeouts=health['timeouts']+int(outcome=='long-timeout')
            opened=health['opened'] or (timeouts>=3 and timeouts*2>=finished)
            db.execute('INSERT INTO runtime_model_outcome VALUES(?,?,?,?)',(key,observation_id,profile_key,outcome))
            db.execute('UPDATE runtime_model_health SET finished=?,timeouts=?,opened=? WHERE profile_key=?',
                (finished,timeouts,int(opened),profile_key))

    def investigation_result(self,lease,plan,observation_id):
        with self.database.transaction(write=True) as db:
            execution=self._consumer(db,lease,plan)
            row=db.execute('SELECT * FROM runtime_investigation_item WHERE plan_key=? AND observation_id=?',
                (content_digest(asdict(plan)),observation_id)).fetchone()
            if not row:raise PermissionError('observation was not reserved')
            if row['state']=='reserved':return None
            if row['state']!='complete':raise Conflict('investigation outcome requires reconciliation; do not reinvoke')
            if row['execution_digest']!=execution:raise Conflict('investigation execution input differs')
            return ObjectRef(**json.loads(row['result_ref']))

    def finish_investigation(self,lease,plan,observation_id,result):
        if result.schema_version!='codrax-investigation-result/1':raise ValueError('invalid investigation result schema')
        if result.access_domain!=plan.access_domain:raise PermissionError('investigation result domain differs')
        with self.database.transaction(write=True) as db:
            self._consumer(db,lease,plan)
            changed=db.execute("UPDATE runtime_investigation_item SET state='complete',result_ref=? WHERE plan_key=? "
                "AND observation_id=? AND state='running' AND unit_id=? AND owner_id=? AND fence_epoch=?",
                (encode(asdict(result)),content_digest(asdict(plan)),observation_id,lease.unit_id,lease.owner_id,lease.fence_epoch)).rowcount
            if changed!=1:raise StaleLease('investigation owner changed')
        return result

    def execution_snapshot(self,task_id,limit,unit_timeout_seconds):
        if type(limit) is not int or limit<1:raise ValueError('snapshot page must be positive')
        with self.database.transaction() as db:
            row=self._read_task(db,task_id);task=_task(row)
            remaining=db.execute('SELECT COUNT(*) AS remaining FROM runtime_unit u LEFT JOIN runtime_commit c '
                'ON c.unit_id=u.unit_id WHERE u.task_id=? AND c.unit_id IS NULL',(task_id,)).fetchone()['remaining']
            ready=self._ready_units(db,row,limit)
        return dict(status=task.status,cancel_requested=task.cancel_revision is not None,
            result_ref=task.published_commit_ref,plan_sealed=row['plan_digest'] is not None,
            remaining=remaining,ready_units=ready,
            unit_timeout_seconds=unit_timeout_seconds,dispatch_limit=limit)

    def _ready_units(self,db,task,limit):
        if not task['plan_digest'] or task['cancel_revision'] is not None or task['status'] in ('completed','failed','cancelled'):
            return ()
        sql=('SELECT s.unit_id FROM runtime_unit_schedule s JOIN runtime_unit u ON u.unit_id=s.unit_id '
            "WHERE s.task_id=? AND u.status='ready' "
            'AND NOT EXISTS(SELECT 1 FROM runtime_dependency d LEFT JOIN runtime_commit c ON c.unit_id=d.dependency_id '
            'WHERE d.unit_id=s.unit_id AND c.unit_id IS NULL) ORDER BY s.semantic_ordinal,s.unit_id')
        parameters=(task['task_id'],)
        if limit is not None:sql+=' LIMIT ?';parameters+=(limit,)
        return tuple(row['unit_id'] for row in db.execute(sql,parameters).fetchall())

    def ready_units(self,task_id,limit=None):
        if limit is not None and (type(limit) is not int or limit<1):raise ValueError('ready page must be positive')
        with self.database.transaction() as db:
            row=self._read_task(db,task_id)
            _task(row)  # Same unknown-task validation as the other reads.
            return self._ready_units(db,row,limit)

    def renew(self,lease,*,ttl=60):
        if not math.isfinite(ttl) or ttl<=0:raise ValueError('lease TTL must be positive and finite')
        with self.database.transaction(write=True) as db:
            row=db.execute('SELECT task_id FROM runtime_unit WHERE unit_id=?',(lease.unit_id,)).fetchone()
            if not row:raise StaleLease('unit removed')
            task=_task(self._read_task(db,row['task_id'],True))
            unit=db.execute('SELECT * FROM runtime_unit WHERE unit_id=?'+self.database.row_lock,(lease.unit_id,)).fetchone()
            if (task.cancel_revision is not None or task.status in ('completed','failed','cancelled') or unit['status']!='leased' or unit['owner_id']!=lease.owner_id
                    or unit['fence_epoch']!=lease.fence_epoch or unit['expires_at']<=self.clock()):
                raise StaleLease('cannot renew stale or cancelled work')
            expires=self.clock()+ttl
            db.execute('UPDATE runtime_unit SET expires_at=? WHERE unit_id=?',(expires,lease.unit_id))
            return WorkLease(lease.unit_id,lease.owner_id,lease.node_id,lease.fence_epoch,expires,lease.grant_ref,lease.workers)

    def load_unit_commit(self,unit_id):
        with self.database.transaction() as db:
            return _commit(db.execute('SELECT * FROM runtime_commit WHERE unit_id=?',(unit_id,)).fetchone())

    def commit_unit_if_current(self,lease,request_revision,artifacts):
        artifacts=tuple(artifacts)
        if not artifacts:raise ValueError('verified artifact manifest required')
        payload=[asdict(ref) for ref in artifacts];digest=content_digest(payload)
        with self.database.transaction(write=True) as db:
            row=db.execute('SELECT task_id FROM runtime_unit WHERE unit_id=?',(lease.unit_id,)).fetchone()
            if not row:raise KeyError('unknown unit')
            task=_task(self._read_task(db,row['task_id'],True))
            existing=_commit(db.execute('SELECT * FROM runtime_commit WHERE unit_id=?',(lease.unit_id,)).fetchone())
            if existing:
                if existing.content_digest!=digest:raise Conflict('committed unit has different artifacts')
                return existing
            unit=db.execute('SELECT * FROM runtime_unit WHERE unit_id=?'+self.database.row_lock,(lease.unit_id,)).fetchone()
            grant=db.execute('SELECT state FROM runtime_grant WHERE grant_ref=?'+self.database.row_lock,(lease.grant_ref,)).fetchone()
            if (task.cancel_revision is not None or task.status in ('completed','failed','cancelled') or task.request_revision!=request_revision or unit['status']!='leased'
                    or unit['owner_id']!=lease.owner_id or unit['fence_epoch']!=lease.fence_epoch
                    or unit['grant_ref']!=lease.grant_ref or unit['expires_at']<=self.clock()
                    or grant is None or grant['state']!='active'):
                raise StaleLease('unit owner, request, cancellation or lease changed')
            if any(ref.access_domain!=task.request_ref.access_domain for ref in artifacts):
                raise PermissionError('artifact access domain differs from task')
            commit='commit-'+content_digest([lease.unit_id,digest])
            db.execute('INSERT INTO runtime_commit VALUES(?,?,?,?)',(commit,lease.unit_id,digest,encode(payload)))
            db.execute("UPDATE runtime_unit SET status='committed' WHERE unit_id=?",(lease.unit_id,))
            self._intent(db,task,'unit_committed:'+lease.unit_id,dict(commit_id=commit,unit_id=lease.unit_id))
            stage=json.loads(unit['descriptor'])['stage']
            db.execute('INSERT INTO runtime_unit_timing(unit_id,finished_at,stage) VALUES(?,?,?) '
                'ON CONFLICT(unit_id) DO UPDATE SET finished_at=excluded.finished_at',(lease.unit_id,self.clock(),stage))
            return CommitRef(commit,lease.unit_id,digest,artifacts)

    def record_stop(self,lease,receipt):
        if (receipt.unit_id,receipt.owner_id,receipt.fence_epoch)!=(lease.unit_id,lease.owner_id,lease.fence_epoch):
            raise StaleLease('stop receipt owner mismatch')
        with self.database.transaction(write=True) as db:
            row=db.execute('SELECT task_id FROM runtime_unit WHERE unit_id=?',(lease.unit_id,)).fetchone()
            if not row:raise StaleLease('unit removed')
            self._read_task(db,row['task_id'],True)
            db.execute('SELECT unit_id FROM runtime_unit WHERE unit_id=?'+self.database.row_lock,(lease.unit_id,)).fetchone()
            grant=db.execute('SELECT * FROM runtime_grant WHERE grant_ref=?'+self.database.row_lock,(lease.grant_ref,)).fetchone()
            if not grant or (grant['unit_id'],grant['owner_id'],grant['fence_epoch'])!=(lease.unit_id,lease.owner_id,lease.fence_epoch):
                raise StaleLease('grant owner changed')
            workers=0 if receipt.compute_stopped else grant['workers']
            memory=0 if receipt.memory_released else grant['memory_bytes']
            storage=0 if receipt.storage_released else grant['storage_bytes']
            released=workers==memory==storage==0
            db.execute('UPDATE runtime_grant SET workers=?,memory_bytes=?,storage_bytes=?,state=? WHERE grant_ref=?',
                (workers,memory,storage,'released' if released else grant['state'],lease.grant_ref))
            if released:
                db.execute("UPDATE runtime_unit SET status='ready' WHERE unit_id=? AND fence_epoch=? AND status IN ('leased','recovery_required')",
                    (lease.unit_id,lease.fence_epoch))

    def quarantine_node(self,node_id):
        with self.database.transaction(write=True) as db:
            db.execute('SELECT node_id FROM runtime_node WHERE node_id=?'+self.database.row_lock,(node_id,)).fetchone()
            db.execute("UPDATE runtime_node SET state='quarantined' WHERE node_id=?",(node_id,))
            db.execute("UPDATE runtime_grant SET state='quarantined' WHERE node_id=? AND state!='released'",(node_id,))

    def restore_node(self,node_id):
        with self.database.transaction(write=True) as db:
            db.execute('SELECT node_id FROM runtime_node WHERE node_id=?'+self.database.row_lock,(node_id,)).fetchone()
            if db.execute("SELECT 1 FROM runtime_grant WHERE node_id=? AND state!='released'",(node_id,)).fetchone():
                raise Conflict('unresolved grants prevent node recovery')
            db.execute("UPDATE runtime_node SET state='healthy' WHERE node_id=?",(node_id,))

    def finalize_if_current(self,task_id,request_revision):
        with self.database.transaction(write=True) as db:
            row=self._read_task(db,task_id,True);task=_task(row)
            if task.cancel_revision is not None or task.request_revision!=request_revision:
                raise Conflict('publication request no longer current')
            if task.published_commit_ref:return task
            if row['plan_digest'] is None:raise Conflict('work plan is not sealed')
            units=db.execute('SELECT u.unit_id,u.status,c.commit_id FROM runtime_unit u '
                'LEFT JOIN runtime_commit c ON c.unit_id=u.unit_id WHERE u.task_id=? ORDER BY u.unit_id',(task_id,)).fetchall()
            if not units or any(row['status']!='committed' or not row['commit_id'] for row in units):
                raise Conflict('work units are not complete')
            commits=[row['commit_id'] for row in units]
            identity='result-'+content_digest(commits)
            db.execute("UPDATE runtime_task SET status='completed',revision=revision+1,published_commit_ref=? WHERE task_id=?",(identity,task_id))
            task=_task(self._read_task(db,task_id));self._intent(db,task,'published',dict(result_ref=identity,commit_refs=commits))
            return task

    def finish_cancel_if_stopped(self,task_id):
        with self.database.transaction(write=True) as db:
            task=_task(self._read_task(db,task_id,True))
            if task.status=='cancelled':return task
            if task.cancel_revision is None:raise Conflict('cancellation was not requested')
            outstanding=db.execute("SELECT 1 FROM runtime_grant g JOIN runtime_unit u ON u.unit_id=g.unit_id "
                "WHERE u.task_id=? AND g.state!='released' LIMIT 1",(task_id,)).fetchone()
            if outstanding:raise Conflict('executors or resident resources are not stopped')
            db.execute("UPDATE runtime_task SET status='cancelled',revision=revision+1 WHERE task_id=?",(task_id,))
            task=_task(self._read_task(db,task_id));self._intent(db,task,'cancelled',{})
            return task

    def fail_if_stopped(self,task_id,request_revision):
        with self.database.transaction(write=True) as db:
            task=_task(self._read_task(db,task_id,True))
            if task.status=='failed':return task
            if task.cancel_revision is not None or task.request_revision!=request_revision or task.published_commit_ref:
                raise Conflict('failure request no longer current')
            outstanding=db.execute("SELECT 1 FROM runtime_grant g JOIN runtime_unit u ON u.unit_id=g.unit_id "
                "WHERE u.task_id=? AND g.state!='released' LIMIT 1",(task_id,)).fetchone()
            if outstanding:raise Conflict('failure still has unresolved executors or residency')
            db.execute("UPDATE runtime_task SET status='failed',revision=revision+1 WHERE task_id=?",(task_id,))
            task=_task(self._read_task(db,task_id));self._intent(db,task,'failed',{})
            return task

    def pending_intents(self,limit=100,*,actions=None):
        if type(limit) is not int or not 1<=limit<=1000:raise ValueError('outbox batch must be 1..1000')
        if actions is not None and (not actions or any(not isinstance(value,str) or not value for value in actions)):
            raise ValueError('invalid outbox action filter')
        filter_sql=' AND action IN ('+','.join('?' for _ in actions)+')' if actions is not None else ''
        parameters=tuple(actions or ())+(limit,)
        with self.database.transaction() as db:
            return [dict(row,payload=json.loads(row['payload'])) for row in db.execute(
                'SELECT * FROM runtime_outbox WHERE delivered=0'+filter_sql+
                ' ORDER BY task_id,revision,message_id LIMIT ?',parameters).fetchall()]

    def acknowledge_intent(self,message_id):
        with self.database.transaction(write=True) as db:
            db.execute('UPDATE runtime_outbox SET delivered=1 WHERE message_id=?',(message_id,))
