"""Stream findings through a private memory-first SQLite evidence pool."""
import json
import hashlib
import logging
import os
from time import perf_counter
from pathlib import Path
import sqlite3
import tempfile
from contextlib import contextmanager,ExitStack,closing
from perfsage.json_stream import utf8_chunks
from .checkpoint_evidence import _lists


_MEMORY_POOL_BYTES=512*1024*1024


def _initialize_pool(db):
    # Private, disposable transport storage; the published format is unchanged.
    db.execute('PRAGMA journal_mode=OFF');db.execute('PRAGMA synchronous=OFF')
    db.execute('CREATE TABLE evidence(id INTEGER PRIMARY KEY,digest BLOB UNIQUE,payload BLOB)')


@contextmanager
def _evidence_pool(directory):
    resources=ExitStack();spilled=False
    try:
        db=resources.enter_context(closing(sqlite3.connect(':memory:')))
        _initialize_pool(db)
        page_size=db.execute('PRAGMA page_size').fetchone()[0]
        def intern(blob,digest):
            nonlocal db,resources,spilled
            found=db.execute('SELECT id FROM evidence WHERE digest=?',(digest,)).fetchone()
            if found is not None:return found[0]-1
            if not spilled and db.execute('PRAGMA page_count').fetchone()[0]*page_size+len(blob)+128>_MEMORY_POOL_BYTES:
                # Reinsert in original ID order, using the existing disposable
                # DB and transaction policy. No backup/extra committed copy or
                # replay of the findings iterator is required.
                with ExitStack() as pending:
                    scratch=pending.enter_context(tempfile.TemporaryDirectory(prefix='codrax-result-',dir=str(directory)))
                    target=pending.enter_context(closing(sqlite3.connect(str(Path(scratch)/'pool.sqlite'))))
                    _initialize_pool(target)
                    target.executemany('INSERT INTO evidence(id,digest,payload) VALUES(?,?,?)',
                        db.execute('SELECT id,digest,payload FROM evidence ORDER BY id'))
                    resources.close();resources=pending.pop_all();db=target;spilled=True
            return db.execute('INSERT INTO evidence(digest,payload) VALUES(?,?)',(digest,blob)).lastrowid-1
        yield intern,lambda:db.execute('SELECT payload FROM evidence ORDER BY id')
    finally:resources.close()


def write_indexed(path,value):
    from .result_store import SCHEMA,STORAGE,POOL,INDEX,RESERVED,ENCODER
    if not isinstance(value,dict) or RESERVED.intersection(value):
        raise ValueError('result storage requires an expanded result object')
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    paths=[];fields={};findings=[];offsets=[]
    try:
        with _evidence_pool(path.parent) as (intern,payloads):
            def encoded(item,prefix):
                locations=list(_lists(item))
                if not locations:return item
                root=dict(item) if isinstance(item,dict) else list(item)
                for location,rows in locations:
                    if not rows or not any(isinstance(row,dict) for row in rows):continue
                    source=item;target=root
                    for key in location[:-1]:
                        child=source[key]
                        if target[key] is child:target[key]=dict(child) if isinstance(child,dict) else list(child)
                        target=target[key];source=child
                    tags=[]
                    for row in rows:
                        if not isinstance(row,dict):tags.append([0,row]);continue
                        blob=ENCODER.encode(row).encode('utf8');digest=hashlib.sha256(blob).digest()
                        tags.append([1,intern(blob,digest)])
                    target[location[-1]]=tags;paths.append(prefix+list(location))
                return root
            evidence_s=write_s=0.
            with temporary.open('wb',buffering=65536) as stream:
                def emit(item,prefix=None):
                    nonlocal write_s,evidence_s
                    if prefix is not None:
                        before=perf_counter()
                        item=encoded(item,prefix)
                        evidence_s+=perf_counter()-before
                    for chunk in utf8_chunks(item,ENCODER):
                        before=perf_counter()
                        stream.write(chunk)
                        write_s+=perf_counter()-before
                stream.write(b'{');emit(STORAGE);stream.write(b':');emit(dict(schema=SCHEMA,paths=[]))
                for key,item in value.items():
                    stream.write(b',');emit(key);stream.write(b':');field_start=stream.tell()
                    if key=='findings':
                        stream.write(b'[')
                        for position,row in enumerate(item):
                            if position:stream.write(b',')
                            start=stream.tell()
                            emit(row,[key,position])
                            findings.append([row.get('observation_id'),start,stream.tell()-start])
                        stream.write(b']')
                    else:emit(item,[key])
                    fields[key]=[field_start,stream.tell()-field_start]
                stream.write(b',"_codrax_pool":[');pool_start=stream.tell()
                for position,(blob,) in enumerate(payloads()):
                    if position:stream.write(b',')
                    start=stream.tell()
                    before=perf_counter()
                    stream.write(blob)
                    write_s+=perf_counter()-before
                    offsets.append([start,len(blob)])
                stream.write(b'],"_codrax_index":');index_start=stream.tell()
                emit(dict(schema=SCHEMA,pool_start=pool_start,records=offsets,fields=fields,findings=findings,paths=paths))
                stream.write((',"_codrax_index_start":"%020d"}\n'%index_start).encode('ascii'))
                before=perf_counter()
                stream.flush()
                write_s+=perf_counter()-before
        os.replace(str(temporary),str(path))
        if path.parent.name.startswith('.publication-'):
            logging.getLogger(__name__).warning(
                'stage=result_encoding run_id=%s evidence_pack_s=%.6f payload_write_s=%.6f pool_records=%d',
                path.parent.parent.name,evidence_s,write_s,len(offsets))
    finally:
        if temporary.exists():temporary.unlink()


def update_fields(path,updates, *, destination=None):
    """Atomic metadata rewrite by byte copying, without decoding evidence."""
    from .result_store import ResultReader,SCHEMA,STORAGE,RESERVED,ENCODER
    if RESERVED.intersection(updates) or 'findings' in updates:
        raise ValueError('metadata update cannot replace the evidence population')
    reader=ResultReader(path)
    path=Path(path) if destination is None else Path(destination)
    if reader.index_start is None or 'fields' not in reader._record_index():
        from .artifact_io import write_json
        value=reader.read();value.update(updates);return write_json(path,value)
    index=reader._record_index();path=Path(path);temporary=path.with_suffix(path.suffix+'.tmp')
    fields={};paths=[location for location in index['paths'] if location[0] not in updates]
    try:
        with reader._open() as source,temporary.open('wb',buffering=65536) as dest:
            def emit(value):dest.writelines(utf8_chunks(value,ENCODER))
            def copy(start,length):
                source.seek(start)
                while length:
                    chunk=source.read(min(length,1024*1024))
                    if not chunk:raise ValueError('truncated result during metadata copy')
                    dest.write(chunk);length-=len(chunk)
            dest.write(b'{');emit(STORAGE);dest.write(b':');emit(dict(schema=SCHEMA,paths=[]))
            for key in list(index['fields'])+[key for key in updates if key not in index['fields']]:
                dest.write(b',');emit(key);dest.write(b':');start=dest.tell()
                if key in updates:emit(updates[key])
                else:copy(*index['fields'][key])
                fields[key]=[start,dest.tell()-start]
            dest.write(b',"_codrax_pool":[');pool_start=dest.tell()
            if index['records']:
                end=sum(index['records'][-1]);copy(index['pool_start'],end-index['pool_start'])
            delta=pool_start-index['pool_start']
            records=[[start+delta,length] for start,length in index['records']]
            finding_delta=fields.get('findings',[0])[0]-index['fields'].get('findings',[0])[0]
            findings=[[identity,start+finding_delta,length] for identity,start,length in index['findings']]
            dest.write(b'],"_codrax_index":');index_start=dest.tell()
            emit(dict(schema=SCHEMA,pool_start=pool_start,records=records,fields=fields,findings=findings,paths=paths))
            dest.write((',"_codrax_index_start":"%020d"}\n'%index_start).encode('ascii'))
        os.replace(str(temporary),str(path))
    finally:
        if temporary.exists():temporary.unlink()
