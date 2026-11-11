"""Read finalized case results from SQLite; no Trace IO or rule decisions."""
import json
import sqlite3
from collections import OrderedDict
from threading import RLock
from pathlib import Path
from urllib.parse import quote

from perfsage.native_unit import NativeUnitRejected
from .completed_frames import _digest
from .execution_control import check_cancelled


class CompletedReportSource:
    """Bounded connection cache; each native read owns at most one case."""
    def __init__(self,references,cancelled,*,max_connections=8):
        if type(max_connections) is not int or max_connections<1:
            raise ValueError('completed reader connection limit must be a positive integer')
        self.references=references;self.cancelled=cancelled
        self.io_paths=None
        self.max_connections=max_connections
        self.connections=OrderedDict();self.lock=RLock()

    def __enter__(self):return self

    def __exit__(self,*args):
        for db in self.connections.values():db.close()
        self.connections.clear()

    def iter_records(self,index,*,summary=False):
        """Stream final frame-page rows; never build an intermediate case JSON."""
        self.read(index,['frame_card_schema']) # Verify and pin the exact header.
        ref=self.references[index]
        db=self.connections[str(Path(ref['path']).resolve())]
        saved=json.loads(db.execute('SELECT data FROM completed_unit WHERE identity=?',
            (ref['request_identity'],)).fetchone()[0])
        order=saved['frame_order'];position=0
        query=('SELECT observation,data,digest'+
            (",json_remove(data,'$.frame_card.trace_evidence')" if summary else '')+
            ' FROM frame_result WHERE identity=? ORDER BY ordinal')
        for values in db.execute(query,(ref['request_identity'],)):
            check_cancelled(self.cancelled)
            observation,raw,digest=values[:3]
            if position>=len(order) or observation!=order[position]:
                raise NativeUnitRejected('completed frame-page order changed')
            if _digest(raw)!=digest:raise NativeUnitRejected('completed case frame checksum mismatch: '+observation)
            row=json.loads(values[3] if summary else raw)
            if row.get('observation_id')!=observation:raise NativeUnitRejected('completed frame-page identity changed')
            position+=1
            yield self.io_paths.project(row) if self.io_paths is not None else row
        if position!=len(order):raise NativeUnitRejected('completed frame-page population is incomplete')

    def read(self,index,fields):
        with self.lock:
            check_cancelled(self.cancelled)
            ref=self.references[index]
            if ref.get('schema')!='completed-frame-result-reference/1':
                raise NativeUnitRejected('completed report refuses legacy checkpoints')
            path=str(Path(ref['path']).resolve())
            db=self.connections.pop(path,None)
            if db is None:
                # Keep Win32's extended prefix for long CAS paths. Percent
                # encoding makes its '?' a filename character, not a URI host
                # or query delimiter.
                uri=('file:'+quote(path,safe='/:') if path.startswith('\\\\?\\')
                     else Path(path).as_uri())
                # CAS descriptors carry the verified whole-file digest/size.
                # These closed snapshots have no live WAL; immutable avoids
                # creating -shm/-wal files beside a content-addressed object
                # (which can also exceed Win32's sidecar path limit).
                options='?mode=ro'
                if ref.get('sha256') and ref.get('bytes') is not None:
                    options+='&immutable=1'
                db=sqlite3.connect(uri+options,uri=True,check_same_thread=False)
                db.execute('BEGIN')
            self.connections[path]=db
            while len(self.connections)>self.max_connections:self.connections.popitem(last=False)[1].close()
            identity=ref['request_identity']
            unit=db.execute('SELECT data,digest FROM completed_unit WHERE identity=?',(identity,)).fetchone()
            if unit is None:raise NativeUnitRejected('completed case report header is not committed: '+ref['unit_identity'])
            data,digest=unit
            if _digest(data)!=digest or ref['header_sha256']!=digest:
                raise NativeUnitRejected('completed case report header checksum mismatch')
            saved=json.loads(data)
            if saved.get('unit_identity')!=ref['unit_identity']:
                raise NativeUnitRejected('completed case report unit identity mismatch')
            if (saved.get('analysis_fingerprint')!=ref['analysis_fingerprint'] or
                    (saved.get('receipt') or {}).get('source_identities')!=ref['source_identities']):
                raise NativeUnitRejected('completed case source/fingerprint header mismatch')
            analysis=saved['analysis']
            result={k:v for k,v in analysis.items() if not fields or k in fields}
            for key,value in (('analysis_fingerprint',saved['analysis_fingerprint']),
                    ('source_identities',saved['receipt']['source_identities'])):
                if not fields or key in fields:result[key]=value
            if not fields or 'findings' in fields:
                records={};wanted=set(saved['frame_order'])
                for observation,raw,sha in db.execute(
                        'SELECT observation,data,digest FROM frame_result WHERE identity=? ORDER BY ordinal',(identity,)):
                    check_cancelled(self.cancelled)
                    if observation not in wanted:continue
                    if _digest(raw)!=sha:raise NativeUnitRejected('completed case frame checksum mismatch: '+observation)
                    row=json.loads(raw)
                    if row.get('observation_id')!=observation:raise NativeUnitRejected('completed case frame identity mismatch')
                    records[observation]=row
                if wanted!=set(records):raise NativeUnitRejected('completed case report frame population is incomplete')
                result['findings']=[records[key] for key in saved['frame_order']]
            return result
