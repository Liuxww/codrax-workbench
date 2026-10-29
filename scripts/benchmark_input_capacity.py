"""Synthetic file and SQL operation counts for input-capacity publication.

No Trace parsing or private input. Always pass an external workspace/output path.
Wall time includes instrumentation and must not be used as a production forecast.
"""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import time
from unittest.mock import patch

from perfsage.workbench.inputs import UploadSink
from perfsage.workbench.storage import Store,encode


def measure(root, count):
    store=Store(root).initialize()
    with store.db(write=True) as db:
        db.execute("INSERT INTO users(id,username,password_hash) VALUES('user','synthetic','unused')")
        db.execute("INSERT INTO projects(id,name,created) VALUES('project','synthetic',0)")
        db.execute("INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES('dataset','project','user','ready','{}',0)")
    uploads=store.project_dir('project')/'uploads';uploads.mkdir()
    rows=[]
    for i in range(count):
        path=uploads/f'old-{i}.sys';path.write_bytes(b'x')
        rows.append((f'old-{i}',path.name,str(path)))
    with store.db(write=True) as db:
        db.executemany('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,kind) '
                       "VALUES(?,'dataset','project',?,?,1,'target','trace')",rows)
    sink=UploadSink(store,'project','user','new.sys',serialize_stream_writes=False)
    # Reserve/write are deliberately outside the observed finish interval.
    sink.reserve(8);sink.write(b'12345678')
    original_stat=Path.stat;original_db=store.db;calls=0;sql_events=0
    def observed_sql(statement):
        nonlocal sql_events
        sql_events+=1
    @contextmanager
    def observed_db(*args,**kwargs):
        with original_db(*args,**kwargs) as db:
            db.set_trace_callback(observed_sql)
            yield db
    def observed_stat(path,*args,**kwargs):
        nonlocal calls
        if path.parent==uploads:calls+=1
        return original_stat(path,*args,**kwargs)
    started=time.perf_counter()
    with patch.object(Path,'stat',observed_stat),patch.object(store,'db',observed_db):sink.finish()
    return dict(existing_files=count,upload_stat_calls=calls,
                sql_statements_including_trigger_events=sql_events,
                instrumented_finish_seconds=time.perf_counter()-started)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--counts',type=int,nargs='+',default=[0,1000,4000])
    args=parser.parse_args()
    if args.workspace.exists():parser.error('workspace must be a new dedicated directory')
    if any(n<0 for n in args.counts) or len(set(args.counts))!=len(args.counts):
        parser.error('counts must be unique nonnegative integers')
    repo=Path(__file__).resolve().parents[1]
    for path in (args.workspace.resolve(),args.output.resolve()):
        if path==repo or repo in path.parents:parser.error('runtime artifacts must stay outside the source checkout')
    args.workspace.mkdir(parents=True)
    results=[measure(args.workspace/str(count),count) for count in args.counts]
    report=dict(schema='input-capacity-growth-baseline/1',synthetic=True,
                timing_includes_instrumentation=True,results=results)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(encode(report)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
