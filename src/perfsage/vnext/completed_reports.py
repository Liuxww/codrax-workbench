"""Read finalized case results from SQLite; no Trace IO or rule decisions."""
import json
import sqlite3
import hashlib
import zlib
from collections import OrderedDict
from threading import RLock
from pathlib import Path

from perfsage.native_unit import NativeUnitRejected
from .completed_frames import _digest, _read_uri
from .execution_control import check_cancelled
from .frame_card_records import SCHEMA


def case_summary(row):
    """Keep only the fields needed by aggregate, operation counts and native grouping."""
    from .external_report import _frame_summary
    from .frame_problem_index import problem_record
    page=row.get('frame_card')
    if not page:return row
    summary=dict(row,frame_card=_frame_summary(page))
    if row.get('metric_kind')=='jank' and row.get('count',1)>0:
        summary['_problem_record']=problem_record(row)
        # Agent grouping falls back to the card's own vsync, never the
        # scope-derived value used by the native problem index.
        if row.get('side')=='target':
            summary['frame_card']['target']['vsync_id']=page['target'].get('vsync_id')
    return summary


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

    def iter_records(self,index,*,summary=False,io_marks=False):
        """Stream final frame-page rows; never build an intermediate case JSON."""
        with self.lock:
            db,identity,saved=self._read_header(index)
        yield from self._iter_records(db,identity,saved['frame_order'],summary=summary,io_marks=io_marks)

    def read_case(self,index,fields):
        """Read case metadata and stream summary rows from the same verified header."""
        with self.lock:
            db,identity,saved=self._read_header(index)
            return self._metadata(saved,fields),self._case_records(index,db,identity,saved)

    def _has_projection(self,index,db,identity,*,deferred):
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='case_summary_v1'").fetchone():
            return False
        return db.execute('SELECT 1 FROM case_summary_v1 WHERE identity=? AND header=? AND deferred=?',
                          (identity,self.references[index]['header_sha256'],deferred)).fetchone() is not None

    def needs_inode_scan(self,index):
        """An indexed deferred unit had no inode keys, including chart annotations."""
        with self.lock:
            db,identity,_=self._read_header(index)
            return not self._has_projection(index,db,identity,deferred=True)

    def _case_records(self,index,db,identity,saved):
        cards=saved['analysis'].get('frame_card_schema')==SCHEMA
        order=saved['frame_order']
        if cards and self._has_projection(index,db,identity,deferred=self.io_paths is not None):
            check_cancelled(self.cancelled)
            data,digest=db.execute('SELECT data,digest FROM case_summary_v1 WHERE identity=?',(identity,)).fetchone()
            if hashlib.sha256(data).digest()!=digest:
                raise NativeUnitRejected('completed case summary checksum mismatch: '+saved['unit_identity'])
            records=json.loads(zlib.decompress(data))
            if len(records)!=len(order):raise NativeUnitRejected('completed case summary population is incomplete')
            for observation,row in zip(order,records):
                check_cancelled(self.cancelled)
                if row.get('observation_id')!=observation:
                    raise NativeUnitRejected('completed case summary order changed')
                yield row
            return
        # Legacy checkpoints and units with deferred inode names must apply
        # their display projection before selecting the native problem fields.
        for row in self._iter_records(db,identity,order,summary=True):
            yield case_summary(row) if cards else row

    def _iter_records(self,db,identity,order,*,summary,io_marks=False):
        position=0
        display=''
        display_only=summary and not io_marks and self.io_paths is not None and not any(self.io_paths.names.values())
        if summary:
            display=",json_remove(data,'$.frame_card.trace_evidence')"
            if io_marks:
                # Keep only the chart annotations needed to request display paths.
                display=(",json_replace(data,'$.frame_card.trace_evidence',json_object("
                    "'target',json_object('evidence_events',json_extract(data,'$.frame_card.trace_evidence.target.evidence_events')),"
                    "'baseline',json_object('evidence_events',json_extract(data,'$.frame_card.trace_evidence.baseline.evidence_events'))))")
        query='SELECT observation,data,digest'+display+' FROM frame_result WHERE identity=? ORDER BY ordinal'
        for values in db.execute(query,(identity,)):
            check_cancelled(self.cancelled)
            observation,raw,digest=values[:3]
            if position>=len(order) or observation!=order[position]:
                raise NativeUnitRejected('completed frame-page order changed')
            if _digest(raw)!=digest:raise NativeUnitRejected('completed case frame checksum mismatch: '+observation)
            row=json.loads(values[3] if summary else raw)
            if row.get('observation_id')!=observation:raise NativeUnitRejected('completed frame-page identity changed')
            position+=1
            if self.io_paths is None:
                yield row
            elif display_only:
                # With no inode mappings only display branches (notably blocker
                # IO objects) need enrichment. Keep both raw measurement trees
                # for version/operation evidence without walking them again.
                projected=self.io_paths.project_for_summary(row)
                card=row.get('frame_card') or {}
                for side in ('target','baseline'):
                    frame=card.get(side) or {}
                    if 'frame_analysis' in frame:
                        projected['frame_card'][side]['frame_analysis']=frame['frame_analysis']
                yield projected
            else:
                yield self.io_paths.project(row)
        if position!=len(order):raise NativeUnitRejected('completed frame-page population is incomplete')

    def _read_header(self,index):
        check_cancelled(self.cancelled)
        ref=self.references[index]
        if ref.get('schema')!='completed-frame-result-reference/1':
            raise NativeUnitRejected('completed report refuses legacy checkpoints')
        path=str(Path(ref['path']).resolve())
        db=self.connections.pop(path,None)
        if db is None:
            uri=_read_uri(path)
            # Verified closed CAS snapshots need no writable sidecars.
            if ref.get('sha256') and ref.get('bytes') is not None:
                uri+='&immutable=1'
            db=sqlite3.connect(uri,uri=True,check_same_thread=False)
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
        return db,identity,saved

    @staticmethod
    def _metadata(saved,fields):
        result={k:v for k,v in saved['analysis'].items() if not fields or k in fields}
        for key,value in (('analysis_fingerprint',saved['analysis_fingerprint']),
                ('source_identities',saved['receipt']['source_identities'])):
            if not fields or key in fields:result[key]=value
        return result

    def read(self,index,fields):
        with self.lock:
            db,identity,saved=self._read_header(index)
            result=self._metadata(saved,fields)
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
