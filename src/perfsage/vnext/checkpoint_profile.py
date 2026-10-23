"""Offline, bounded-buffer JSON field sizes; no Trace parsing or analysis rules."""
import hashlib
import json
import re
from pathlib import Path

_STRING_STOP=re.compile(rb'["\\]')
_ATOM_STOP=re.compile(rb'[\s,\]}]')
_STRUCTURE=re.compile(rb'["{}\[\]]')


class _Reader:
    def __init__(self,stream):
        self.stream=stream;self.block=b'';self.at=0;self.base=0

    @property
    def position(self):return self.base+self.at

    def fill(self):
        if self.at<len(self.block):return True
        self.base+=len(self.block);self.at=0;self.block=self.stream.read(65536)
        return bool(self.block)

    def peek(self):return self.block[self.at] if self.fill() else None

    def take(self):
        value=self.peek()
        if value is None:raise ValueError('truncated checkpoint JSON')
        self.at+=1;return value

    def space(self):
        while self.peek() in (9,10,13,32):self.at+=1

    def expect(self,byte):
        self.space()
        if self.take()!=byte:raise ValueError('invalid checkpoint JSON structure')

    def string(self,key=False):
        self.expect(34);parts=[];size=0;limited=False
        while self.fill():
            match=_STRING_STOP.search(self.block,self.at)
            end=match.start() if match else len(self.block)
            if key and not limited:
                piece=self.block[self.at:end];size+=len(piece)
                if size>4096:limited=True;parts=[]
                else:parts.append(piece)
            self.at=end
            if not match:continue
            marker=self.take()
            if marker==34:
                if not key:return None
                return '<key-over-4096-bytes>' if limited else json.loads(b'"'+b''.join(parts)+b'"')
            escaped=self.take()
            if key and not limited:parts.append(bytes((92,escaped)));size+=2
        raise ValueError('unterminated checkpoint JSON string')

    def atom(self):
        # Checkpoints have scalar JSON numbers/literals. Keep a small validation
        # buffer rather than retaining arbitrary-size text from an input file.
        parts=[];size=0
        while self.fill():
            match=_ATOM_STOP.search(self.block,self.at)
            end=match.start() if match else len(self.block)
            piece=self.block[self.at:end];size+=len(piece)
            if size>4096:raise ValueError('checkpoint scalar exceeds profiling limit')
            parts.append(piece);self.at=end
            if match:break
        json.loads(b''.join(parts))

    def skip(self,level):
        """Skip descendants outside the requested profile without decoding them.

        This is a structural profiler, not the authoritative receipt validator.
        Container nesting is checked; native loading still owns full validation.
        """
        self.space();marker=self.peek()
        if marker==34:self.string();return
        if marker not in (123,91):self.atom();return
        stack=[125 if self.take()==123 else 93]
        while self.fill():
            match=_STRUCTURE.search(self.block,self.at)
            if not match:self.at=len(self.block);continue
            self.at=match.start();marker=self.peek()
            if marker==34:self.string();continue
            self.take()
            if marker in (123,91):
                if level+len(stack)>256:raise ValueError('checkpoint nesting exceeds profiling limit')
                stack.append(125 if marker==123 else 93)
            elif marker!=stack.pop():raise ValueError('invalid checkpoint JSON nesting')
            elif not stack:return
        raise ValueError('truncated checkpoint JSON container')


def profile_checkpoint(path,*,depth=4,max_paths=4096):
    """Count original UTF-8 spans, including whitespace inside each value.

    Nested rows overlap their parents and must not be added together. Array
    members share the [] path, so evidence cardinality does not grow the index.
    Exact duplicate groups use byte hashes only; they are candidates for review,
    never permission to delete fields or change persistence.
    """
    if type(depth) is not int or not 1<=depth<=8:raise ValueError('depth must be between 1 and 8')
    path=Path(path);stats={};spans={};limited=False
    with path.open('rb') as stream:
        reader=_Reader(stream)
        def value(keys,level):
            nonlocal limited
            if level>256:raise ValueError('checkpoint nesting exceeds profiling limit')
            if len(keys)>depth:reader.skip(level);return
            reader.space();begin=reader.position;marker=reader.peek();items=None
            if marker==123:
                reader.take();reader.space();items=0
                if reader.peek()!=125:
                    while True:
                        key=reader.string(key=True);reader.expect(58)
                        value(keys+(key,),level+1);items+=1;reader.space()
                        if reader.peek()!=44:break
                        reader.take()
                reader.expect(125);kind='object'
            elif marker==91:
                reader.take();reader.space();items=0
                if reader.peek()!=93:
                    while True:
                        value(keys+('[]',),level+1);items+=1;reader.space()
                        if reader.peek()!=44:break
                        reader.take()
                reader.expect(93);kind='array'
            elif marker==34:reader.string();kind='string'
            else:reader.atom();kind='scalar'
            size=reader.position-begin
            if keys and len(keys)<=depth:
                if keys not in stats and len(stats)>=max_paths:limited=True;return
                row=stats.setdefault(keys,dict(path=list(keys),bytes=0,count=0,max_bytes=0,kinds=[]))
                row['bytes']+=size;row['count']+=1;row['max_bytes']=max(row['max_bytes'],size)
                if kind not in row['kinds']:row['kinds'].append(kind)
                if items is not None:row['items']=row.get('items',0)+items
                if len(keys)<=2 and '[]' not in keys:spans[keys]=(begin,size)
        value((),0);reader.space()
        if reader.peek() is not None:raise ValueError('trailing checkpoint JSON bytes')
    groups={}
    with path.open('rb') as stream:
        for keys,(begin,size) in spans.items():
            if size<512:continue
            stream.seek(begin);remaining=size;digest=hashlib.sha256()
            while remaining:
                chunk=stream.read(min(65536,remaining))
                if not chunk:raise ValueError('checkpoint changed during profiling')
                digest.update(chunk);remaining-=len(chunk)
            groups.setdefault((size,digest.hexdigest()),[]).append(list(keys))
    return dict(schema='native-checkpoint-profile/1',path=str(path.resolve()),file_bytes=path.stat().st_size,
        depth=depth,path_limit_reached=limited,
        fields=sorted(stats.values(),key=lambda row:(-row['bytes'],row['path'])),
        exact_byte_duplicate_groups=[dict(bytes=size,sha256=digest,paths=keys)
            for (size,digest),keys in groups.items() if len(keys)>1])
