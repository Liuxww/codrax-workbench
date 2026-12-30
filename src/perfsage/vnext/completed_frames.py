"""Transactional completed frame results; no dependency-query continuation."""
import hashlib
import json
import sqlite3
import logging
import zlib
from pathlib import Path
from urllib.parse import quote
from contextlib import closing, nullcontext
from time import perf_counter, thread_time
from typing import Literal

from perfsage.memory_observation import MemoryObservation
from perfsage.native_unit import NativeUnitRejected
from perfsage.stage_cache_vnext import _native_path
from .native_checkpoints import _request_identity, _execution_status
from .execution_control import check_cancelled
from .frame_card_records import SCHEMA
from .task_publication import PublicationGate

LOG=logging.getLogger('perfsage.vnext')
_BATCH_ROWS=500
_BATCH_BYTES=4*1024*1024


def _commit_rows(db,rows,guard,cancelled):
    """Encode before this call; never wait for publication inside a transaction."""
    started=perf_counter();row_cancel_s=0.
    with guard():
        acquired=perf_counter()
        check_cancelled(cancelled)
        before_s=perf_counter()-acquired
        def checked():
            nonlocal row_cancel_s
            for row in rows:
                checking=perf_counter()
                check_cancelled(cancelled)
                row_cancel_s+=perf_counter()-checking
                yield row
        with db:
            inserting=perf_counter()
            # A replacement batch may be interrupted before the new header.
            # Never associate an old derived summary with the replacement.
            if rows[0][2]==0 and db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_summary_v1'").fetchone():
                db.execute('DELETE FROM case_summary_v1 WHERE identity=?',(rows[0][0],))
            db.executemany('INSERT OR REPLACE INTO frame_result VALUES (?,?,?,?,?)',checked())
            inserted=perf_counter()
            check_cancelled(cancelled)
            committing=perf_counter()
        commit_s=perf_counter()-committing
    held=perf_counter()-acquired
    waited=acquired-started
    if max(waited,held)>=1:
        LOG.warning('stage=completed_frames_batch rows=%d lock_wait_s=%.6f lock_hold_s=%.6f',
                    len(rows),waited,held)
    return waited,held,before_s+row_cancel_s+(committing-inserted),inserted-inserting-row_cancel_s,commit_s


def _encode(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))


def _digest(value):
    return hashlib.sha256(value.encode('utf8')).hexdigest()


def frame_text(data,observation):
    """Existing TEXT and per-card zlib BLOBs share the original JSON digest."""
    if isinstance(data,str):return data
    try:
        return zlib.decompress(data).decode('utf8')
    except (zlib.error,UnicodeDecodeError) as error:
        raise NativeUnitRejected('corrupt compressed frame result: '+observation) from error


def database_path(run,request):
    """Stable unit ownership without treating an external identity as a path."""
    from ..runtime_storage import artifact_directory
    return artifact_directory(run,'completed-frames',unit=request['unit_identity'])/(_digest(request['unit_identity'])+'.sqlite')


def _read_uri(path):
    # SQLite may open -wal/-shm even when the database path itself fits Win32's
    # limit. Use the same extended path as the writer, retaining read-only IO.
    value=_native_path(Path(path).resolve())
    uri=('file:'+quote(value,safe='/:') if value.startswith('\\\\?\\') else Path(value).as_uri())
    return uri+'?mode=ro'


def _read_path(run,request):
    path=database_path(run,request)
    legacy=Path(run)/'completed-frames.sqlite'
    return legacy if not Path(_native_path(path)).is_file() and Path(_native_path(legacy)).is_file() else path


def load(run,request,*,identity=None,tokens:Literal['all','partial','none']='all'):
    """Verify all rows. Only materialize skip tokens when the caller needs them."""
    path=_read_path(run,request)
    if not Path(_native_path(path)).is_file():return None,[]
    identity=identity or _request_identity(request)
    with closing(sqlite3.connect(_read_uri(path),uri=True)) as db:
        db.execute('BEGIN')
        tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'frame_result','completed_unit'}<=tables:return None,[]
        records={}
        for observation,data,digest in db.execute(
                'SELECT observation,data,digest FROM frame_result WHERE identity=? ORDER BY ordinal',(identity,)):
            data=frame_text(data,observation)
            if _digest(data)!=digest:raise NativeUnitRejected('completed frame result checksum mismatch: '+observation)
            row=json.loads(data)
            if row.get('observation_id')!=observation or type(row.get('frame_result_complete')) is not bool:
                raise NativeUnitRejected('completed frame result identity mismatch: '+observation)
            if row['frame_result_complete']:records[observation]=row
        unit=db.execute('SELECT data,digest FROM completed_unit WHERE identity=?',(identity,)).fetchone()
        def reusable_rows():
            if tokens=='none':return []
            if request.get('frame_cards_only'):
                from .frame_card_records import resume_row
                return [resume_row(row,request['manifest']) for row in records.values()]
            return list(records.values())
        if unit is None:return None,reusable_rows()
        data,digest=unit
        if _digest(data)!=digest:raise NativeUnitRejected('completed frame metadata checksum mismatch')
        saved=json.loads(data);order=saved.pop('frame_order')
        if str(_execution_status(saved['analysis'])).lower() not in ('succeeded','completed','pass'):
            return None,reusable_rows()
        if any(observation not in records for observation in order):return None,reusable_rows()
        saved['analysis']['findings']=[records[observation] for observation in order]
        return saved,reusable_rows() if tokens=='all' else []


def reference(run,request,outcome,*,identity=None):
    header=dict(outcome,analysis={k:v for k,v in outcome['analysis'].items() if k!='findings'},
                frame_order=[r['observation_id'] for r in outcome['analysis']['findings']])
    return _reference(request,outcome,_read_path(run,request),identity or _request_identity(request),_digest(_encode(header)))


def _reference(request,outcome,path,identity,header_sha256):
    return dict(schema='completed-frame-result-reference/1',unit_identity=request['unit_identity'],
                analysis_fingerprint=request['analysis_fingerprint'],request_identity=identity,
                path=str(path),frames=len(outcome['analysis']['findings']),
                reusable=str(_execution_status(outcome['analysis'])).lower() in ('succeeded','completed','pass') and
                    all(row.get('frame_result_complete') is True for row in outcome['analysis']['findings']),
                source_identities=outcome['receipt']['source_identities'],implementation=request['implementation'],
                frame_card_schema=outcome['analysis'].get('frame_card_schema'),
                header_sha256=header_sha256)


def save(run,request,outcome,guard,cancelled,identity=None):
    started=perf_counter()
    identity=identity or _request_identity(request)
    identity_s=perf_counter()-started
    path=database_path(run,request)
    # Only this unit owns its writer lock. The task publication gate is taken
    # last, for the fenced completion header; it never acquires a unit lock.
    unit_gate=PublicationGate(path.parent.parent,path.parent.name,filename=path.stem+'.lock')
    started=perf_counter()
    with unit_gate.hold():
        acquired=perf_counter()
        try:
            with getattr(guard,'lease_reads',nullcontext)():
                return _save_database(run,request,outcome,unit_gate.hold,guard,cancelled,identity,identity_s)
        finally:
            LOG.warning('stage=completed_frames_unit_writer unit=%s lock_wait_s=%.6f lock_hold_s=%.6f',
                        request['unit_identity'],acquired-started,perf_counter()-acquired)


def _save_database(run,request,outcome,guard,publication_guard,cancelled,identity,identity_s):
    obs=MemoryObservation('completed_frames_save',request['unit_identity'],full=False,timing=True)
    obs.mark('start')
    started=perf_counter();cpu_started=thread_time()
    encode_s=sqlite_s=row_cancel_s=batch_cancel_s=batch_insert_s=batch_commit_s=0.;encoded_bytes=0
    raw_s=raw_cpu=collect_s=collect_cpu=project_s=project_cpu=summary_s=summary_cpu=0.
    path=database_path(run,request)
    analysis=outcome['analysis'];rows=analysis['findings'];order=[];seen=set()
    if analysis.get('frame_result_schema')!='completed-frame-results/1':
        raise NativeUnitRejected('native unit omitted completed frame results')
    check_cancelled(cancelled)
    summaries=None
    paths=None
    has_maps=False;collected_rows=0
    cards=analysis.get('frame_card_schema')==SCHEMA
    if cards:
        from .completed_reports import case_summary
        sources=request['manifest']['sources']
        if any(s.get('io_map_deferred') or s.get('io_map_prepared') for s in sources):
            from .inode_paths import InodePaths
            paths=InodePaths(sources,cancelled,by_source=True)
            has_maps=any(paths.files.values())
        summaries=[]
    opening=perf_counter()
    with closing(sqlite3.connect(_native_path(path),timeout=30)) as db:
        connected=perf_counter()
        # Initialization and row commits share this unit's writer gate.
        with guard():
            check_cancelled(cancelled)
            pragma=perf_counter()
            db.execute('PRAGMA journal_mode=WAL')
            wal_done=perf_counter()
            # Results can be recomputed. WAL/NORMAL retains transactional
            # consistency without a durability sync on every frame batch.
            db.execute('PRAGMA synchronous=NORMAL')
            sync_done=perf_counter()
            db.execute('BEGIN')
            db.execute('CREATE TABLE IF NOT EXISTS frame_result ('
                'identity TEXT NOT NULL,observation TEXT NOT NULL,ordinal INTEGER NOT NULL,'
                'data TEXT NOT NULL,digest TEXT NOT NULL,PRIMARY KEY(identity,observation))')
            # Stream in publication order without sorting full cards into a temporary B-tree.
            db.execute('CREATE INDEX IF NOT EXISTS frame_result_order ON frame_result(identity,ordinal)')
            db.execute('CREATE TABLE IF NOT EXISTS completed_unit ('
                'identity TEXT PRIMARY KEY,data TEXT NOT NULL,digest TEXT NOT NULL)')
            db.commit()
        initialized=perf_counter()
        obs.mark('schema_ready')
        batch=[];batch_bytes=0;commits=0;max_wait=0.;max_hold=0.
        def flush():
            nonlocal batch_bytes,commits,max_wait,max_hold,sqlite_s,batch_cancel_s,batch_insert_s,batch_commit_s
            if not batch:return
            writing=perf_counter()
            waited,held,cancel_s,insert_s,commit_s=_commit_rows(db,batch,guard,cancelled)
            sqlite_s+=perf_counter()-writing
            batch_cancel_s+=cancel_s;batch_insert_s+=insert_s;batch_commit_s+=commit_s
            commits+=1;max_wait=max(max_wait,waited);max_hold=max(max_hold,held)
            batch.clear();batch_bytes=0
        for ordinal,row in enumerate(rows):
            checking=perf_counter()
            check_cancelled(cancelled)
            row_cancel_s+=perf_counter()-checking
            observation=row.get('observation_id')
            if not isinstance(observation,str) or not observation:
                raise NativeUnitRejected('native unit returned an invalid frame identity')
            if type(row.get('frame_result_complete')) is not bool:
                raise NativeUnitRejected('native unit omitted frame completion state')
            if observation in seen:raise NativeUnitRejected('duplicate completed frame identity')
            seen.add(observation)
            encoding=perf_counter();cpu=thread_time()
            data=_encode(row);encoded=data.encode('utf8')
            size=len(encoded);checksum=hashlib.sha256(encoded).hexdigest()
            # Compress before entering the writer gate. Keep batch and resume
            # boundaries based on the original UTF-8 bytes, including on retry.
            if cards and size>=4096:
                packed=zlib.compress(encoded,1)
                if len(packed)<size:data=packed
                del packed
            # Every display lookup needs either a dev field or a literal
            # ' ino ' in a saved label. Keep native requests independently.
            collect=has_maps and (row.get('io_path_requests') or b' ino ' in encoded or b'"dev":' in encoded)
            blocking=paths is not None and summaries is not None and b'"blocking_chain":' in encoded
            del encoded
            raw_cpu+=thread_time()-cpu;raw_s+=perf_counter()-encoding
            # Only a source with a map can require deferred lookup. Collect from
            # the unabridged card, including chart annotations and both sides.
            if collect:
                collecting=perf_counter();cpu=thread_time()
                paths.collect_row(row)
                collected_rows+=1
                collect_cpu+=thread_time()-cpu;collect_s+=perf_counter()-collecting
                if paths.wanted:summaries=None
            if summaries is not None:
                projected=row
                if paths is not None:
                    projecting=perf_counter();cpu=thread_time()
                    projected=paths.project_for_summary(row,blocking=blocking)
                    project_cpu+=thread_time()-cpu;project_s+=perf_counter()-projecting
                summarizing=perf_counter();cpu=thread_time()
                summaries.append(case_summary(projected))
                summary_cpu+=thread_time()-cpu;summary_s+=perf_counter()-summarizing
            encode_s+=perf_counter()-encoding;encoded_bytes+=size
            if batch and batch_bytes+size>_BATCH_BYTES:flush()
            batch.append((identity,observation,ordinal,data,checksum))
            batch_bytes+=size
            order.append(observation)
            if len(batch)>=_BATCH_ROWS or batch_bytes>=_BATCH_BYTES:flush()
        flush()
        obs.mark('rows_committed')
        encoding_header=perf_counter()
        saved=dict(outcome,analysis={key:value for key,value in analysis.items() if key!='findings'},frame_order=order)
        data=_encode(saved);digest=_digest(data)
        packing=perf_counter();cpu=thread_time()
        # Reuse the header-bound projection slot and its batch invalidation.
        # Mode 2 stores only the requested keys. Older readers miss it and
        # correctly project the raw rows after resolving their own mappings.
        mode=int(paths is not None)
        if paths is not None and paths.wanted:
            mode=2
            summaries={source:sorted(keys) for source,keys in paths.wanted.items()}
        compact=zlib.compress(_encode(summaries).encode('utf8'),1) if summaries is not None else None
        pack_cpu=thread_time()-cpu
        header_encoded=perf_counter()
        obs.mark('header_encoded')
        # Row batches use SQLite's standard auto-checkpoint. Keep the final
        # header's checkpoint/connection close outside the task's fence.
        db.execute('PRAGMA wal_autocheckpoint=0')
        # This unit's exclusive writer is already held. Prepare the invisible
        # header before taking the task fence, so SQL preparation/write waits
        # cannot block cancellation. A rejected fence rolls the header back.
        header_started=perf_counter()
        with db:
            db.execute('INSERT OR REPLACE INTO completed_unit VALUES (?,?,?)',(identity,data,digest))
            if compact is not None:
                db.execute('CREATE TABLE IF NOT EXISTS case_summary_v1 (identity TEXT PRIMARY KEY,'
                           'header TEXT NOT NULL,deferred INTEGER NOT NULL,data BLOB NOT NULL,digest BLOB NOT NULL)')
                db.execute('INSERT OR REPLACE INTO case_summary_v1 VALUES (?,?,?,?,?)',
                           (identity,digest,mode,compact,hashlib.sha256(compact).digest()))
            header_prepared=perf_counter()
            publication_cpu=thread_time()
            with publication_guard():
                publication_acquired=perf_counter()
                check_cancelled(cancelled)
                commit_started=perf_counter()
                db.commit()
                committed=perf_counter()
            publication_released=perf_counter()
        publication_held=publication_released-publication_acquired
        LOG.warning('stage=completed_frames_commit unit=%s rows=%d transactions=%d '
                    'max_lock_wait_s=%.6f max_lock_hold_s=%.6f '
                    'publication_lock_wait_s=%.6f publication_lock_hold_s=%.6f '
                    'header_prepare_s=%.6f cancellation_check_s=%.6f header_commit_s=%.6f '
                    'publication_release_s=%.6f publication_thread_cpu_s=%.6f layout=unit',
                    request['unit_identity'],len(order),commits,max_wait,max_hold,
                    publication_acquired-header_prepared,publication_held,
                    header_prepared-header_started,commit_started-publication_acquired,
                    committed-commit_started,publication_released-committed,thread_time()-publication_cpu)
        closing_started=perf_counter()
    closed=perf_counter()
    total_cpu=thread_time()-cpu_started
    obs.mark('closed')
    LOG.warning('stage=completed_frames_projection unit=%s rows=%d has_maps=%s '
                'raw_encode_s=%.6f raw_encode_thread_cpu_s=%.6f '
                'collect_s=%.6f collect_thread_cpu_s=%.6f project_s=%.6f project_thread_cpu_s=%.6f '
                'summary_s=%.6f summary_thread_cpu_s=%.6f pack_s=%.6f pack_thread_cpu_s=%.6f collected_rows=%d',
                request['unit_identity'],len(order),has_maps,raw_s,raw_cpu,collect_s,collect_cpu,
                project_s,project_cpu,summary_s,summary_cpu,header_encoded-packing,pack_cpu,collected_rows)
    LOG.warning('stage=completed_frames_init unit=%s identity_s=%.6f connect_s=%.6f guard_check_s=%.6f '
                'wal_s=%.6f synchronous_s=%.6f schema_commit_s=%.6f header_encode_s=%.6f header_chars=%d summary_bytes=%d',
                request['unit_identity'],identity_s,connected-opening,pragma-connected,
                wal_done-pragma,sync_done-wal_done,initialized-sync_done,header_encoded-encoding_header,len(data),len(compact or b''))
    LOG.warning('stage=completed_frames_io unit=%s rows=%d encoded_bytes=%d encode_s=%.6f '
                'row_cancel_checks=%d row_cancel_check_s=%.6f batch_cancel_checks=%d batch_cancel_check_s=%.6f '
                'cancel_check_s=%.6f batch_insert_s=%.6f batch_commit_s=%.6f '
                'batch_write_s=%.6f close_checkpoint_s=%.6f total_s=%.6f thread_cpu_s=%.6f',
                request['unit_identity'],len(order),encoded_bytes,encode_s,
                len(order),row_cancel_s,len(order)+2*commits,batch_cancel_s,
                row_cancel_s+batch_cancel_s,batch_insert_s,batch_commit_s,sqlite_s,
                closed-closing_started,closed-started,total_cpu)
    return _reference(request,outcome,path,identity,digest)


def committed_reference(run,request,*,identity=None,require_complete=False):
    """Recover a finished publication, including reported-but-unfinished frames."""
    path=_read_path(run,request)
    if not Path(_native_path(path)).is_file():return None
    identity=identity or _request_identity(request)
    with closing(sqlite3.connect(_read_uri(path),uri=True)) as db:
        db.execute('BEGIN')
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='completed_unit'").fetchone():return None
        item=db.execute('SELECT data,digest FROM completed_unit WHERE identity=?',(identity,)).fetchone()
        if item is None:return None
        data,digest=item
        if _digest(data)!=digest:raise NativeUnitRejected('completed frame metadata checksum mismatch')
        saved=json.loads(data)
        if require_complete:
            # A successful header can include unfinished frames. Only a projection
            # committed with that header can prove completion without decoding cards.
            if str(_execution_status(saved['analysis'])).lower() not in ('succeeded','completed','pass'):return None
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='case_summary_v1'").fetchone():return None
            projection=db.execute('SELECT data,digest FROM case_summary_v1 WHERE identity=? AND header=? '
                                  'AND deferred IN (0,1)',(identity,digest)).fetchone()
            if not projection:return None
            packed,checksum=projection
            if hashlib.sha256(packed).digest()!=checksum:
                raise NativeUnitRejected('completed case summary checksum mismatch: '+request['unit_identity'])
            rows=json.loads(zlib.decompress(packed))
            if ([row['observation_id'] for row in rows]!=saved['frame_order'] or
                    not all(row.get('frame_result_complete') is True for row in rows)):return None
            observations=db.execute('SELECT observation FROM frame_result WHERE identity=? ORDER BY ordinal',(identity,))
            if [row[0] for row in observations]!=saved['frame_order']:return None
    return dict(schema='completed-frame-result-reference/1',unit_identity=request['unit_identity'],
        analysis_fingerprint=request['analysis_fingerprint'],request_identity=identity,path=str(path),
        frames=len(saved['frame_order']),reusable=require_complete,source_identities=saved['receipt']['source_identities'],
        implementation=request['implementation'],frame_card_schema=saved['analysis'].get('frame_card_schema'),header_sha256=digest)
