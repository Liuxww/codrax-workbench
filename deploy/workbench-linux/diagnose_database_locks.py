"""Bounded, read-only SQLite lock evidence; no perfsage imports or service restart."""
import argparse
from contextlib import closing
import datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import time


def read_tail(path, limit=65536):
    try:
        with Path(path).open('rb') as stream:
            stream.seek(0, 2)
            size=stream.tell()
            stream.seek(max(0,size-limit))
            return stream.read(limit).decode('utf-8','replace')
    except OSError as error:
        return 'UNAVAILABLE: '+str(error)


def read_proc(path,limit=4096):
    try:
        with Path(path).open('rb') as stream:return stream.read(limit).decode('utf-8','replace')
    except OSError as error:return 'UNAVAILABLE: '+str(error)


def lock_rows(workspace, proc=Path('/proc')):
    files={}
    # SQLite WAL write locks are on the SHM inode, not just service.sqlite.
    for name in ('service.sqlite','service.sqlite-wal','service.sqlite-shm'):
        path=workspace/name
        try:
            info=path.stat()
            files[(os.major(info.st_dev),os.minor(info.st_dev),info.st_ino)]=str(path)
        except FileNotFoundError:
            pass
    rows=[]
    content=read_proc(proc/'locks',4*1024*1024)
    if content.startswith('UNAVAILABLE:'):raise OSError(content)
    for line in content.splitlines():
        words=line.split()
        for index,word in enumerate(words):
            match=re.fullmatch(r'([0-9a-fA-F]+):([0-9a-fA-F]+):(\d+)',word)
            if not match:continue
            key=(int(match[1],16),int(match[2],16),int(match[3]))
            if key not in files:continue
            rows.append(dict(path=files[key],pid=int(words[index-1]),
                             waiting='->' in words,lock=line))
    return rows


def database_state(workspace):
    path=workspace/'service.sqlite'
    result={}
    try:
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=.2)) as db:
            result['journal_mode']=db.execute('PRAGMA journal_mode').fetchone()[0]
            result['schema']=db.execute('PRAGMA user_version').fetchone()[0]
            result['jobs']=[dict(zip(('id','status','attempt','pid','updated'),row)) for row in db.execute(
                "SELECT id,status,attempt,pid,updated FROM jobs WHERE status IN "
                "('accepted','queued','ready','preparing','running','stopping','recovery_required') "
                'ORDER BY updated LIMIT 40')]
    except sqlite3.Error as error:
        result['error']=str(error)
    return result


def sample(workspace, proc=Path('/proc')):
    result=dict(time=datetime.datetime.now(datetime.timezone.utc).isoformat())
    try:
        result['locks']=lock_rows(workspace,proc)
    except (OSError,ValueError) as error:
        result['lock_error']=str(error)
    # Sample OS locks before reading SQL so a blocked SQL read loses no owner evidence.
    result['processes']={}
    for pid in sorted({row['pid'] for row in result.get('locks',[]) if row['pid']>0}):
        root=proc/str(pid)
        result['processes'][pid]={name:read_proc(root/name,4096) for name in ('comm','wchan','io','stack')}
    result['database']=database_state(workspace)
    return result


def error_context(path):
    lines=read_tail(path).splitlines()
    indices=set()
    for index,line in enumerate(lines):
        if any(word in line for word in ('database is locked','long_transaction','lock_timeout','cleanup_catalog_changed')):
            indices.update(range(max(0,index-18),min(len(lines),index+5)))
    return [lines[index] for index in sorted(indices)[-80:]]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',required=True,type=Path)
    args=parser.parse_args()
    workspace=args.workspace.resolve()
    if not (workspace/'service.sqlite').is_file():parser.error('workspace/service.sqlite does not exist')
    if not Path('/proc/locks').is_file():parser.error('Run on the Linux service host with /proc available')
    for index in range(3):
        print(json.dumps(sample(workspace),ensure_ascii=False),flush=True)
        if index<2:time.sleep(2)
    try:
        status=subprocess.run(['systemctl','show','perfsage','-p','ActiveState','-p','SubState',
                               '-p','MainPID','-p','KillMode','-p','ControlGroup'],
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=5,check=False)
        print(status.stdout.decode('utf-8','replace')[:4096])
    except (OSError,subprocess.TimeoutExpired) as error:
        print('systemd status unavailable: '+str(error))
    logs=[workspace.parent/'logs/service.log']
    try:
        logs+=sorted((workspace/'logs').glob('*.log'),key=lambda path:path.stat().st_mtime,reverse=True)[:6]
    except OSError as error:
        print('worker log inventory unavailable: '+str(error))
    for path in logs:
        print(json.dumps(dict(log=str(path),context=error_context(path)),ensure_ascii=False))
    print('No locks observed does not exclude brief or earlier lock contention. '
          'No database, task, or service state was modified.')


if __name__=='__main__':main()
