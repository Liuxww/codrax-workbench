"""Atomic compact publication using bounded native JSON encoding blocks."""
import json
import os
from pathlib import Path
from .external_rows import JsonRows


_ENCODER=json.JSONEncoder(ensure_ascii=False,separators=(',',':'))


def _bounded_record(value):
    """Probe a small block, never walk an entire evidence population twice."""
    pending=[value];seen=set();nodes=256;characters=32768
    while pending:
        current=pending.pop();nodes-=1
        if isinstance(current,JsonRows):return False
        if nodes<0:return False
        if isinstance(current,str):characters-=len(current)
        elif isinstance(current,(dict,list,tuple)):
            if len(current)>nodes:return False
            identity=id(current)
            if identity in seen:return False
            seen.add(identity)
            if isinstance(current,dict):
                pending.extend(current.values())
                for key in current:
                    if isinstance(key,str):characters-=len(key)
            else:pending.extend(current)
        elif isinstance(current,int):characters-=max(1,current.bit_length()//3)
        if characters<0:return False
    return True


def _json_key(key):
    if isinstance(key,str):return _ENCODER.encode(key)
    if key is True:return '"true"'
    if key is False:return '"false"'
    if key is None:return '"null"'
    if isinstance(key,(int,float)):return _ENCODER.encode(_ENCODER.encode(key))
    raise TypeError('keys must be str, int, float, bool or None, not '+type(key).__name__)


def _json_chunks(value,active=None):
    if isinstance(value,JsonRows):
        yield '['
        for position,row in enumerate(value.iter_encoded()):
            if position:yield ','
            yield row
        yield ']'
        return
    # JSONEncoder.encode uses CPython's native encoder for a bounded block.
    # Large containers are streamed; an individual oversized scalar is the
    # unavoidable allocation bound, not a second full Trace/result string.
    if _bounded_record(value) or not isinstance(value,(dict,list,tuple)):
        yield _ENCODER.encode(value)
        return
    active=set() if active is None else active
    identity=id(value)
    if identity in active:raise ValueError('Circular reference detected')
    active.add(identity)
    try:
        if isinstance(value,dict):
            yield '{'
            for position,(key,child) in enumerate(value.items()):
                if position:yield ','
                yield _json_key(key);yield ':'
                yield from _json_chunks(child,active)
            yield '}'
        else:
            yield '['
            for position,child in enumerate(value):
                if position:yield ','
                yield from _json_chunks(child,active)
            yield ']'
    finally:active.remove(identity)


def write_json(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    try:
        with temporary.open('w',encoding='utf-8',buffering=65536) as stream:
            chunks=[];size=0
            for chunk in _json_chunks(value):
                chunks.append(chunk);size+=len(chunk)
                if size>=65536:
                    stream.write(''.join(chunks));chunks=[];size=0
            if chunks:stream.write(''.join(chunks))
        os.replace(str(temporary),str(path))
    finally:
        if temporary.exists():temporary.unlink()


def write_text_chunks(path, factory):
    """Atomic replayable text publication (including non-hardlink storage)."""
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    try:
        with temporary.open('w',encoding='utf-8',buffering=65536) as stream:
            for chunk in factory(): stream.write(chunk)
        os.replace(str(temporary),str(path))
    finally:
        if temporary.exists(): temporary.unlink()
