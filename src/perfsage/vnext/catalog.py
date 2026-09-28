"""Small metadata catalog; bulk facts remain stage artifacts."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from time import time


SCHEMA='''
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS run(run_id TEXT PRIMARY KEY,status TEXT,created REAL,updated REAL,config TEXT,input_manifest TEXT);
CREATE TABLE IF NOT EXISTS stage(run_id TEXT,stage TEXT,status TEXT,artifact TEXT,error TEXT,elapsed_ms REAL,updated REAL,PRIMARY KEY(run_id,stage));
CREATE TABLE IF NOT EXISTS event(id INTEGER PRIMARY KEY AUTOINCREMENT,run_id TEXT,stage TEXT,status TEXT,payload TEXT,created REAL);
CREATE TABLE IF NOT EXISTS finding_history(run_id TEXT,group_id TEXT,mechanism TEXT,function TEXT,status TEXT,impact REAL,payload TEXT,created REAL,
    PRIMARY KEY(run_id,group_id));
'''


class Catalog:
    def __init__(self,path):self.path=Path(path);self.path.parent.mkdir(parents=True,exist_ok=True)
    @contextmanager
    def db(self):
        connection=sqlite3.connect(str(self.path),timeout=30)
        try:
            connection.executescript(SCHEMA);yield connection;connection.commit()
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
        with self.db() as db:
            return [dict(stage=r[0],status=r[1],artifact=r[2],error=r[3],elapsed_ms=r[4]) for r in db.execute('SELECT stage,status,artifact,error,elapsed_ms FROM stage WHERE run_id=? ORDER BY updated',(run_id,))]

    def annotate_history(self,run_id,groups,selected_run_ids=None):
        selected=list(dict.fromkeys(str(value) for value in (selected_run_ids or []) if str(value).strip()))
        with self.db() as db:
            for group in groups:
                if selected:
                    marks=','.join('?' for _ in selected)
                    rows=db.execute('SELECT run_id,impact FROM finding_history WHERE group_id=? AND run_id IN ('+marks+') ORDER BY created',
                                    [group['id']]+selected).fetchall()
                    group['history']=dict(status='known' if rows else 'new',selected_runs=selected,
                                          previous_runs=[r[0] for r in rows],previous_impacts=[r[1] for r in rows])
                else:
                    group['history']=dict(status='not_requested',selected_runs=[],previous_runs=[],previous_impacts=[])
        return groups

    def save_groups(self,run_id,groups):
        now=time()
        with self.db() as db:
            db.executemany('INSERT OR REPLACE INTO finding_history VALUES(?,?,?,?,?,?,?,?)',[
                (run_id,g['id'],g['mechanism'],g.get('function'),g['status'],float(g.get('affected_metric_count',0)),json.dumps(g),now)
                for g in groups])
