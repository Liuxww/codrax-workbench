"""Bounded C ABI batches; no text conversion or analysis decisions here."""
import ctypes
import mmap
from pathlib import Path

from .native_library import discover_native_library
from .sys_trace import (SysTraceError, _metadata, _semantic_scheduler,
                        _semantic_marker, LOG)


class Field(ctypes.Structure):
    _fields_=[('name',ctypes.c_char_p),('offset',ctypes.c_int64),('size',ctypes.c_int64),('flags',ctypes.c_uint32)]


class Segment(ctypes.Structure):
    _fields_=[('offset',ctypes.c_uint64),('size',ctypes.c_uint64)]


class Row(ctypes.Structure):
    _fields_=[('stamp',ctypes.c_uint64),('line',ctypes.c_uint64),('body_offset',ctypes.c_uint64),
              ('body_size',ctypes.c_uint64),('pid',ctypes.c_int64),('cpu',ctypes.c_int64),
              ('id',ctypes.c_uint32),('malformed',ctypes.c_uint32),
              ('values_offset',ctypes.c_uint64),('values_size',ctypes.c_uint64)]


MARKERS={'tracing_mark_write','trace_marker','print','tracing_mark_write_xacct','xacct_tracing_mark_write'}
SCHEDULERS={'sched_switch','sched_wakeup','sched_wakeup_new','sched_waking'}


def container_header_offset(path):
    """Native bounded annotation-prefix recognition; retain original offsets."""
    library=decoder_library(required=True)
    if not hasattr(library,'perfsage_sys_header_offset'):
        raise SysTraceError('native HiTrace annotation support unavailable; rebuild scripts/build_vnext_native.py')
    function=library.perfsage_sys_header_offset
    function.argtypes=[ctypes.c_void_p,ctypes.c_uint64,ctypes.POINTER(ctypes.c_uint64)]
    function.restype=ctypes.c_int
    with Path(path).open('rb') as stream:
        if not Path(path).stat().st_size:raise SysTraceError('truncated HiTrace file header')
        with mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_COPY) as data:
            view=(ctypes.c_ubyte*len(data)).from_buffer(data)
            result=ctypes.c_uint64()
            try:
                if function(view,len(data),ctypes.byref(result)):
                    raise SysTraceError('invalid HiTrace file header or unsupported annotation prefix')
                return result.value
            finally:del view


def register_formats(library,handle,formats):
    """Share binary field layout transport; native capabilities choose decoding."""
    for event in formats.values():
        fields=(Field*len(event.fields))(*(Field(f.name.encode('utf-8'),f.offset,f.size,
            int(f.signed) | (2 if 'char' in f.type_name or '__data_loc' in f.type_name else 0) |
            (4 if '__data_loc' in f.type_name else 0) |
            (8 if f.name in ('caller','ip','parent_ip') or '*' in f.type_name else 0)) for f in event.fields))
        mode=(int(event.name in MARKERS) | (2 if event.name in SCHEDULERS else 0) |
              (4 if event.name=='mm_filemap_add_to_page_cache' else 0) |
              (8 if event.name=='sched_switch' else 0))
        if library.perfsage_sys_format(handle,event.event_id,fields,len(fields),mode):
            raise SysTraceError('native HiTrace format allocation failed')


def decoder_library(required=False):
    path=discover_native_library()
    try:
        library=ctypes.CDLL(str(path)) if path else None
        if library is None or not hasattr(library,'perfsage_sys_decoder_abi'):
            raise OSError('native HiTrace decoder unavailable; rebuild scripts/build_vnext_native.py')
        library.perfsage_sys_decoder_abi.restype=ctypes.c_int
        if library.perfsage_sys_decoder_abi()!=2:raise OSError('unsupported native HiTrace decoder ABI')
    except OSError as exc:
        if required:raise SysTraceError(str(exc)) from exc
        return None
    library.perfsage_sys_open.argtypes=[ctypes.c_void_p,ctypes.c_uint64,ctypes.POINTER(Segment),ctypes.c_uint64,ctypes.c_uint64]
    library.perfsage_sys_open.restype=ctypes.c_void_p
    library.perfsage_sys_format.argtypes=[ctypes.c_void_p,ctypes.c_uint32,ctypes.POINTER(Field),ctypes.c_uint64,ctypes.c_int]
    library.perfsage_sys_format.restype=ctypes.c_int
    library.perfsage_sys_error.argtypes=[ctypes.c_void_p];library.perfsage_sys_error.restype=ctypes.c_char_p
    library.perfsage_sys_batch.argtypes=[ctypes.c_void_p,ctypes.c_uint64,ctypes.POINTER(ctypes.POINTER(Row)),
                                       ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(ctypes.c_uint64)]
    library.perfsage_sys_batch.restype=ctypes.c_int
    library.perfsage_sys_close.argtypes=[ctypes.c_void_p];library.perfsage_sys_close.restype=None
    return library


def iter_records(path,max_events,max_segment_bytes,identity_context,library,batch_size=4096):
    """Maintain reference order, budget and malformed-record semantics."""
    with Path(path).open('rb') as stream:
        formats,cmdlines,tgids,segments=_metadata(stream,max_segment_bytes)
        if identity_context is not None:
            identity_context.update(thread_process_ids=dict(tgids),thread_names=dict(cmdlines),sys_decoder_backend='cpp')
        # Copy-on-write mapping permits a C pointer without copying the file.
        # The decoder only reads it; keep mapping and pointer alive until close.
        with mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_COPY) as mapped:
            buffer=(ctypes.c_ubyte*len(mapped)).from_buffer(mapped)
            descriptors=(Segment*len(segments))(*(Segment(*item) for item in segments))
            # Negative budgets reject the first recognized record in the
            # reference implementation; never wrap them to unsigned infinity.
            handle=library.perfsage_sys_open(buffer,len(mapped),descriptors,len(segments),max(0,max_events))
            malformed=0
            try:
                if not handle:raise SysTraceError('native HiTrace decoder allocation failed')
                error=library.perfsage_sys_error(handle)
                if error:raise SysTraceError(error.decode('utf-8','replace'))
                register_formats(library,handle,formats)
                while True:
                    rows=ctypes.POINTER(Row)();text=ctypes.c_void_p();count=ctypes.c_uint64()
                    status=library.perfsage_sys_batch(handle,batch_size,ctypes.byref(rows),ctypes.byref(text),ctypes.byref(count))
                    for i in range(count.value):
                        row=rows[i];event=formats[row.id]
                        body=ctypes.string_at(text.value+row.body_offset,row.body_size).decode('utf-8','replace')
                        if row.malformed:
                            malformed+=1
                            if malformed<=3:LOG.warning('OpenHarmony .sys skipped malformed event record event=%s id=%d record=%d reason=%s',event.name,row.id,row.line,body)
                            continue
                        scheduler=None
                        if event.name in SCHEDULERS:
                            pairs=ctypes.string_at(text.value+row.values_offset,row.values_size).decode('utf-8','replace').split('\0')
                            values=dict(zip(pairs[0:-1:2],pairs[1:-1:2]))
                            scheduler=_semantic_scheduler(event.name,values)
                        marker=_semantic_marker(event.name,body) if event.name in MARKERS else None
                        name='<idle>' if row.pid==0 else cmdlines.get(row.pid,'<...>')
                        yield row.line,(name,row.pid,row.cpu,row.stamp,event.name,body,scheduler,marker)
                    if status:raise SysTraceError(library.perfsage_sys_error(handle).decode('utf-8','replace'))
                    if not count.value:break
            finally:
                if handle:library.perfsage_sys_close(handle)
                del buffer
            if malformed:LOG.warning('OpenHarmony .sys skipped malformed event records total=%d',malformed)
