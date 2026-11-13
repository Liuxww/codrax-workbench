"""Stream findings and pool serialized evidence in an owned temporary SQLite DB."""
import json
import hashlib
import os
from pathlib import Path
import sqlite3
import tempfile
from perfsage.json_stream import utf8_chunks
from .checkpoint_evidence import _lists


def write_indexed(path,value):
    from .result_store import SCHEMA,STORAGE,POOL,INDEX,RESERVED,ENCODER
    if not isinstance(value,dict) or RESERVED.intersection(value):
        raise ValueError('result storage requires an expanded result object')
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    paths=[];fields={};findings=[];offsets=[]
    try:
        with tempfile.TemporaryDirectory(prefix='codrax-result-',dir=str(path.parent)) as scratch:
            db=sqlite3.connect(str(Path(scratch)/'pool.sqlite'))
            try:
                # The DB is private and disposable, not a shared catalog transaction.
                db.execute('PRAGMA journal_mode=OFF');db.execute('PRAGMA synchronous=OFF')
                db.execute('CREATE TABLE evidence(id INTEGER PRIMARY KEY,digest BLOB UNIQUE,payload BLOB)')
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
                            found=db.execute('SELECT id FROM evidence WHERE digest=?',(digest,)).fetchone()
                            if found is None:
                                found=(db.execute('INSERT INTO evidence(digest,payload) VALUES(?,?)',(digest,blob)).lastrowid,)
                            tags.append([1,found[0]-1])
                        target[location[-1]]=tags;paths.append(prefix+list(location))
                    return root
                with temporary.open('wb',buffering=65536) as stream:
                    def emit(item):stream.writelines(utf8_chunks(item,ENCODER))
                    stream.write(b'{');emit(STORAGE);stream.write(b':');emit(dict(schema=SCHEMA,paths=[]))
                    for key,item in value.items():
                        stream.write(b',');emit(key);stream.write(b':');field_start=stream.tell()
                        if key=='findings':
                            stream.write(b'[')
                            for position,row in enumerate(item):
                                if position:stream.write(b',')
                                start=stream.tell();emit(encoded(row,[key,position]))
                                findings.append([row.get('observation_id'),start,stream.tell()-start])
                            stream.write(b']')
                        else:emit(encoded(item,[key]))
                        fields[key]=[field_start,stream.tell()-field_start]
                    stream.write(b',"_codrax_pool":[');pool_start=stream.tell()
                    for position,(blob,) in enumerate(db.execute('SELECT payload FROM evidence ORDER BY id')):
                        if position:stream.write(b',')
                        start=stream.tell();stream.write(blob);offsets.append([start,len(blob)])
                    stream.write(b'],"_codrax_index":');index_start=stream.tell()
                    emit(dict(schema=SCHEMA,pool_start=pool_start,records=offsets,fields=fields,findings=findings,paths=paths))
                    stream.write((',"_codrax_index_start":"%020d"}\n'%index_start).encode('ascii'))
            finally:db.close()
        os.replace(str(temporary),str(path))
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
