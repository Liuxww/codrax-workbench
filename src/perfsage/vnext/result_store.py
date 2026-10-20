"""Single-file indexed evidence, independent of analysis and presentation.

Only derived evidence lists are pooled. Mutable analysis callers explicitly
materialize independent records; read-only callers can select top-level fields
or observations without decoding the whole evidence population. A result file
is self-contained for archive, copy and restoration.
"""
import json
import os
from pathlib import Path
import re
from contextlib import contextmanager
from io import TextIOWrapper
from collections import OrderedDict
from collections.abc import Sequence

SCHEMA='codrax-result-evidence/1'
STORAGE='_codrax_storage'
POOL='_codrax_pool'
INDEX='_codrax_index'
FOOTER='_codrax_index_start'
RESERVED=frozenset((STORAGE,POOL,INDEX,FOOTER))
ENCODER=json.JSONEncoder(ensure_ascii=False,separators=(',',':'))


def _clone_json(value):
    # Parsed JSON has only dict/list containers. Reuse immutable strings and
    # numbers; generic deepcopy's memo/type dispatch and JSON reparsing are unnecessary.
    if isinstance(value,dict):return {key:_clone_json(child) for key,child in value.items()}
    if isinstance(value,list):return [_clone_json(child) for child in value]
    return value


def write_result(path,value):
    from .result_writer import write_indexed
    return write_indexed(path,value)

class ResultReader:
    """Read-only selection capability; never keep raw Trace or mutable globals."""
    def __init__(self,path):
        self.path=Path(path)
        with self.path.open('rb') as stream:
            self.identity=self._identity(os.fstat(stream.fileno()))
            stream.seek(0,2);self.size=stream.tell()
            stream.seek(max(0,self.size-100));tail=stream.read()
        match=re.search(rb',"_codrax_index_start":"([0-9]{20})"}\s*$',tail)
        self.index_start=int(match.group(1)) if match else None
        self._index=None
        self._blobs=OrderedDict();self._blob_bytes=0
        self._finding_positions=None;self._finding_paths=None
        self._position_paths=None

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
            for prefix,event,value in ijson.parse(stream,use_float=True):
                if prefix=='' and event=='map_key' and value==name:return True
                if prefix=='' and event=='map_key' and value==POOL and self.index_start is not None:return False
        return False

    def _skeleton(self,keys,exclude=()):
        try:import ijson
        except ImportError:
            with self._open() as stream:result=json.load(stream)
            return {key:value for key,value in result.items() if key not in exclude and (keys is None or key in keys or key==STORAGE)}
        from ijson.common import ObjectBuilder
        selected=None if keys is None else set(keys)
        result={};current=None;builder=None
        with self._open() as stream:
            for prefix,event,value in ijson.parse(stream,use_float=True):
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
                self._index=json.JSONDecoder().raw_decode(stream.read().decode('utf8'))[0]
            if (not isinstance(self._index,dict) or not isinstance(self._index.get('records'),list)
                    or self._index.get('schema',SCHEMA)!=SCHEMA
                    or type(self._index.get('pool_start')) is not int
                    or not 0<=self._index['pool_start']<=self.index_start):
                raise ValueError('invalid result evidence index')
        return self._index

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
                target[location[-1]]=rows
        return result
    def _read_span(self,stream,span):
        start,length=span
        if (type(start) is not int or type(length) is not int or start<0 or length<1
                or start+length>self.index_start):
            raise ValueError('invalid result field bounds')
        stream.seek(start)
        return json.loads(stream.read(length))

    def read(self,keys=None):
        """Expanded mutable projection, independent of other calls/occurrences."""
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
                target[location[-1]]=rows
            for key in RESERVED:result.pop(key,None)
            return result
        if self.index_start is not None and 'fields' in self._record_index():
            index=self._record_index();result={}
            with self._open() as stream:
                for key in keys:
                    if key in index['fields'] and key not in RESERVED:
                        result[key]=self._read_span(stream,index['fields'][key])
            paths=[path for path in index['paths'] if path and path[0] in result]
            if paths:self._hydrate(result,paths)
            return result
        result=self._skeleton(keys);metadata=result.pop(STORAGE,None)
        if metadata is not None:
            if metadata.get('schema')!=SCHEMA:raise ValueError('unsupported result evidence schema')
            paths=[path for path in metadata['paths'] if path and path[0] in result]
            if paths:self._hydrate(result,paths)
        elif self.index_start is not None:raise ValueError('missing result evidence schema')
        for key in RESERVED:result.pop(key,None)
        return result

    def iter_findings(self,observation_ids=None,*,result_fields=None):
        """Decode only selected observations; output order is the stored order."""
        selected=None if observation_ids is None else set(observation_ids)
        fields=self._result_fields(result_fields)
        if selected==set():return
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
                    paths=self._project_finding(row,self._finding_paths.get(position,[]),fields)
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
                    self._project_finding(row,[],fields);yield row
            return
        metadata=self._skeleton((STORAGE,)).get(STORAGE)
        by_position={}
        if metadata is not None:
            if metadata.get('schema')!=SCHEMA:raise ValueError('unsupported result evidence schema')
            for path in metadata['paths']:
                if len(path)>2 and path[0]=='findings':
                    by_position.setdefault(path[1],[]).append(['finding']+path[2:])
        with self._open() as stream:
            events=ijson.parse(stream,use_float=True)
            for prefix,event,value in events:
                if prefix=='findings' and event=='start_array':break
            else:return
            def bounded_events():
                for item in events:
                    if item[0]=='findings' and item[1]=='end_array':return
                    yield item
            for position,row in enumerate(ijson.items(bounded_events(),'findings.item')):
                if selected is not None and row.get('observation_id') not in selected:continue
                paths=self._project_finding(row,by_position.get(position,[]),fields)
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
    def _project_finding(row,paths,fields):
        if fields is None or not isinstance(row.get('result'),dict):return paths
        row['result']={key:value for key,value in row['result'].items() if key in fields}
        return [path for path in paths if not (len(path)>2 and path[1]=='result' and path[2] not in fields)]

    def finding_at(self,position,*,result_fields=None):
        """Read a stored position, retaining duplicate-ID semantics explicitly."""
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
            return len(self.reader._record_index()['findings'])

    def __iter__(self):
        return self.reader.iter_findings()

    def __getitem__(self,index):
        positions=range(len(self))
        if isinstance(index,slice):
            return [self.reader.finding_at(position) for position in positions[index]]
        return self.reader.finding_at(positions[index])

    def __eq__(self,other):
        if not isinstance(other,Sequence):return NotImplemented
        return len(self)==len(other) and all(a==b for a,b in zip(self,other))
