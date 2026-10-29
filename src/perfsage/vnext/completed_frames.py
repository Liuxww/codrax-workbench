"""Transactional completed frame results; no dependency-query continuation."""
import hashlib
import json
import sqlite3
from pathlib import Path
from contextlib import closing

from perfsage.native_unit import NativeUnitRejected
from .native_checkpoints import _request_identity, _execution_status
from .execution_control import check_cancelled


def _encode(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))


def _digest(value):
    return hashlib.sha256(value.encode('utf8')).hexdigest()


def load(run,request):
    path=Path(run)/'completed-frames.sqlite'
    if not path.is_file():return None,[]
    identity=_request_identity(request)
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('BEGIN')
        tables={row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'frame_result','completed_unit'}<=tables:return None,[]
        records={}
        for observation,data,digest in db.execute(
                'SELECT observation,data,digest FROM frame_result WHERE identity=? ORDER BY ordinal',(identity,)):
            if _digest(data)!=digest:raise NativeUnitRejected('completed frame result checksum mismatch: '+observation)
            row=json.loads(data)
            if row.get('observation_id')!=observation or type(row.get('frame_result_complete')) is not bool:
                raise NativeUnitRejected('completed frame result identity mismatch: '+observation)
            if row['frame_result_complete']:records[observation]=row
        unit=db.execute('SELECT data,digest FROM completed_unit WHERE identity=?',(identity,)).fetchone()
        def reusable_rows():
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
        return saved,reusable_rows()


def reference(run,request,outcome):
    return dict(schema='completed-frame-result-reference/1',unit_identity=request['unit_identity'],
                analysis_fingerprint=request['analysis_fingerprint'],request_identity=_request_identity(request),
                path=str(Path(run)/'completed-frames.sqlite'),frames=len(outcome['analysis']['findings']),
                reusable=str(_execution_status(outcome['analysis'])).lower() in ('succeeded','completed','pass') and
                    all(row.get('frame_result_complete') is True for row in outcome['analysis']['findings']),
                source_identities=outcome['receipt']['source_identities'],implementation=request['implementation'],
                frame_card_schema=outcome['analysis'].get('frame_card_schema'),
                header_sha256=_digest(_encode(dict(outcome,analysis={k:v for k,v in outcome['analysis'].items()
                    if k!='findings'},frame_order=[r['observation_id'] for r in outcome['analysis']['findings']]))))


def save(run,request,outcome,guard,cancelled):
    identity=_request_identity(request)
    path=Path(run)/'completed-frames.sqlite'
    analysis=outcome['analysis'];rows=analysis['findings'];order=[];seen=set()
    if analysis.get('frame_result_schema')!='completed-frame-results/1':
        raise NativeUnitRejected('native unit omitted completed frame results')
    check_cancelled(cancelled)
    with closing(sqlite3.connect(path,timeout=30)) as db:
        # Journal changes and schema creation are writes too. They must share
        # the existing cross-thread/process publication gate with row commits.
        with guard():
            check_cancelled(cancelled)
            db.execute('PRAGMA journal_mode=WAL')
            db.execute('PRAGMA synchronous=FULL')
            db.execute('CREATE TABLE IF NOT EXISTS frame_result ('
                'identity TEXT NOT NULL,observation TEXT NOT NULL,ordinal INTEGER NOT NULL,'
                'data TEXT NOT NULL,digest TEXT NOT NULL,PRIMARY KEY(identity,observation))')
            db.execute('CREATE TABLE IF NOT EXISTS completed_unit ('
                'identity TEXT PRIMARY KEY,data TEXT NOT NULL,digest TEXT NOT NULL)')
            db.commit()
        for ordinal,row in enumerate(rows):
            check_cancelled(cancelled)
            observation=row.get('observation_id')
            if not isinstance(observation,str) or not observation:
                raise NativeUnitRejected('native unit returned an invalid frame identity')
            if type(row.get('frame_result_complete')) is not bool:
                raise NativeUnitRejected('native unit omitted frame completion state')
            if observation in seen:raise NativeUnitRejected('duplicate completed frame identity')
            seen.add(observation)
            data=_encode(row)
            with guard():
                check_cancelled(cancelled)
                with db:db.execute('INSERT OR REPLACE INTO frame_result VALUES (?,?,?,?,?)',
                    (identity,observation,ordinal,data,_digest(data)))
            order.append(observation)
        with guard():
            check_cancelled(cancelled)
            with db:
                saved=dict(outcome,analysis={key:value for key,value in analysis.items() if key!='findings'},frame_order=order)
                data=_encode(saved)
                db.execute('INSERT OR REPLACE INTO completed_unit VALUES (?,?,?)',(identity,data,_digest(data)))
    return reference(run,request,outcome)


def committed_reference(run,request):
    """Recover a finished publication, including reported-but-unfinished frames."""
    path=Path(run)/'completed-frames.sqlite'
    if not path.is_file():return None
    identity=_request_identity(request)
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='completed_unit'").fetchone():return None
        item=db.execute('SELECT data,digest FROM completed_unit WHERE identity=?',(identity,)).fetchone()
    if item is None:return None
    data,digest=item
    if _digest(data)!=digest:raise NativeUnitRejected('completed frame metadata checksum mismatch')
    saved=json.loads(data)
    return dict(schema='completed-frame-result-reference/1',unit_identity=request['unit_identity'],
        analysis_fingerprint=request['analysis_fingerprint'],request_identity=identity,path=str(path),
        frames=len(saved['frame_order']),reusable=False,source_identities=saved['receipt']['source_identities'],
        implementation=request['implementation'],frame_card_schema=saved['analysis'].get('frame_card_schema'),header_sha256=digest)
