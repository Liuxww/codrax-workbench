"""Managed input pins and object-scoped reclamation outside SQL transactions."""
from contextlib import contextmanager
from dataclasses import asdict
import json
import time
from .contracts import ObjectRef,content_digest,encode
from .repository import Conflict
from .source_materialization import read_descriptor

SCHEMA=(
    'CREATE TABLE IF NOT EXISTS runtime_input(object_key TEXT PRIMARY KEY,ref TEXT NOT NULL,state TEXT NOT NULL)',
    'CREATE TABLE IF NOT EXISTS runtime_input_owner(object_key TEXT NOT NULL,owner_id TEXT NOT NULL,kind TEXT NOT NULL,'
    'task_id TEXT,unit_id TEXT,state TEXT NOT NULL,PRIMARY KEY(object_key,owner_id))',
    'CREATE INDEX IF NOT EXISTS runtime_input_active ON runtime_input_owner(object_key,state)',
    'CREATE INDEX IF NOT EXISTS runtime_input_units ON runtime_input_owner(kind,state,unit_id)',
)

def key(ref):return 'input-'+content_digest([ref.access_domain,ref.object_id])

class ManagedSources:
    def __init__(self,repository,objects):
        self.repository=repository;self.database=repository.database;self.objects=objects
        with self.database.transaction(write=True) as db:
            for statement in SCHEMA:db.execute(statement)

    @contextmanager
    def _guard(self,ref):
        from ..workbench.processes import DispatcherLock
        path=self.objects.root/'input-locks'/(key(ref)+'.lock')
        path.parent.mkdir(parents=True,exist_ok=True)
        lock=DispatcherLock(path);deadline=time.monotonic()+30
        try:
            while True:
                try:lock.acquire();break
                except RuntimeError:
                    if time.monotonic()>=deadline:raise Conflict('managed input object is busy')
                    time.sleep(.02)
            yield
        finally:lock.close()

    def _begin(self,ref,owner):
        with self.database.transaction(write=True) as db:
            db.execute('INSERT INTO runtime_input VALUES(?,?,?) ON CONFLICT(object_key) DO NOTHING',
                (key(ref),encode(asdict(ref)),'uploading'))
            row=db.execute('SELECT ref FROM runtime_input WHERE object_key=?'+self.database.row_lock,(key(ref),)).fetchone()
            if json.loads(row['ref'])!=asdict(ref):raise Conflict('managed input identity changed')
            db.execute("UPDATE runtime_input SET state='uploading' WHERE object_key=?",(key(ref),))
            db.execute("INSERT INTO runtime_input_owner VALUES(?,?,?,NULL,NULL,'active') ON CONFLICT(object_key,owner_id) "
                "DO UPDATE SET state='active'",(key(ref),owner,'prepare'))

    def _ready(self,ref):
        with self.database.transaction(write=True) as db:
            db.execute("UPDATE runtime_input SET state='ready' WHERE object_key=?",(key(ref),))

    def create(self,source,*,access_domain,owner):
        if not isinstance(owner,str) or not owner.startswith('prepare:') or len(owner)>256:
            raise ValueError('managed source requires a server preparation owner')
        return self.objects.put(source,schema_version='codrax-trace-source/2',access_domain=access_domain,
            publication_guard=self._guard,before_publish=lambda ref:self._begin(ref,owner),after_publish=self._ready)

    def reuse(self,ref,*,access_domain,owner):
        if ref.schema_version!='codrax-trace-source/2' or ref.access_domain!=access_domain:
            raise PermissionError('managed input domain or schema differs')
        if not isinstance(owner,str) or not owner.startswith('prepare:') or len(owner)>256:
            raise ValueError('managed reuse requires a preparation owner')
        with self._guard(ref):
            if not self.objects.local_read_path(ref,access_domain=access_domain).is_file():
                raise Conflict('managed input bytes are no longer retained; reacquire them')
            with self.database.transaction(write=True) as db:
                row=db.execute('SELECT state FROM runtime_input WHERE object_key=?'+self.database.row_lock,(key(ref),)).fetchone()
                if not row or row['state']!='ready':raise Conflict('managed input is not ready for reuse')
                db.execute("INSERT INTO runtime_input_owner VALUES(?,?,?,NULL,NULL,'active') ON CONFLICT(object_key,owner_id) "
                    "DO UPDATE SET state='active'",(key(ref),owner,'prepare'))
        return ref

    def bind_plan(self,task,units):
        plan=read_descriptor(self.objects,task.request_ref,access_domain=task.request_ref.access_domain)
        owner=plan.get('input_owner');entries=[]
        for unit in units:
            if unit.stage!='trace-analysis':continue
            request=read_descriptor(self.objects,unit.input_refs[0],access_domain=task.request_ref.access_domain)
            for row in request['inputs']:
                ref=ObjectRef(**row['ref'])
                if ref.schema_version=='codrax-trace-source/2':entries.append((unit,ref))
        if not entries:return
        if not isinstance(owner,str) or not owner.startswith('prepare:'):raise ValueError('managed plan needs its preparation owner')
        entries.sort(key=lambda item:(key(item[1]),item[0].unit_id))
        descriptors={unit.unit_id:content_digest(asdict(unit)) for unit,_ in entries}
        with self.database.transaction(write=True) as db:
            row=db.execute('SELECT plan_digest FROM runtime_task WHERE task_id=?'+self.database.row_lock,(task.task_id,)).fetchone()
            if not row or not row['plan_digest']:raise Conflict('managed input transfer requires sealed plan')
            registered={row['unit_id']:row['descriptor_digest'] for row in db.execute(
                'SELECT unit_id,descriptor_digest FROM runtime_unit WHERE task_id=?',(task.task_id,)).fetchall()}
            if any(registered.get(identity)!=digest for identity,digest in descriptors.items()):
                raise Conflict('managed input owners differ from the sealed units')
            for unit,ref in entries:
                source=db.execute('SELECT state FROM runtime_input WHERE object_key=?'+self.database.row_lock,(key(ref),)).fetchone()
                held=db.execute("SELECT 1 FROM runtime_input_owner WHERE object_key=? AND owner_id=? AND kind='prepare' AND state='active'",
                    (key(ref),owner)).fetchone()
                existing=db.execute('SELECT 1 FROM runtime_input_owner WHERE object_key=? AND owner_id=?',
                    (key(ref),'unit:'+unit.unit_id)).fetchone()
                if existing:continue
                if not source or source['state']!='ready' or not held:raise Conflict('managed preparation ownership is not ready')
                db.execute("INSERT INTO runtime_input_owner VALUES(?,?,?,?,?,'active')",(key(ref),'unit:'+unit.unit_id,'unit',task.task_id,unit.unit_id))
            for _,ref in entries:
                db.execute("UPDATE runtime_input_owner SET state='released' WHERE object_key=? AND owner_id=? AND kind='prepare'",
                    (key(ref),owner))

    def release_completed(self,limit=128):
        if type(limit) is not int or not 1<=limit<=1000:raise ValueError('input release page must be 1..1000')
        with self.database.transaction(write=True) as db:
            rows=db.execute("SELECT o.object_key,o.owner_id FROM runtime_input_owner o JOIN runtime_unit u ON u.unit_id=o.unit_id "
                "JOIN runtime_task t ON t.task_id=o.task_id WHERE o.kind='unit' AND o.state='active' "
                "AND (u.status='committed' OR t.status IN ('cancelled','failed')) "
                "AND NOT EXISTS(SELECT 1 FROM runtime_grant g WHERE g.unit_id=o.unit_id AND g.state!='released') "
                'ORDER BY o.object_key,o.owner_id LIMIT ?',(limit,)).fetchall()
            for row in rows:
                db.execute("UPDATE runtime_input_owner SET state='released' WHERE object_key=? AND owner_id=?",(row['object_key'],row['owner_id']))
            return len(rows)

    def collect(self,limit=128):
        self.release_completed(limit)
        with self.database.transaction() as db:
            rows=db.execute("SELECT object_key,ref FROM runtime_input i WHERE state IN ('ready','deleting') "
                "AND NOT EXISTS(SELECT 1 FROM runtime_input_owner o WHERE o.object_key=i.object_key AND o.state='active') "
                'ORDER BY object_key LIMIT ?',(limit,)).fetchall()
        removed=0
        for row in rows:
            ref=ObjectRef(**json.loads(row['ref']))
            with self._guard(ref):
                with self.database.transaction(write=True) as db:
                    current=db.execute('SELECT state FROM runtime_input WHERE object_key=?'+self.database.row_lock,(row['object_key'],)).fetchone()
                    used=db.execute("SELECT 1 FROM runtime_input_owner WHERE object_key=? AND state='active' LIMIT 1",(row['object_key'],)).fetchone()
                    if not current or current['state'] not in ('ready','deleting') or used:continue
                    db.execute("UPDATE runtime_input SET state='deleting' WHERE object_key=?",(row['object_key'],))
                if self.objects.delete_managed_input(ref):
                    with self.database.transaction(write=True) as db:
                        db.execute("UPDATE runtime_input SET state='collected' WHERE object_key=? AND state='deleting'",(row['object_key'],))
                    removed+=1
        return removed
