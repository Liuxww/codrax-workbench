"""Indexed evidence, independent of analysis and presentation.

Derived evidence lists and frame ledgers are pooled. Mutable analysis callers explicitly
materialize independent records; read-only callers can select top-level fields
or observations without decoding the whole evidence population. A result file
is self-contained for archive, copy and restoration. During progressive
publication only, metadata revisions may share a sealed sibling frame set.
"""
import json
import os
from pathlib import Path
import re
from contextlib import contextmanager,nullcontext
from io import TextIOWrapper
from collections import OrderedDict
from collections.abc import Sequence
from threading import Lock

SCHEMA='codrax-result-evidence/1'
PREVIEW='codrax-frame-preview/1'
STORAGE='_codrax_storage'
POOL='_codrax_pool'
INDEX='_codrax_index'
FOOTER='_codrax_index_start'
RESERVED=frozenset((STORAGE,POOL,INDEX,FOOTER))
SCOPE_FIELDS=frozenset(('evidence_refs','local_trace','trace_path','start_ns','end_ns',
                        'start_ms','end_ms','thread_id','source_id'))
ENCODER=json.JSONEncoder(ensure_ascii=False,separators=(',',':'))


class _ResultSpan:
    """Borrow a single indexed value without copying its bytes into memory."""
    def __init__(self,stream,start,length,suffix=b''):
        self.stream=stream;self.remaining=length;self.suffix=suffix;stream.seek(start)

    def read(self,size=-1):
        if size<0:size=self.remaining+len(self.suffix)
        requested=min(size,self.remaining);value=self.stream.read(requested)
        self.remaining-=len(value)
        if requested and not value:raise ValueError('truncated result evidence record')
        if not self.remaining and len(value)<size:
            count=size-len(value);value+=self.suffix[:count];self.suffix=self.suffix[count:]
        return value


def _scope_projection(stream,*,paths=(),pooled=None,indexed=False,field_value=None,frames_root=None):
    """ijson projection only: retain scope fields and their logical DFS order.

    Empty unrelated subtrees are discarded immediately. Dictionary child slots
    also preserve JSON's last-value/first-key-position duplicate-key behavior.
    Reference tags are interpreted only at declared storage paths.
    """
    import ijson
    from ijson.common import ObjectBuilder
    from decimal import Decimal
    locations=None if paths is None else set(map(tuple,paths))
    frames=[];captures=[];root=None;root_kind=None;metadata=None;saw_metadata=False
    visited=set();pool_found=False

    def assign(parent,node,raw):
        if parent['kind']=='map':parent['children'][parent['key']]=node
        else:
            if node is not None:parent['children'].append(node)
            if parent['tag'] and parent['count']<2:parent['raw'].append(raw)
            parent['count']+=1

    def finish(frame):
        if frame['path']==('findings',) and frames_root is not None:
            return frames_root()
        if frame['tag']:
            if frame['count']!=2 or type(frame['raw'][0]) is not int:
                raise ValueError('invalid result evidence reference')
            tag,value=frame['raw']
            if tag==1:
                if type(value) is not int:raise ValueError('invalid result evidence reference')
                return pooled(value)
            if tag!=0:raise ValueError('invalid result evidence reference')
        children=(list(frame['children'].values()) if frame['kind']=='map' else frame['children'])
        children=[child for child in children if child is not None]
        descriptor=frame['fields'] if not frame['ignored'] and any(
            key in frame['fields'] for key in ('evidence_refs','local_trace','trace_path')) else None
        return (descriptor,children) if descriptor is not None or children else None

    for event,value in ijson.basic_parse(stream,use_float=False):
        if isinstance(value,Decimal):value=float(value)
        if frames and frames[-1]['pool_root'] and event!='end_array':
            raise ValueError('invalid result evidence pool start')
        for capture in captures:capture['builder'].event(event,value)
        if event=='map_key':
            frame=frames[-1];frame['key']=value
            frame['children'].setdefault(value,None)
            continue
        parent=frames[-1] if frames else None
        if event in ('start_map','start_array'):
            if parent is None:path=();root_kind=event
            else:path=parent['path']+((parent['key'] if parent['kind']=='map' else parent['count']),)
            ignored=bool(parent and (parent['ignored'] or indexed and len(frames)==1 and parent['key'] in RESERVED))
            if parent and parent['kind']=='map' and (parent['key'] in SCOPE_FIELDS or
                    len(frames)==1 and parent['key']==STORAGE):
                builder=ObjectBuilder();builder.event(event,value)
                captures.append(dict(depth=len(frames)+1,builder=builder,parent=parent,key=parent['key']))
            if parent and parent['encoded'] and event!='start_array':
                raise ValueError('invalid result evidence reference')
            if locations is not None and path in locations:
                if event!='start_array':raise ValueError('invalid result evidence path')
                visited.add(path)
            pool_root=bool(indexed and len(frames)==1 and parent['key']==POOL)
            if pool_root:
                if event!='start_array':raise ValueError('invalid result evidence pool')
                pool_found=True
            frames.append(dict(kind='map' if event=='start_map' else 'array',path=path,key=None,count=0,
                               fields={},children={} if event=='start_map' else [],ignored=ignored,
                               encoded=event=='start_array' and locations is not None and path in locations,
                               tag=bool(parent and parent['encoded']),raw=[],pool_root=pool_root))
        elif event in ('end_map','end_array'):
            for capture in list(captures):
                if capture['depth']==len(frames):
                    target=capture['parent'];key=capture['key'];saved=capture['builder'].value
                    if field_value is not None:saved=field_value(target['path']+(key,),saved)
                    if capture['depth']==2 and key==STORAGE:
                        metadata=saved;saw_metadata=True
                        if locations is None:
                            locations=_scope_paths(metadata.get('paths')) if isinstance(metadata,dict) else set()
                    elif not target['ignored']:target['fields'][key]=saved
                    captures.remove(capture)
            frame=frames.pop();node=finish(frame)
            if frames:assign(frames[-1],node,frame['kind'])
            else:root=node
        else:
            if parent is None:root_kind=event;continue
            if parent['encoded']:raise ValueError('invalid result evidence reference')
            path=parent['path']+((parent['key'] if parent['kind']=='map' else parent['count']),)
            if locations is not None and path in locations:raise ValueError('invalid result evidence path')
            if parent['kind']=='map':
                key=parent['key']
                if key in SCOPE_FIELDS and not parent['ignored']:parent['fields'][key]=value
                if len(frames)==1 and key==STORAGE:metadata=value;saw_metadata=True
            assign(parent,None,value)
    if indexed and not pool_found:raise ValueError('missing result evidence pool')
    if locations is not None and visited!=locations:raise ValueError('invalid result evidence path')
    return root,root_kind,metadata,saw_metadata


def _scope_paths(paths):
    if not isinstance(paths,list):raise ValueError('invalid result evidence paths')
    result=set()
    for path in paths:
        if (not isinstance(path,list) or not path or any(type(key) not in (str,int) for key in path)
                or path[0] in RESERVED):raise ValueError('invalid result evidence path')
        if tuple(path) in result:raise ValueError('duplicate result evidence path')
        result.add(tuple(path))
    return result


def _clone_json(value):
    # Parsed JSON has only dict/list containers. Reuse immutable strings and
    # numbers; generic deepcopy's memo/type dispatch and JSON reparsing are unnecessary.
    if isinstance(value,dict):return {key:_clone_json(child) for key,child in value.items()}
    if isinstance(value,list):return [_clone_json(child) for child in value]
    return value


def _json_events(stream):
    """Keep arbitrary-width JSON integers and json.load-compatible floats."""
    import ijson
    from decimal import Decimal
    # use_float=True also narrows integers in the YAJL backend (on Windows,
    # uint64 native fingerprints can overflow even when the field is skipped).
    for prefix,event,value in ijson.parse(stream,use_float=False):
        yield prefix,event,float(value) if isinstance(value,Decimal) else value


def write_result(path,value):
    from .result_writer import write_indexed
    return write_indexed(path,value)

def _expand_operation_gaps(result):
    for report in (result.get('platform_reports') or {}).values():
        _expand_operation_gaps(report)
    overview=result.get('overview')
    if not isinstance(overview,dict):return result
    for row in (overview.get('operation_comparison') or {}).get('rows') or ():
        ledger=(row.get('operation_evidence') or {}).get('comparison_ledger') or {}
        gaps=ledger.get('gaps') or {}
        stored=gaps.get('targeted_resources')
        if isinstance(stored,list) and stored[:1]==['operation-gaps/1']:
            _,patterns,references=stored
            windows={}
            for identity,code in references.items():
                if type(code) is not int or not 0<=code<len(patterns):
                    raise ValueError('invalid operation gap reference')
                windows[identity]=dict(patterns[code])
            gaps['targeted_resources']=windows
    return result


class ResultReadBudgetExceeded(ValueError):
    """A bounded read stopped before opening the next saved record."""


class ResultReader:
    """Read-only selection capability; never keep raw Trace or mutable globals."""
    def __init__(self,path,*,max_indexed_bytes=None,charge_read=None):
        self.path=Path(path)
        self._remaining=max_indexed_bytes
        self._charge_read=charge_read
        with self.path.open('rb') as stream:
            self.identity=self._identity(os.fstat(stream.fileno()))
            stream.seek(0,2);self.size=stream.tell()
            stream.seek(max(0,self.size-100));self._charge(min(self.size,100));tail=stream.read()
            self._preview=b'"_codrax_preview":true},"_codrax_index_start":' in tail
        match=re.search(rb',"_codrax_index_start":"([0-9]{20})"}\s*$',tail)
        self.index_start=int(match.group(1)) if match else None
        self._index=None
        self._frames=None
        self._frame_identity=None
        self._blobs=OrderedDict();self._blob_bytes=0
        self._finding_positions=None;self._finding_paths=None
        self._position_paths=None

    def _charge(self,length):
        if self._remaining is not None:
            if length>self._remaining:
                raise ResultReadBudgetExceeded('已保存结果的偏移表或候选证据超过本次读取预算。')
        if self._charge_read:self._charge_read(length)
        if self._remaining is not None:self._remaining-=length

    @staticmethod
    def _identity(stat):
        return stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns

    @contextmanager
    def _open(self):
        with self.path.open('rb') as stream:
            if self._identity(os.fstat(stream.fileno()))!=self.identity:
                raise ValueError('result changed during evidence read')
            yield stream

    def has_field(self,name):
        if self.index_start is not None and 'fields' in self._record_index():
            return name in self._record_index()['fields']
        try:import ijson
        except ImportError:
            with self._open() as stream:return name in json.load(stream)
        with self._open() as stream:
            for prefix,event,value in _json_events(stream):
                if prefix=='' and event=='map_key' and value==name:return True
                if prefix=='' and event=='map_key' and value==POOL and self.index_start is not None:return False
        return False

    def read_scalar_header(self, keys):
        """Read an ordered producer header, or leave unknown layouts to read()."""
        from io import BytesIO
        from ijson.common import JSONError

        with self._open() as stream:
            header = stream.read(65536)
        values = {}
        remaining = iter(keys)
        expected = next(remaining)
        try:
            for prefix, event, value in _json_events(BytesIO(header)):
                if prefix == '' and event == 'map_key' and value not in (expected, STORAGE):
                    return None
                if prefix != expected:
                    continue
                if event not in ('string', 'number', 'boolean', 'null'):
                    return None
                values[expected] = value
                expected = next(remaining, None)
                if expected is None:
                    return values
        except JSONError:
            # The bounded prefix may end inside a token in an older layout.
            pass
        return None

    def _skeleton(self,keys,exclude=()):
        try:import ijson
        except ImportError:
            with self._open() as stream:result=json.load(stream)
            return {key:value for key,value in result.items() if key not in exclude and (keys is None or key in keys or key==STORAGE)}
        from ijson.common import ObjectBuilder
        selected=None if keys is None else set(keys)
        result={};current=None;builder=None
        with self._open() as stream:
            for prefix,event,value in _json_events(stream):
                if prefix=='' and event=='map_key':
                    if builder is not None:result[current]=builder.value
                    current=value
                    if current==POOL and self.index_start is not None:break
                    builder=ObjectBuilder() if current not in exclude and (selected is None or current in selected or current==STORAGE) else None
                elif prefix=='' and event in ('start_map','end_map'):
                    if event=='end_map' and builder is not None:result[current]=builder.value
                elif builder is not None:builder.event(event,value)
        return result

    def _record_index(self):
        if self._index is None:
            if self.index_start is None or not 0<=self.index_start<self.size:
                raise ValueError('invalid result evidence index')
            with self._open() as stream:
                stream.seek(self.index_start)
                self._charge(self.size-self.index_start)
                index=json.JSONDecoder().raw_decode(stream.read().decode('utf8'))[0]
            if (not isinstance(index,dict) or not isinstance(index.get('records'),list)
                    or index.get('schema',SCHEMA) not in (SCHEMA,PREVIEW)
                    or type(index.get('pool_start')) is not int
                    or not 0<=index['pool_start']<=self.index_start):
                raise ValueError('invalid result evidence index')
            if self._preview!=(index.get('schema')==PREVIEW):
                raise ValueError('invalid frame preview footer')
            if self._preview:
                ref=index.get('frame_payload')
                if (not isinstance(ref,dict) or not isinstance(ref.get('sha256'),str)
                        or not re.fullmatch('[0-9a-f]{64}',ref['sha256'])
                        or type(ref.get('bytes')) is not int or ref['bytes']<=0
                        or type(ref.get('count')) is not int or ref['count']<0
                        or index.get('findings')!=[] or 'findings' not in index.get('fields',{})):
                    raise ValueError('invalid frame preview reference')
            self._index=index
        return self._index

    @property
    def frame_payload_name(self):
        if not self._preview:return None
        return 'frame-data-'+self._record_index()['frame_payload']['sha256']+'.json'

    @property
    def frame_payload(self):
        name=self.frame_payload_name
        if name is None:return None
        path=self.path.with_name(name)
        stat=path.stat()
        if path.is_symlink() or stat.st_size!=self._index['frame_payload']['bytes']:
            raise ValueError('invalid frame preview payload')
        identity=self._identity(stat)
        if self._frame_identity is not None and identity!=self._frame_identity:
            raise ValueError('result changed during evidence read')
        self._frame_identity=identity
        return path

    def release_frame_index(self):
        """Keep the pinned generation, free the large offset table before rendering."""
        self._frames=None

    def verify_frame_payload(self,*,check=lambda:None):
        """Verify transport integrity once at an import or publication boundary."""
        import hashlib
        path=self.frame_payload
        if path is None:return
        digest=hashlib.sha256()
        with self.frame_reader()._open() as stream:
            self._charge(self._index['frame_payload']['bytes'])
            while chunk:=stream.read(1024*1024):
                check()
                digest.update(chunk)
        if digest.hexdigest()!=self._index['frame_payload']['sha256']:
            raise ValueError('frame preview payload checksum mismatch')

    def frame_reader(self):
        """Share the caller's read budget and never follow a chain of references."""
        if self._frames is not None:return self._frames
        path=self.frame_payload
        if path is None:return self
        charge=self._charge if self._remaining is not None or self._charge_read else None
        frames=ResultReader(path,charge_read=charge)
        index=frames._record_index()
        if (frames.identity!=self._frame_identity or index.get('schema')!=SCHEMA or list(index['fields'])!=['findings']
                or len(index['findings'])!=self._index['frame_payload']['count']):
            raise ValueError('invalid frame preview population')
        self._frames=frames
        return frames

    def _hydrate(self,result,paths):
        index=self._record_index()
        with self._open() as stream:
            for location in paths:
                if not location or location[0] not in result:continue
                target=result
                for key in location[:-1]:target=target[key]
                blobs=[]
                for tag,value in target[location[-1]]:
                    if type(tag) is not int:raise ValueError('invalid result evidence reference')
                    if tag==0:
                        blobs.append(ENCODER.encode(value).encode('utf8'));continue
                    if tag!=1 or type(value) is not int or not 0<=value<len(index['records']):
                        raise ValueError('invalid result evidence reference')
                    start,length=index['records'][value]
                    if (type(start) is not int or type(length) is not int or length<1
                            or start<index['pool_start'] or start+length>self.index_start):
                        raise ValueError('invalid result evidence bounds')
                    blob=self._blobs.pop(value,None)
                    if blob is None:
                        self._charge(length)
                        stream.seek(start);blob=stream.read(length)
                    else:self._blob_bytes-=len(blob)
                    if len(blob)<=2*1024*1024:
                        self._blobs[value]=blob;self._blob_bytes+=len(blob)
                        while self._blob_bytes>2*1024*1024:
                            _,removed=self._blobs.popitem(last=False);self._blob_bytes-=len(removed)
                    blobs.append(blob)
                # One C JSON parse per list, not one Python parser call per event.
                rows=json.loads(b'['+b','.join(blobs)+b']')
                if any(tag==1 and not isinstance(row,dict) for (tag,_),row in zip(target[location[-1]],rows)):
                    raise ValueError('invalid result evidence record')
                if location[-1]=='frame_attribution':
                    rows, = rows
                target[location[-1]]=rows
        return result
    def _field_bounds(self,span):
        start,length=span
        if (type(start) is not int or type(length) is not int or start<0 or length<1
                or start+length>self.index_start):
            raise ValueError('invalid result field bounds')
        return start,length

    def _read_span(self,stream,span):
        start,length=self._field_bounds(span)
        self._charge(length)
        stream.seek(start)
        return json.loads(stream.read(length))

    def read_projection(self,paths,*,check):
        """Select scalar JSON paths for an offline index, skipping unrelated subtrees."""
        from ijson.common import ObjectBuilder
        selected={''}
        for path in paths:
            parts=path.split('.')
            selected.update('.'.join(parts[:i]) for i in range(1,len(parts)+1))
        builder=ObjectBuilder()

        def collect(source,prefix):
            for i,(key,event,value) in enumerate(_json_events(source)):
                if i%8192==0:check()
                full=prefix+'.'+key if prefix and key else prefix or key
                if full not in selected:continue
                if event=='map_key' and (full+'.'+value if full else value) not in selected:continue
                builder.event(event,value)

        fields=self._record_index().get('fields') if self.index_start is not None else None
        with self._open() as stream:
            if fields is None:
                self._charge(self.size)
                collect(stream,'')
            else:
                builder.event('start_map',None)
                for key,span in fields.items():
                    if key in selected:
                        start,length=self._field_bounds(span)
                        builder.event('map_key',key)
                        if key=='findings' and self.frame_reader() is not self:
                            frames=self._frames
                            start,length=frames._field_bounds(frames._record_index()['fields'][key])
                            self._charge(length)
                            with frames._open() as payload:collect(_ResultSpan(payload,start,length),key)
                        else:
                            self._charge(length)
                            collect(_ResultSpan(stream,start,length),key)
                builder.event('end_map',None)
        return builder.value

    def iter_source_headers(self, *, include_trace_integrity=False, include_frame_context=False):
        """Stream saved source identity, without retaining source inventories/evidence."""
        import ijson
        index=self._record_index() if self.index_start is not None else None
        if index is not None and 'fields' in index and 'sources' not in index['fields']:return
        fields=('source_id','sha256','path','archive_member','side','file_identity')
        with self._open() as stream:
            span=index.get('fields',{}).get('sources') if index is not None else None
            if span is not None:
                start,length=self._field_bounds(span)
                self._charge(length)
                source=_ResultSpan(stream,start,length)
                prefix='item'
            else:
                if self._remaining is not None:
                    raise ResultReadBudgetExceeded('已保存结果缺少来源字节位置，无法定点读取来源证据。')
                source=stream
                prefix='sources.item'
            try:
                selected={prefix+'.'+key:key for key in fields}
                if include_frame_context:
                    selected[prefix+'.test_case_execution_id']='test_case_execution_id'
                    selected[prefix+'.application_platform_detection.android_application_environment']='application_environment'
                    selected[prefix+'.application_platform_detection.android_runtime_observed']='android_runtime_observed'
                if include_trace_integrity:
                    selected[prefix+'.trace_integrity.status']='trace_integrity_status'
                row=None
                for location,event,value in ijson.parse(source):
                    if location==prefix:
                        if event=='start_map':row={}
                        elif event=='end_map':
                            yield row;row=None
                        elif event=='map_key':pass
                        else:raise ValueError('invalid saved source identity')
                    elif row is not None and location in selected:
                        key=selected[location]
                        if event in ('null','string','number','boolean'):row[key]=value
                        elif key=='file_identity' and event=='start_map':row[key]={}
                    elif row is not None and location==prefix+'.file_identity.kind' and event in ('null','string','number','boolean'):
                        row['file_identity']['kind']=value
            except ijson.JSONError as error:raise ValueError('invalid saved source JSON') from error
        with self._open():pass

    def iter_scope_descriptors(self):
        """Saved range fields in expanded logical DFS order, without full load.

        Workbench's ijson dependency is required; never silently materialize a
        large result if this narrow publication capability is unavailable.
        """
        node=self._scope_tree()
        pending=[node] if node is not None else []
        while pending:
            descriptor,children=pending.pop()
            if descriptor is not None:yield descriptor
            pending.extend(reversed(children))

    def _scope_tree(self):
        import ijson
        index=self._record_index() if self.index_start is not None else None
        paths=_scope_paths(index['paths']) if index is not None and 'paths' in index else None
        pool_nodes={};pool_stream=None;field_paths={}
        def index_fields(locations):
            for path in locations or ():
                for position,key in enumerate(path):
                    if key in SCOPE_FIELDS:
                        field_paths.setdefault(path[:position+1],[]).append(['field']+list(path[position+1:]))
        index_fields(paths)
        def expanded_field(location,value):
            nonlocal paths
            if location==(STORAGE,):
                if paths is None and isinstance(value,dict):
                    paths=_scope_paths(value.get('paths'));index_fields(paths)
                return value
            # Scope IDs normally are scalars. Preserve legacy composite values
            # too, expanding only references actually inside that retained field.
            nested=field_paths.get(location)
            return self._hydrate({'field':value},nested)['field'] if nested else value
        def pooled(position):
            if not 0<=position<len(index['records']):raise ValueError('invalid result evidence reference')
            if position not in pool_nodes:
                start,length=index['records'][position]
                if (type(start) is not int or type(length) is not int or length<1
                        or start<index['pool_start'] or start+length>self.index_start):
                    raise ValueError('invalid result evidence bounds')
                node,kind,_,_=_scope_projection(_ResultSpan(pool_stream,start,length))
                if kind!='start_map':raise ValueError('invalid result evidence record')
                pool_nodes[position]=node
            return pool_nodes[position]
        try:
            with self._open() as stream, (self._open() if index is not None else nullcontext()) as pool_stream:
                # Parse the logical prefix with an empty pool. The parser
                # verifies pool_start ends at that root array's opening;
                # unused pool records are never interpreted as scopes.
                source=_ResultSpan(stream,0,index['pool_start'],b']}') if index is not None else stream
                node,_,metadata,present=_scope_projection(source,paths=paths if index is not None else (),
                                                         pooled=pooled,indexed=index is not None,
                                                         field_value=expanded_field if index is not None else None,
                                                         frames_root=self.frame_reader()._scope_tree if index and index.get('schema')==PREVIEW else None)
        except ijson.JSONError as error:
            raise ValueError('invalid result JSON during scope projection') from error
        if index is not None:
            if not isinstance(metadata,dict) or metadata.get('schema')!=index.get('schema',SCHEMA):
                raise ValueError('unsupported result evidence schema')
        elif present:raise ValueError('indexed result is missing its evidence footer')
        # Check again before exposing any projection if an in-place writer or
        # replacement changed the generation during the scan.
        with self._open():pass
        return node

    def read(self,keys=None):
        """Expanded mutable projection, independent of other calls/occurrences."""
        if self._preview:
            self._record_index()
            if keys is None:keys=self._index['fields'].keys()
            keys=tuple(keys)
            if 'findings' in keys:
                result=self.read(k for k in keys if k!='findings')
                frames=self.frame_reader()
                frames._charge(frames.size)
                result['findings']=frames.read()['findings']
                return {key:result[key] for key in keys if key in result}
        if keys is None:
            with self._open() as stream:
                encoding=json.detect_encoding(stream.read(4));stream.seek(0)
                with TextIOWrapper(stream,encoding=encoding) as text:result=json.load(text)
            if self.index_start is None:return result
            metadata=result.pop(STORAGE,None);pool=result.pop(POOL,None)
            if not isinstance(metadata,dict) or metadata.get('schema')!=SCHEMA or not isinstance(pool,list):
                raise ValueError('unsupported result evidence schema')
            paths=(result.get(INDEX) or {}).get('paths',metadata['paths'])
            owned=bytearray(len(pool))
            for location in paths:
                target=result
                for key in location[:-1]:target=target[key]
                rows=[]
                for tag,value in target[location[-1]]:
                    if type(tag) is not int:raise ValueError('invalid result evidence reference')
                    if tag==0:rows.append(value)
                    elif tag==1 and type(value) is int and 0<=value<len(pool) and isinstance(pool[value],dict):
                        if owned[value]:
                            rows.append(_clone_json(pool[value]))
                        else:
                            rows.append(pool[value]);owned[value]=1
                    else:raise ValueError('invalid result evidence reference')
                if location[-1]=='frame_attribution':
                    rows, = rows
                target[location[-1]]=rows
            for key in RESERVED:result.pop(key,None)
            return _expand_operation_gaps(result)
        if self.index_start is not None and 'fields' in self._record_index():
            index=self._record_index();result={}
            with self._open() as stream:
                for key in keys:
                    if key in index['fields'] and key not in RESERVED:
                        result[key]=self._read_span(stream,index['fields'][key])
            paths=[path for path in index['paths'] if path and path[0] in result]
            if paths:self._hydrate(result,paths)
            return _expand_operation_gaps(result)
        result=self._skeleton(keys);metadata=result.pop(STORAGE,None)
        if metadata is not None:
            if metadata.get('schema')!=SCHEMA:raise ValueError('unsupported result evidence schema')
            paths=[path for path in metadata['paths'] if path and path[0] in result]
            if paths:self._hydrate(result,paths)
        elif self.index_start is not None:raise ValueError('missing result evidence schema')
        for key in RESERVED:result.pop(key,None)
        return result

    def iter_findings(self,observation_ids=None,*,result_fields=None,include_frame_trace=True):
        """Stream in stored order, optionally omitting card charts before pool reads."""
        selected=None if observation_ids is None else set(observation_ids)
        fields=self._result_fields(result_fields)
        if selected==set():return
        if self.frame_reader() is not self:
            with self._open():
                yield from self._frames.iter_findings(selected,result_fields=fields,include_frame_trace=include_frame_trace)
            return
        if self.index_start is not None and 'findings' in self._record_index():
            index=self._record_index()
            if self._finding_positions is None:
                self._finding_positions={};self._finding_paths={}
                for position,(identity,_,_) in enumerate(index['findings']):self._finding_positions.setdefault(identity,position)
                for path in index['paths']:
                    if len(path)>2 and path[0]=='findings':
                        self._finding_paths.setdefault(path[1],[]).append(['finding']+path[2:])
                self._position_paths=None
            positions=range(len(index['findings'])) if selected is None else sorted(
                self._finding_positions[identity] for identity in selected if identity in self._finding_positions)
            with self._open() as stream:
                for position in positions:
                    identity,start,length=index['findings'][position]
                    row=self._read_span(stream,(start,length))
                    paths=self._project_finding(row,self._finding_paths.get(position,[]),fields,include_frame_trace)
                    if paths:self._hydrate({'finding':row},paths)
                    yield row
                    if selected is not None:
                        selected.discard(identity)
                        if not selected:return
            return
        try:import ijson
        except ImportError:
            for row in self.read().get('findings',[]):
                if selected is None or row.get('observation_id') in selected:
                    self._project_finding(row,[],fields,include_frame_trace);yield row
            return
        metadata=self._skeleton((STORAGE,)).get(STORAGE)
        by_position={}
        if metadata is not None:
            if metadata.get('schema')!=SCHEMA:raise ValueError('unsupported result evidence schema')
            for path in metadata['paths']:
                if len(path)>2 and path[0]=='findings':
                    by_position.setdefault(path[1],[]).append(['finding']+path[2:])
        with self._open() as stream:
            events=_json_events(stream)
            for prefix,event,value in events:
                if prefix=='findings' and event=='start_array':break
            else:return
            def bounded_events():
                for item in events:
                    if item[0]=='findings' and item[1]=='end_array':return
                    yield item
            for position,row in enumerate(ijson.items(bounded_events(),'findings.item')):
                if selected is not None and row.get('observation_id') not in selected:continue
                paths=self._project_finding(row,by_position.get(position,[]),fields,include_frame_trace)
                if paths:self._hydrate({'finding':row},paths)
                yield row
                if selected is not None:
                    selected.discard(row.get('observation_id'))
                    if not selected:return

    def read_metadata(self, *, exclude=()):
        """Materialize declared result metadata, never the finding population."""
        if isinstance(exclude,str):raise ValueError('excluded fields must be a collection of names')
        exclude=tuple(exclude)
        if any(not isinstance(key,str) for key in exclude):raise ValueError('excluded fields must be names')
        exclude=set(exclude)
        exclude.add('findings')
        if self.index_start is not None and 'fields' in self._record_index():
            return self.read([key for key in self._record_index()['fields'] if key not in exclude])
        result=self._skeleton(None,exclude=exclude)
        if self.index_start is None:return result
        # Legacy indexed files need the ordinary expanded metadata projection.
        return self.read(result.keys())

    @staticmethod
    def _result_fields(fields):
        if fields is None:return None
        if isinstance(fields,str):raise ValueError('result fields must be a collection of names')
        fields=tuple(fields)
        if any(not isinstance(field,str) for field in fields):raise ValueError('result fields must be names')
        return frozenset(fields)

    @staticmethod
    def _project_finding(row,paths,fields,include_frame_trace=True):
        if not include_frame_trace and isinstance(row.get('frame_card'),dict):
            row['frame_card'].pop('trace_evidence',None)
            paths=[path for path in paths if path[1:3]!=['frame_card','trace_evidence']]
        if fields is None or not isinstance(row.get('result'),dict):return paths
        row['result']={key:value for key,value in row['result'].items() if key in fields}
        return [path for path in paths if not (len(path)>2 and path[1]=='result' and path[2] not in fields)]

    def finding_at(self,position,*,result_fields=None,evidence_paths=None):
        """Read a stored position, retaining duplicate-ID semantics explicitly."""
        if self.frame_reader() is not self:
            with self._open():
                return self._frames.finding_at(position,result_fields=result_fields,evidence_paths=evidence_paths)
        index=self._record_index()
        identity,start,length=index['findings'][position]
        with self._open() as stream:row=self._read_span(stream,(start,length))
        if self._finding_paths is None:
            if self._position_paths is None:
                self._position_paths={}
                for path in index['paths']:
                    if len(path)>2 and path[0]=='findings':
                        try:self._position_paths.setdefault(path[1],[]).append(['finding']+path[2:])
                        except TypeError:pass  # Such a key cannot match a stored scalar position.
            paths=self._position_paths.get(position,[])
        else:paths=self._finding_paths.get(position,[])
        paths=self._project_finding(row,paths,self._result_fields(result_fields))
        if evidence_paths is not None:
            paths=[path for path in paths if tuple(path[1:]) in evidence_paths]
        if paths:self._hydrate({'finding':row},paths)
        return row


def read_result(path,keys=None):
    return ResultReader(path).read(keys)


class ResultFindings(Sequence):
    """Published finding references; no checkpoint population re-expansion."""
    def __init__(self,path):
        self.reader=ResultReader(path)
        if self.reader.index_start is None:
            raise ValueError('published findings require indexed result storage')

    def __len__(self):
        with self.reader._open():
            return len(self.reader.frame_reader()._record_index()['findings'])

    def __iter__(self):
        return self.reader.iter_findings()

    def close(self):
        """Each iteration owns its file handle. The caller owns the indexed file."""

    def __getitem__(self,index):
        positions=range(len(self))
        if isinstance(index,slice):
            return [self.reader.finding_at(position) for position in positions[index]]
        return self.reader.finding_at(positions[index])

    def __eq__(self,other):
        if not isinstance(other,Sequence):return NotImplemented
        return len(self)==len(other) and all(a==b for a,b in zip(self,other))


class PreviewRows(ResultFindings):
    """Resume against the sealed frame file while analysis.json is replaced."""
    def __init__(self,preview):
        self.preview=preview
        self._read_lock=Lock()

    def __iter__(self):
        # The sealed reader builds its finding index lazily and shares a blob cache.
        # Release it between rows so another platform can prepare its own summary.
        with self._read_lock:
            records=self.reader.iter_findings()
        while True:
            with self._read_lock:
                row=next(records,None)
            if row is None:return
            yield row

    @property
    def reader(self):
        return self.preview.frame_reader()

    def close(self):
        self.preview.release_frame_index()
