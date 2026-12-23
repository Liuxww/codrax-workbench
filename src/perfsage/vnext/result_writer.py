"""Stream findings through an ordered evidence pool with SQLite spill."""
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
    # IDs are assigned in insertion order, including across the spill boundary.
    with ExitStack() as resources:
        entries={}
        used=0
        db=None
        def intern(blob,digest):
            nonlocal db,used
            if db is None:
                entry=entries.get(digest)
                if entry is not None:return entry[0]
                # Charge the bytes, digest, tuple, integer and mapping slot.
                used+=len(blob)+256
                if used<=_MEMORY_POOL_BYTES:
                    position=len(entries)
                    entries[digest]=(position,blob)
                    return position
                scratch=resources.enter_context(tempfile.TemporaryDirectory(prefix='codrax-result-',dir=str(directory)))
                db=resources.enter_context(closing(sqlite3.connect(str(Path(scratch)/'pool.sqlite'))))
                _initialize_pool(db)
                db.executemany('INSERT INTO evidence(id,digest,payload) VALUES(?,?,?)',
                               ((i+1,key,data) for key,(i,data) in entries.items()))
                entries.clear()
            found=db.execute('SELECT id FROM evidence WHERE digest=?',(digest,)).fetchone()
            if found is not None:return found[0]-1
            return db.execute('INSERT INTO evidence(digest,payload) VALUES(?,?)',(digest,blob)).lastrowid-1
        def payloads():
            if db is None:
                for _,blob in entries.values():yield blob
            else:
                for blob, in db.execute('SELECT payload FROM evidence ORDER BY id'):yield blob
        yield intern,payloads


def _pack_operation_gaps(overview):
    """Dictionary encode repeated, flat gap reasons, preserving window order."""
    if not isinstance(overview,dict):return overview
    comparison=overview.get('operation_comparison') or {}
    rows=comparison.get('rows') or ()
    packed=None
    for position,row in enumerate(rows):
        evidence=row.get('operation_evidence') or {}
        ledger=evidence.get('comparison_ledger') or {}
        gaps=ledger.get('gaps') or {}
        windows=gaps.get('targeted_resources')
        if not windows:continue
        codes={};patterns=[];references={}
        for identity,reasons in windows.items():
            key=tuple(reasons.items())
            if key not in codes:
                codes[key]=len(patterns)
                patterns.append(reasons)
            references[identity]=codes[key]
        if len(patterns)==len(windows):continue
        if packed is None:packed=list(rows)
        stored=dict(gaps,targeted_resources=['operation-gaps/1',patterns,references])
        packed[position]=dict(row,operation_evidence=dict(evidence,comparison_ledger=dict(ledger,gaps=stored)))
    if packed is None:return overview
    return dict(overview,operation_comparison=dict(comparison,rows=packed))


def _pack_metadata(key,value):
    if key=='overview':
        return _pack_operation_gaps(value)
    if key=='platform_reports' and value:
        return {platform:dict(report,overview=_pack_operation_gaps(report['overview']))
                if 'overview' in report else report for platform,report in value.items()}
    return value


def write_indexed(path,value,*,frame_payload=None,seal=False):
    from .frame_card_records import SCHEMA as CARD_SCHEMA
    from .result_store import SCHEMA,PREVIEW,STORAGE,POOL,INDEX,RESERVED,ENCODER
    if not isinstance(value,dict) or RESERVED.intersection(value):
        raise ValueError('result storage requires an expanded result object')
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    paths=[];fields={};findings=[];offsets=[]
    schema=PREVIEW if frame_payload else SCHEMA
    checksum=hashlib.sha256() if seal else None
    cards=value.get('frame_card_schema')==CARD_SCHEMA
    try:
        with _evidence_pool(path.parent) as (intern,payloads):
            def encoded(item,prefix):
                locations=list(_lists(item,pool_ledgers=prefix[0]=='findings'))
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
                def put(data):
                    if checksum is not None:checksum.update(data)
                    stream.write(data)
                def emit(item,prefix=None):
                    nonlocal write_s,evidence_s
                    if prefix is not None:
                        before=perf_counter()
                        item=encoded(item,prefix)
                        evidence_s+=perf_counter()-before
                    # Final cards are already independent checkpoint records.
                    # Encode one packed card at a time, never the frame population.
                    if cards and prefix and prefix[0]=='findings':
                        chunks=utf8_chunks(item,ENCODER,inline=item)
                    else:
                        chunks=utf8_chunks(item,ENCODER)
                    for chunk in chunks:
                        before=perf_counter()
                        put(chunk)
                        write_s+=perf_counter()-before
                put(b'{');emit(STORAGE);put(b':');emit(dict(schema=schema,paths=[]))
                for key,item in value.items():
                    put(b',');emit(key);put(b':');field_start=stream.tell()
                    if key=='findings':
                        put(b'[')
                        for position,row in enumerate(item):
                            if position:put(b',')
                            start=stream.tell()
                            emit(row,[key,position])
                            findings.append([row.get('observation_id'),start,stream.tell()-start])
                        put(b']')
                    else:
                        emit(_pack_metadata(key,item),[key])
                    fields[key]=[field_start,stream.tell()-field_start]
                put(b',"_codrax_pool":[');pool_start=stream.tell()
                for position,blob in enumerate(payloads()):
                    if position:put(b',')
                    start=stream.tell()
                    before=perf_counter()
                    put(blob)
                    write_s+=perf_counter()-before
                    offsets.append([start,len(blob)])
                put(b'],"_codrax_index":');index_start=stream.tell()
                index=dict(schema=schema,pool_start=pool_start,records=offsets,fields=fields,findings=findings,paths=paths)
                if frame_payload:
                    index['frame_payload']=frame_payload
                    index['_codrax_preview']=True
                emit(index)
                put((',"_codrax_index_start":"%020d"}\n'%index_start).encode('ascii'))
                before=perf_counter()
                stream.flush()
                write_s+=perf_counter()-before
        if seal:
            ref=dict(sha256=checksum.hexdigest(),bytes=temporary.stat().st_size,count=len(findings))
            path=path.with_name('frame-data-'+ref['sha256']+'.json')
        os.replace(str(temporary),str(path))
        if path.parent.name.startswith('.publication-'):
            logging.getLogger(__name__).warning(
                'stage=result_encoding run_id=%s evidence_pack_s=%.6f payload_write_s=%.6f pool_records=%d',
                path.parent.parent.name,evidence_s,write_s,len(offsets))
        if seal:return ref
    finally:
        if temporary.exists():temporary.unlink()


def write_frame_preview(path,value,*,previous=None,check=lambda:None):
    """Write one immutable frame set. Later previews replace only the metadata."""
    path=Path(path)
    check()
    if previous is None:
        ref=write_indexed(path.with_name('frame-data.json'),dict(findings=value['findings']),seal=True)
    else:
        with previous._open():
            payload=previous.frame_payload
            ref=previous._record_index()['frame_payload']
            if path.parent!=payload.parent:
                os.link(payload,path.parent/payload.name)
    check()
    write_indexed(path,dict(value,findings=[]),frame_payload=ref)
    return ref


def update_fields(path,updates, *, destination=None):
    """Atomic metadata rewrite by byte copying, without decoding evidence."""
    from .result_store import ResultReader,RESERVED
    if RESERVED.intersection(updates) or 'findings' in updates:
        raise ValueError('metadata update cannot replace the evidence population')
    reader=ResultReader(path)
    path=Path(path) if destination is None else Path(destination)
    if reader.frame_payload is not None:
        metadata=reader.read_metadata()
        metadata.update(updates)
        if path==reader.path:
            write_frame_preview(path,metadata,previous=reader)
        else:
            path.parent.mkdir(parents=True,exist_ok=True)
            replace_frame_metadata(reader,path,dict(metadata,findings=None),lambda:None)
        return
    if reader.index_start is None or 'fields' not in reader._record_index():
        from .artifact_io import write_json
        value=reader.read();value.update(updates);return write_json(path,value)
    fields=reader._record_index()['fields']
    _rewrite_fields(reader,path,updates,[*fields,*(key for key in updates if key not in fields)])


def replace_frame_metadata(reader,path,result,check):
    """Keep only this publication's fields and the previous snapshot's immutable frame bytes."""
    from .result_store import RESERVED
    if RESERVED.intersection(result):raise ValueError('result storage requires an expanded result object')
    _rewrite_fields(reader.frame_reader(),path,{k:v for k,v in result.items() if k!='findings'},result,check)


def _rewrite_fields(reader,path,updates,keys,check=lambda:None):
    from .result_store import SCHEMA,STORAGE,ENCODER
    index=reader._record_index();temporary=path.with_suffix(path.suffix+'.tmp')
    retained=set(keys).difference(updates)
    fields={};paths=[location for location in index['paths'] if location[0] in retained]
    try:
        with reader._open() as source,temporary.open('wb',buffering=65536) as dest:
            def emit(value):dest.writelines(utf8_chunks(value,ENCODER))
            def copy(start,length):
                source.seek(start)
                while length:
                    check()
                    chunk=source.read(min(length,1024*1024))
                    if not chunk:raise ValueError('truncated result during metadata copy')
                    dest.write(chunk);length-=len(chunk)
            dest.write(b'{');emit(STORAGE);dest.write(b':');emit(dict(schema=SCHEMA,paths=[]))
            for key in keys:
                dest.write(b',');emit(key);dest.write(b':');start=dest.tell()
                if key in updates:emit(_pack_metadata(key,updates[key]))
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
