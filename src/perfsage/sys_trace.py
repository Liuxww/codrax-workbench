"""Streaming reader for OpenHarmony HiTrace ``.sys`` containers.

The reader follows the self-describing layout used by the OpenHarmony
``hitrace_converter`` implementation: a native-endian file header, typed
segments, event-format metadata and 4096-byte per-CPU raw pages.  It never
creates a text trace artifact.  Decoded events are yielded one at a time in
the canonical event-record shape consumed by workbench's existing fact
builder, keeping format parsing separate from analysis policy.
"""
from __future__ import annotations

from .trace_clock import microsecond_ns
from dataclasses import dataclass
from pathlib import Path
import logging
import heapq
import mmap
import re
import struct


FILE_HEADER=struct.Struct('@HBHI')
SEGMENT_HEADER=struct.Struct('@II')
PAGE_HEADER=struct.Struct('@QQB')
EVENT_HEADER=struct.Struct('@IH')
PAGE_SIZE=4096
SEGMENT_EVENT_FORMAT=1
SEGMENT_CMDLINES=2
SEGMENT_TGIDS=3
SEGMENT_RAW_TRACE=4
LOG=logging.getLogger(__name__)
_INTEGER_READERS={(size,signed):struct.Struct('<'+code).unpack_from
                  for size,unsigned,signed_code in ((1,'B','b'),(2,'H','h'),(4,'I','i'),(8,'Q','q'))
                  for signed,code in ((False,unsigned),(True,signed_code))}
_EVENT_ID=struct.Struct('<H').unpack_from


class SysTraceError(ValueError):
    pass


@dataclass(frozen=True)
class Field:
    type_name: str
    name: str
    offset: int
    size: int
    signed: bool


@dataclass(frozen=True)
class EventFormat:
    event_id: int
    name: str
    fields: tuple[Field,...]


def _read_exact(stream,size,label):
    data=stream.read(size)
    if len(data)!=size:raise SysTraceError('truncated '+label)
    return data


def _parse_formats(data):
    formats={};current_name=None;current_id=None;fields=[]
    for raw in data.decode('utf-8','strict').splitlines():
        line=raw.lstrip()
        if line.startswith('name: '):current_name=line[6:].strip()
        elif line.startswith('ID: '):
            try:current_id=int(line[4:].strip())
            except ValueError as exc:raise SysTraceError('invalid event format ID') from exc
        elif line.startswith('field:'):
            parts=line.split(';')
            if len(parts)<4:raise SysTraceError('invalid event field declaration')
            declaration=parts[0][6:].strip();split=declaration.rfind(' ')
            if split<0:raise SysTraceError('invalid event field type/name')
            def value(index,prefix):
                item=parts[index].strip()
                if not item.startswith(prefix):raise SysTraceError('invalid event field '+prefix)
                return item[len(prefix):].strip()
            name=declaration[split+1:].strip()
            # Kernel format files may spell arrays as ``name[16]``.
            name=name.split('[',1)[0]
            fields.append(Field(declaration[:split].strip(),name,int(value(1,'offset:')),
                                int(value(2,'size:')),value(3,'signed:')=='1'))
        elif line.startswith('print fmt:'):
            if current_name is not None and current_id is not None:
                formats[current_id]=EventFormat(current_id,current_name,tuple(fields))
            current_name=None;current_id=None;fields=[]
    return formats


def _parse_identity_table(data,integers=False):
    result={}
    for line in data.decode('utf-8','replace').splitlines():
        line=line.replace('\t','').strip()
        if ' ' not in line:continue
        key,value=line.split(' ',1)
        try:result[int(key)]=int(value) if integers else value
        except ValueError:continue
    return result


def _integer(data,field):
    end=field.offset+field.size
    if field.offset<0 or field.size not in (1,2,4,8) or end>len(data):
        raise SysTraceError('event field exceeds record: '+field.name)
    return _INTEGER_READERS[field.size,field.signed](data,field.offset)[0]


def _string(data,field):
    if field.offset<0 or field.offset+field.size>len(data):
        raise SysTraceError('event string field exceeds record: '+field.name)
    if '__data_loc' in field.type_name:
        location=_integer(data,field);offset=location&0xffff;size=(location>>16)&0xffff
        if offset>len(data) or size>len(data)-offset:return ''
        raw=data[offset:offset+size]
    else:raw=data[field.offset:field.offset+field.size]
    return raw.split(b'\0',1)[0].decode('utf-8','replace')


def _field_value(data,field):
    kind=field.type_name
    if 'char' in kind or '__data_loc' in kind:return _string(data,field)
    value=_integer(data,field)
    if field.name in ('caller','ip','parent_ip') or '*' in kind:return '0x%x' % value
    return str(value)


def _read_switch_ninfo(data,field,compact):
    packed=_integer(data,field)
    info=packed>>32
    parts=[format(packed&0xffffffff,'x'),(info&1023)<<1,(info>>10)&3,(info>>12)&1,(info>>13)&7]
    if not compact:
        parts.extend(((info>>16)&31,(info>>21)&127))
    return ','.join(map(str,parts))


def _compile_field_value(field):
    """Resolve format-dependent dispatch once, retaining record validation."""
    kind=field.type_name
    if field.offset<0 or field.size<0:
        return lambda data:_field_value(data,field)
    offset,end=field.offset,field.offset+field.size
    if '__data_loc' in kind and field.size in (1,2,4,8):
        unpack=_INTEGER_READERS[field.size,field.signed]
        def located_text(data):
            length=len(data)
            if end>length:raise SysTraceError('event string field exceeds record: '+field.name)
            location=unpack(data,offset)[0]
            start=location&0xffff;size=(location>>16)&0xffff
            if start>length or size>length-start:return ''
            return data[start:start+size].split(b'\0',1)[0].decode('utf-8','replace')
        return located_text
    if '__data_loc' in kind:
        return lambda data:_field_value(data,field)
    if 'char' in kind:
        def text(data):
            if end>len(data):raise SysTraceError('event string field exceeds record: '+field.name)
            return data[offset:end].split(b'\0',1)[0].decode('utf-8','replace')
        return text
    if field.size not in (1,2,4,8):
        return lambda data:_field_value(data,field)
    unpack=_INTEGER_READERS[field.size,field.signed]
    hexadecimal=field.name in ('caller','ip','parent_ip') or '*' in kind
    def integer_value(data):
        if end>len(data):raise SysTraceError('event field exceeds record: '+field.name)
        value=unpack(data,offset)[0]
        return '0x%x' % value if hexadecimal else str(value)
    return integer_value


def _body(data,event,values=None):
    if values is None:
        values={field.name:_field_value(data,field) for field in event.fields
                if not field.name.startswith('common_')}
    # Trace markers are grammar, not key/value fields. Preserve the buffer so
    # the existing marker state machine sees B/E/S/F records unchanged.
    if event.name in ('tracing_mark_write','trace_marker','print',
                      'tracing_mark_write_xacct','xacct_tracing_mark_write'):
        for name in ('buf','buffer','str'):
            if name in values:return values[name]
    return ' '.join('%s=%s' % item for item in values.items())


def _semantic_scheduler(event_name,values):
    if event_name=='sched_switch':
        # HiTrace HM kernels store shortened field names and a numeric state.
        # Mapping follows OpenHarmony hitrace_converter/parse_functions.py,
        # parse_sched_switch_hm_new (also used by the lite variant).
        if 'prev_tid' in values:
            values=dict(values,prev_pid=values.get('prev_tid'),next_pid=values.get('next_tid'),
                        prev_prio=values.get('pprio'),next_prio=values.get('nprio'),
                        prev_state={0:'R',1:'S',2:'D',0x10:'X',0x100:'R+'}.get(
                            int(values.get('pstate','-1')), '?'))
        required=('prev_pid','next_pid','prev_state')
        if not all(name in values for name in required):return None
        try:return dict(prev_pid=int(values['prev_pid']),next_pid=int(values['next_pid']),
            prev_prio=int(values['prev_prio']) if 'prev_prio' in values else None,
            next_prio=int(values['next_prio']) if 'next_prio' in values else None,
            prev_state=values['prev_state'],
            **({'next_info':values['next_info']} if 'next_info' in values else {}))
        except ValueError:return None
    if event_name in ('sched_wakeup','sched_wakeup_new','sched_waking') and 'pid' in values:
        try:return dict(pid=int(values['pid']),
            success=int(values['success']) if 'success' in values else None)
        except ValueError:return None
    return None


def _ordered_records(data,segments):
    """Merge overlapping CPU pages in time order without retaining decoded events.

    Container/page order is not execution order, including for one CPU. Keep
    only page descriptors and cursors into currently overlapping pages.
    """
    pages=[]
    for offset,size in segments:
        for page in range(offset,offset+size-PAGE_SIZE+1,PAGE_SIZE):
            base,_,cpu=PAGE_HEADER.unpack_from(data,page)
            cursor=page+PAGE_HEADER.size
            delta,length=EVENT_HEADER.unpack_from(data,cursor)
            if length:pages.append((base+delta,page,base,cpu))
    pages.sort()
    active=[];position=0
    def add(cursor,end,base,cpu):
        if cursor+EVENT_HEADER.size>end:return
        delta,length=EVENT_HEADER.unpack_from(data,cursor)
        cursor+=EVENT_HEADER.size
        if not length:return
        if cursor+length>end:raise SysTraceError('raw event exceeds page')
        heapq.heappush(active,(base+delta,cursor,length,end,base,cpu))
    while position<len(pages) or active:
        while position<len(pages) and (not active or pages[position][0]<=active[0][0]):
            _,page,base,cpu=pages[position];position+=1
            add(page+PAGE_HEADER.size,page+PAGE_SIZE,base,cpu)
        stamp,cursor,length,end,base,cpu=heapq.heappop(active)
        yield microsecond_ns(stamp),cpu,data[cursor:cursor+length]
        add(cursor+((length+3)&~3),end,base,cpu)


def _semantic_marker(event_name,body):
    if event_name not in ('tracing_mark_write','trace_marker','print',
                          'tracing_mark_write_xacct','xacct_tracing_mark_write') or not body:
        return None
    # HiTraceMeter API 19+ appends tag/level metadata after the marker's
    # semantic fields (for example B|pid|name|M0538).  These fields are not
    # part of the function name or the asynchronous pairing cookie.
    body=re.sub(r'\|[MI]\d+(?:\|.*)?$', '', body)
    action=body[:1];result={'action':action}
    if action=='E':return result
    parts=body.split('|',3)
    try:
        if action=='B' and len(parts)==3:
            result.update(pid=int(parts[1]),name=parts[2]);return result
        if action in ('S','F') and len(parts)==4:
            result.update(pid=int(parts[1]),name=parts[2],cookie=parts[3]);return result
    except ValueError:return None
    return None


def _compile_event_decoder(event):
    """Bind a format's field and semantic readers without changing its tuple."""
    fields={field.name:field for field in event.fields}
    pid_field=fields.get('common_pid')
    if pid_field is None:
        def read_pid(data):return 0
    elif pid_field.offset>=0 and pid_field.size in (1,2,4,8):
        offset,end=pid_field.offset,pid_field.offset+pid_field.size
        unpack=_INTEGER_READERS[pid_field.size,pid_field.signed]
        def read_pid(data):
            if end>len(data):raise SysTraceError('event field exceeds record: '+pid_field.name)
            return unpack(data,offset)[0]
    else:
        def read_pid(data):return _integer(data,pid_field)
    readers=[]
    compact='cg' in fields
    for field in event.fields:
        if field.name.startswith('common_'):continue
        if (event.name=='sched_switch' and field.name=='ninfo' and field.size==8
                and '__data_loc' not in field.type_name and 'next_info' not in fields):
            readers.append(('next_info',lambda data,f=field:_read_switch_ninfo(data,f,compact)))
        else:
            readers.append((field.name,_compile_field_value(field)))
    is_marker=event.name in ('tracing_mark_write','trace_marker','print',
                             'tracing_mark_write_xacct','xacct_tracing_mark_write')
    is_scheduler=event.name in ('sched_switch','sched_wakeup','sched_wakeup_new','sched_waking')
    def decode(data):
        pid=read_pid(data)
        values={name:read(data) for name,read in readers}
        body=(_body(data,event,values) if is_marker else
              ' '.join('%s=%s' % item for item in values.items()))
        scheduler=_semantic_scheduler(event.name,values) if is_scheduler else None
        marker=_semantic_marker(event.name,body) if is_marker else None
        return pid,body,scheduler,marker
    return decode


def probe(path):
    """Return bounded container metadata, or raise for a malformed file."""
    path=Path(path)
    def read_at(offset):
        with path.open('rb') as stream:
            stream.seek(offset)
            header=_read_exact(stream,FILE_HEADER.size,'HiTrace file header')
            magic,file_type,version,reserved=FILE_HEADER.unpack(header)
            if not magic:raise SysTraceError('invalid HiTrace magic')
            if magic not in (0x1234,0xdf49) and (file_type!=1 or version!=1):
                raise SysTraceError('invalid HiTrace file header')
            cpu_count=(reserved>>1)&0x1f
            if cpu_count<1:raise SysTraceError('invalid HiTrace CPU count')
            segment_type,segment_size=SEGMENT_HEADER.unpack(_read_exact(stream,SEGMENT_HEADER.size,'HiTrace first segment'))
            if segment_size>path.stat().st_size-stream.tell():raise SysTraceError('invalid HiTrace segment size')
        result=dict(magic=magic,file_type=file_type,version=version,cpu_count=cpu_count,first_segment_type=segment_type)
        if offset:result['annotation_prefix_bytes']=offset
        return result
    try:return read_at(0)
    except SysTraceError:
        from .native_sys import container_header_offset
        offset=container_header_offset(path)
        if not offset:raise
        return read_at(offset)


def event_time_bounds_ns(path):
    """Read physical .sys event timestamps without requiring event-field decoding.

    A valid time window must not be called outside the Trace merely because
    the first or last event format is unsupported or an event was skipped.
    """
    path=Path(path);first=None;last=None
    with path.open('rb') as stream:
        stream.seek(probe(path).get('annotation_prefix_bytes',0))
        _,_,_,reserved=FILE_HEADER.unpack(_read_exact(stream,FILE_HEADER.size,'HiTrace file header'))
        cpu_count=(reserved>>1)&0x1f
        if cpu_count<1:raise SysTraceError('invalid HiTrace CPU count')
        size=path.stat().st_size
        while stream.tell()<size:
            segment_type,segment_size=SEGMENT_HEADER.unpack(
                _read_exact(stream,SEGMENT_HEADER.size,'HiTrace segment header'))
            if segment_size>size-stream.tell():raise SysTraceError('invalid HiTrace segment size')
            if not SEGMENT_RAW_TRACE<=segment_type<=SEGMENT_RAW_TRACE+cpu_count:
                stream.seek(segment_size,1);continue
            remaining=segment_size
            while remaining>=PAGE_SIZE:
                page=_read_exact(stream,PAGE_SIZE,'raw event page');remaining-=PAGE_SIZE
                base,_,_=PAGE_HEADER.unpack_from(page)
                cursor=PAGE_HEADER.size
                while cursor+EVENT_HEADER.size<=PAGE_SIZE:
                    delta,event_size=EVENT_HEADER.unpack_from(page,cursor)
                    cursor+=EVENT_HEADER.size
                    if event_size==0:break
                    if cursor+event_size>PAGE_SIZE:raise SysTraceError('raw event exceeds page')
                    stamp=int(base)+int(delta)
                    first=stamp if first is None else min(first,stamp)
                    last=stamp if last is None else max(last,stamp)
                    cursor+=(event_size+3)&~3
            if remaining:stream.seek(remaining,1)
    return (microsecond_ns(first),microsecond_ns(last)) if first is not None else (None,None)


def _metadata(stream,max_segment_bytes):
    """Shared bounded container metadata; decoders replace only the event hot path."""
    formats={};cmdlines={};tgids={};raw_segments=[]
    header_offset=probe(stream.name).get('annotation_prefix_bytes',0)
    stream.seek(header_offset)
    magic,file_type,version,reserved=FILE_HEADER.unpack(_read_exact(stream,FILE_HEADER.size,'HiTrace file header'))
    cpu_count=(reserved>>1)&0x1f
    if not magic or cpu_count<1:raise SysTraceError('invalid HiTrace file header')
    size=stream.seek(0,2);stream.seek(header_offset+FILE_HEADER.size)
    while stream.tell()<size:
        segment_type,segment_size=SEGMENT_HEADER.unpack(_read_exact(stream,SEGMENT_HEADER.size,'HiTrace segment header'))
        if segment_size>max_segment_bytes or segment_size>size-stream.tell():raise SysTraceError('invalid HiTrace segment size')
        offset=stream.tell()
        if segment_type==SEGMENT_EVENT_FORMAT:formats.update(_parse_formats(_read_exact(stream,segment_size,'event format segment')))
        elif segment_type==SEGMENT_CMDLINES:cmdlines.update(_parse_identity_table(_read_exact(stream,segment_size,'cmdlines segment')))
        elif segment_type==SEGMENT_TGIDS:tgids.update(_parse_identity_table(_read_exact(stream,segment_size,'tgids segment'),True))
        elif SEGMENT_RAW_TRACE<=segment_type<=SEGMENT_RAW_TRACE+cpu_count:
            raw_segments.append((offset,segment_size));stream.seek(segment_size,1)
        else:stream.seek(segment_size,1)
    if not formats:raise SysTraceError('HiTrace contains no event format metadata')
    return formats,cmdlines,tgids,raw_segments


def iter_event_records(path,max_events=1_000_000,max_segment_bytes=256*1024*1024,identity_context=None,backend='python'):
    """Yield normalized event tuples directly from binary records.

    The tuple shape matches the native C++ lexer result consumed by the fact
    state machine; no systrace line is constructed or reparsed.
    """
    if backend not in ('python','auto','cpp'):raise SysTraceError('invalid HiTrace decoder backend')
    if backend!='python':
        from .native_sys import decoder_library,iter_records
        library=decoder_library(required=backend=='cpp')
        if library is not None:
            yield from iter_records(path,max_events,max_segment_bytes,identity_context,library)
            return
    path=Path(path)
    with path.open('rb') as stream:
        formats,cmdlines,tgids,raw_segments=_metadata(stream,max_segment_bytes)
        if identity_context is not None:
            identity_context['thread_process_ids']=dict(tgids)
            identity_context['thread_names']=dict(cmdlines)
        line_number=0;malformed_records=0
        decoders={key:_compile_event_decoder(event) for key,event in formats.items()}
        with mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_READ) as mapped:
            for timestamp_ns,cpu,data in _ordered_records(mapped,raw_segments):
                if len(data)<2:continue
                event_id=_EVENT_ID(data,0)[0];event=formats.get(event_id)
                if event is None:continue
                line_number+=1
                if line_number>max_events:raise SysTraceError('trace event budget exceeded')
                try:
                    pid,body,scheduler,marker=decoders[event_id](data)
                except SysTraceError as exc:
                    malformed_records+=1
                    if malformed_records<=3:
                        LOG.warning('OpenHarmony .sys skipped malformed event record '
                                    'event=%s id=%d record=%d reason=%s',
                                    event.name,event_id,line_number,exc)
                    continue
                name='<idle>' if pid==0 else cmdlines.get(pid,'<...>')
                yield line_number,(name,pid,cpu,timestamp_ns,event.name,body,scheduler,marker)
        if malformed_records:
            LOG.warning('OpenHarmony .sys skipped malformed event records total=%d',
                        malformed_records)
