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
from .report_io_projection import project_io_files,_RAW_FILE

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
    def __init__(self,sources,cancelled):
        self.cancelled=cancelled
        self.files={row['source_id']:tuple(dict.fromkeys(row.get('io_map_files') or
            ([row['io_map_file']] if row.get('io_map_file') else []))) for row in sources}
        self.wanted=defaultdict(set);self.paths={};self.errors={};self.names={}
        self.summary=dict(files_scanned=0,requested=0,matched=0)

    def collect(self,records):
        for row in records:
            check_cancelled(self.cancelled)
            raw=row['raw_identity'];dev=str(raw['dev'])
            if dev=='0:0':continue
            key=(dev,_inode_key(raw['ino']))
            for path in self.files.get(row['source_id'],()):self.wanted[path].add(key)

    def collect_row(self,row):
        self.collect(row.get('io_path_requests',[]))
        # Existing final checkpoints retain dev/ino display evidence, but predate
        # the compact native IO plan. Read those facts without rerunning analysis.
        page=row.get('frame_card') or {}
        def visit(value,source_id):
            if isinstance(value,list):
                for item in value:visit(item,source_id)
            elif isinstance(value,dict):
                dev=value.get('dev');ino=value.get('ino_text')
                if ino is None:ino=value.get('ino')
                raw=value.get('file')
                match=_RAW_FILE.fullmatch(raw) if isinstance(raw,str) else None
                if match:dev,ino=match.groups()
                if dev is not None and ino is not None:
                    self.collect([dict(source_id=source_id,raw_identity=dict(dev=dev,ino=ino))])
                for key,item in value.items():
                    if key not in ('trace_evidence','preview'):visit(item,source_id)
        for side in ('target','baseline'):
            value=page.get(side)
            if isinstance(value,dict):
                source_id=value.get('source_id') or (row['source_id'] if side=='target' else None)
                visit(value,source_id)
        visit(page.get('difference_results'),row['source_id'])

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
        page=row.get('frame_card')
        if not page:return row
        page=dict(page)
        for side in ('target','baseline'):
            value=page.get(side)
            if isinstance(value,dict):
                source_id=value.get('source_id') or (row['source_id'] if side=='target' else None)
                page[side]=project_io_files(value,{},names=self.names.get(source_id,{}))
        # Difference conclusions belong to the target observation.
        for field in ('difference_results','problem_causes'):
            if field in page:
                page[field]=project_io_files(page[field],{},names=self.names.get(row['source_id'],{}))
        return dict(row,frame_card=page)
