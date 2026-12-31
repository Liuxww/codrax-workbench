"""Stream capture-owned auxiliary inputs for native-selected IO identities.

This is input/name projection, not IO selection or root-cause computation.
"""
from collections import defaultdict
from ijson.common import JSONError
import logging
from pathlib import Path
from time import perf_counter

from .execution_control import check_cancelled
from .io_converter import _inode_key
from .report_io_projection import project_io_display

LOG=logging.getLogger(__name__)


def _entries(path,wanted,cancelled,*,progress=None):
    import ijson
    from ijson.common import ObjectBuilder
    keys=[];key=None;builder=None;level=0;selected=None;started=False
    parsed_events=0
    check_cancelled(cancelled)
    next_cancel_check=perf_counter()+0.5
    cancel_events=0
    with Path(path).open('rb') as stream:
        if stream.read(3)!=b'\xef\xbb\xbf':stream.seek(0)
        for parsed_events,(event,value) in enumerate(ijson.basic_parse(stream),1):
            # The callback may open SQLite: poll by event count or elapsed time,
            # including while ObjectBuilder consumes a selected nested value.
            cancel_events+=1
            if cancel_events>=8192 or perf_counter()>=next_cancel_check:
                check_cancelled(cancelled)
                cancel_events=0
                next_cancel_check=perf_counter()+0.5
            if progress is not None and parsed_events%8192==0:
                progress.observe(dict(phase='scan',parsed_events=parsed_events,bytes_read=stream.tell()))
            if not started:
                if event!='start_map':raise ValueError('inode input must be a dev-to-inode JSON object')
                started=True
            if builder is not None:
                builder.event(event,value)
                if event in ('start_map','start_array'):level+=1
                elif event in ('end_map','end_array'):level-=1
                if level==0:
                    yield selected,builder.value
                    builder=None
                continue
            if event=='map_key':key=value;continue
            location=keys+[key] if key is not None else keys
            parts=location[1:] if location and location[0]=='files' else location
            identity=(str(parts[0]),_inode_key(parts[1])) if len(parts)==2 else None
            if identity in wanted and event not in ('end_map','end_array'):
                if event in ('start_map','start_array'):
                    selected=identity;builder=ObjectBuilder();builder.event(event,value);level=1
                else:yield identity,value
                key=None
                continue
            if event in ('start_map','start_array'):
                keys.append(key);key=None
                # The outer object has no key.
                if keys==[None]:keys.clear()
            elif event in ('end_map','end_array'):
                if keys:keys.pop()
                key=None
            else:key=None
        check_cancelled(cancelled)
        if progress is not None:
            progress.update(parsed_events=parsed_events,bytes_read=stream.tell())


class InodePaths:
    """One publication's requested keys and matched paths; no full inode map."""
    def __init__(self,sources,cancelled,*,by_source=False):
        self.cancelled=cancelled
        self.files={row['source_id']:tuple(dict.fromkeys(row.get('io_map_files') or
            ([row['io_map_file']] if row.get('io_map_file') else []))) for row in sources}
        self.by_source=by_source
        self.wanted=defaultdict(set);self.paths={};self.errors={};self.names={}
        self.summary=dict(files_scanned=0,requested=0,matched=0)

    def merge_requests(self,requests):
        for source,keys in requests.items():
            check_cancelled(self.cancelled)
            for path in self.files.get(source,()):self.wanted[path].update(keys)

    def _request(self,source,dev,ino):
        check_cancelled(self.cancelled)
        if self.by_source:
            if source is not None:self.wanted[source].add((dev,ino))
        else:
            for path in self.files.get(source,()):self.wanted[path].add((dev,ino))

    def collect(self,records):
        for row in records:
            raw=row['raw_identity'];dev=str(raw['dev'])
            if dev=='0:0':
                check_cancelled(self.cancelled)
                continue
            self._request(row['source_id'],dev,_inode_key(raw['ino']))

    def collect_row(self,row):
        self.collect(row.get('io_path_requests',[]))
        self._display_card(row,self._request,collect=True)

    def load(self,*,run_id=None):
        from .phase_progress import PhaseProgress
        started=perf_counter()
        for file_index,(path,wanted) in enumerate(self.wanted.items(),1):
            check_cancelled(self.cancelled)
            found={};conflicts=set()
            try:
                with PhaseProgress('inode_path_file',heartbeat_seconds=None,run_id=run_id,
                        phase='scan',file=path,file_index=file_index,total_files=len(self.wanted),
                        requested=len(wanted),parsed_events=0,bytes_read=0) as progress:
                    for key,value in _entries(path,wanted,self.cancelled,progress=progress):
                        if isinstance(value,dict):
                            value=next((value[k] for k in ('path','display_name','file_identity','normalized_key')
                                if isinstance(value.get(k),str) and value[k].strip()),None)
                        if not isinstance(value,str) or not value.strip():continue
                        if value=='/mnt' or value.startswith('/mnt/'):continue
                        if key in found and found[key]!=value:conflicts.add(key)
                        found[key]=value
                    progress.update(matched=len(found)-len(conflicts))
                for key in conflicts:found.pop(key,None)
                self.paths[path]=found
            except (OSError,ValueError,JSONError) as exc:
                self.errors[path]=str(exc)
                LOG.warning('stage=inode_path_extract status=failed file=%s reason=%s',path,exc)
            self.summary['files_scanned']+=1
        shared_names={}
        for source_id,files in self.files.items():
            if files in shared_names:
                self.names[source_id]=shared_names[files]
                continue
            if len(files)==1:
                self.names[source_id]=shared_names[files]=self.paths.get(files[0],{})
                continue
            names={};conflicts=set()
            for path in files:
                for key,value in self.paths.get(path,{}).items():
                    if key in names and names[key]!=value:conflicts.add(key)
                    names[key]=value
            for key in conflicts:names.pop(key,None)
            self.names[source_id]=names
            shared_names[files]=names
        self.summary.update(requested=sum(map(len,self.wanted.values())),
            matched=sum(map(len,self.paths.values())),errors=len(self.errors),elapsed_ms=round((perf_counter()-started)*1000,3))
        LOG.warning('stage=inode_path_extract status=completed %s',self.summary)

    def lookup(self,source_id,dev,ino):
        key=(str(dev),_inode_key(ino))
        values={self.paths[path][key] for path in self.files.get(source_id,())
                if key in self.paths.get(path,{})}
        return next(iter(values)) if len(values)==1 else None

    def project(self,row):
        """Enrich saved display branches; raw identities and measures stay intact."""
        return self._display_card(row,lambda source,dev,ino:self.names.get(source,{}).get((dev,ino)))

    def project_for_summary(self,row,*,blocking=True):
        """Keep blocker IO objects, skipping branches the case summary discards."""
        card=row.get('frame_card')
        if not card:return row
        page=dict(card)
        page.pop('trace_evidence',None)
        for side in ('target','baseline'):
            frame=page.get(side)
            if isinstance(frame,dict) and 'frame_analysis' in frame:
                page[side]={k:v for k,v in frame.items() if k!='frame_analysis'}
        trimmed=dict(row,frame_card=page)
        # During save no paths have been resolved. Only blocking chains
        # can add IO objects to the compact summary at this point.
        return self.project(trimmed) if blocking else trimmed

    def _display_card(self,row,resolve,*,collect=False):
        card=row.get('frame_card')
        if not card:return row
        page=dict(card)
        target_source=row['source_id']
        windows=card.get('trace_evidence') or {}
        chart_changes={}
        for side in ('target','baseline'):
            value=card.get(side)
            if not isinstance(value,dict):continue
            source=value.get('source_id') or (target_source if side=='target' else None)
            page[side]=project_io_display(value,resolve,source_id=source,deferred=True,collect=collect)
            window=windows.get(side) or {}
            marks=window.get('evidence_events')
            if marks:
                projected=project_io_display(marks,resolve,source_id=source,deferred=True,collect=collect,marks=True)
                if projected is not marks:chart_changes[side]=dict(window,evidence_events=projected)
        if chart_changes:page['trace_evidence']=dict(windows,**chart_changes)
        # The overview stores its own copy of the selected evidence before
        # deferred path resolution. Preserve the selection and its source.
        if heads:=card.get('ledger_heads'):
            page['ledger_heads']=dict(heads)
            for key in ('single','difference','baseline'):
                if heads.get(key):
                    source=(card.get('baseline') or {}).get('source_id') if key=='baseline' else target_source
                    page['ledger_heads'][key]=project_io_display(heads[key],resolve,source_id=source,
                                                                deferred=True,collect=collect)
        # Difference conclusions and key evidence belong to the target observation.
        for field in ('difference_results','problem_causes','key_evidence'):
            if field in card:
                page[field]=project_io_display(card[field],resolve,source_id=target_source,deferred=True,collect=collect)
        return row if collect else dict(row,frame_card=page)
