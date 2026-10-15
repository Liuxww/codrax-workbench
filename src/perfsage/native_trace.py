"""PerfSage-owned indexed extraction for text ftrace/atrace.

Independent implementation; design references are recorded in docs/native-trace.md.
Wakers are event evidence, never silently promoted to blocking owners.
"""
from bisect import bisect_left, bisect_right
from array import array
from collections import defaultdict, OrderedDict
from .scheduler_episodes import ClosedEpisodeIndex
from pathlib import Path
from threading import RLock
import ctypes
import gzip
import hashlib
import io
import logging
import mmap
import os
import re
import struct
from itertools import accumulate
from time import monotonic,sleep

from .trace_adapters import (extract_systrace_html,extract_zip_trace,
                             TraceAdapterError,ZIP_SIGNATURES)
from .sys_trace import iter_event_records as iter_sys_event_records,SysTraceError
from .native_library import discover_native_library
from .trace_clock import realtime_sync_point, remember_clock_sync, is_clock_sync_event

LOG=logging.getLogger('perfsage.pipeline')
TRACE_PARSER_VERSION='trace-parser/21-async-endpoint-observations'
HEADER=re.compile(r'^\s*(?P<name>.+)-(?P<tid>\d+)\s+(?:\(\s*[^)]*\)\s+)?\[(?P<cpu>\d+)\]\s+\S+\s+(?P<seconds>\d+)\.(?P<fraction>\d{1,9}):\s+(?P<kind>[\w]+):\s*(?P<body>.*)$')
FIELD=re.compile(r'(?:^|\s)([A-Za-z_][A-Za-z0-9_]*)=(\S+)')
STATES={'running':'running_time_ms','runnable':'runnable_time_ms','sleep':'sleep_time_ms',
        'd':'uninterruptible_sleep_time_ms','io':'io_wait_time_ms'}
FIELD_EVENT_KINDS={
    'sched_switch','sched_wakeup','sched_wakeup_new','sched_waking','cpu_frequency','cpu_frequency_limits','cpu_idle',
    'sched_pi_setprio','sched_process_fork','task_newtask','sched_process_exit','sched_process_free',
    'sched_blocked_reason','binder_transaction','binder_transaction_received',
    'block_rq_issue','block_rq_insert','block_rq_complete',
    'mm_filemap_add_to_page_cache',
    'irq_handler_entry','irq_handler_exit','softirq_entry','softirq_exit','ipi_entry','ipi_exit',
}
FIELD_NAME=re.compile(r'^[A-Za-z_]\w*$')


def validate_present_fence_adapter(value):
    """Validate an explicit platform mapping for actual present signals.

    Event names are deliberately opt-in. A name containing ``fence`` is not
    evidence that the event is a display-present signal, so the generic trace
    reader never guesses one.
    """
    if value is None:
        value={}
    if not isinstance(value,dict):
        raise TraceExtractionError('present_fence_adapter must be an object')
    output=dict(value)
    output.setdefault('event_names',[])
    output.setdefault('display_field','display_id')
    output.setdefault('layer_field','layer_id')
    output.setdefault('sequence_field','active_sequence')
    output.setdefault('slot_field','slot_index')
    output.setdefault('refresh_hz_field','refresh_hz')
    output.setdefault('virtual_field','virtual_display')
    output.setdefault('assume_continuous',False)
    names=output['event_names']
    if not isinstance(names,list) or any(not isinstance(name,str) or not name.strip() for name in names):
        raise TraceExtractionError('present_fence_adapter.event_names must be a string array')
    names=list(dict.fromkeys(name.strip() for name in names))
    conflicts=sorted(set(names)&FIELD_EVENT_KINDS)
    if conflicts:
        raise TraceExtractionError('present_fence_adapter event conflicts with built-in event: '+','.join(conflicts))
    output['event_names']=names
    for key in ('display_field','layer_field','sequence_field','slot_field','refresh_hz_field','virtual_field'):
        field=output.get(key)
        if field is not None and (not isinstance(field,str) or not FIELD_NAME.match(field)):
            raise TraceExtractionError('present_fence_adapter.%s must be a field name or null' % key)
    if not isinstance(output['assume_continuous'],bool):
        raise TraceExtractionError('present_fence_adapter.assume_continuous must be boolean')
    return output


class TraceExtractionError(ValueError):
    pass


class NativeTraceLine(ctypes.Structure):
    _fields_=[('line_start',ctypes.c_uint64),('line_length',ctypes.c_uint64),
        ('name_start',ctypes.c_uint64),('name_length',ctypes.c_uint64),
        ('kind_start',ctypes.c_uint64),('kind_length',ctypes.c_uint64),
        ('body_start',ctypes.c_uint64),('body_length',ctypes.c_uint64),
        ('timestamp_ns',ctypes.c_int64),('tid',ctypes.c_int64),('cpu',ctypes.c_int64),
        ('line_number',ctypes.c_uint32),('valid',ctypes.c_uint32),
        ('semantic_a',ctypes.c_int64),('semantic_b',ctypes.c_int64),
        ('semantic_c',ctypes.c_int64),('semantic_d',ctypes.c_int64),
        ('semantic_kind',ctypes.c_int32),('semantic_status',ctypes.c_int32),
        ('prev_state',ctypes.c_int32),('success',ctypes.c_int32),
        ('semantic_flags',ctypes.c_uint32)]


class NativeStateInterval(ctypes.Structure):
    _fields_=[('start_ns',ctypes.c_int64),('end_ns',ctypes.c_int64),
        ('tid',ctypes.c_int64),('cpu',ctypes.c_int64),('state',ctypes.c_uint32),
        ('start_line',ctypes.c_uint32),('end_line',ctypes.c_uint32)]


class NativeWakeInterval(ctypes.Structure):
    _fields_=[('timestamp_ns',ctypes.c_int64),('waker_tid',ctypes.c_int64),
        ('wakee_tid',ctypes.c_int64),('wait_start_ns',ctypes.c_int64),
        ('exited_state',ctypes.c_uint32),('source_line',ctypes.c_uint32),
        ('wait_start_line',ctypes.c_uint32),('event_kind',ctypes.c_uint32)]


class NativeFunctionInterval(ctypes.Structure):
    _fields_=[('start_ns',ctypes.c_int64),('end_ns',ctypes.c_int64),
        ('owner_tid',ctypes.c_int64),('finish_tid',ctypes.c_int64),
        ('parent_index',ctypes.c_int64),('name_start',ctypes.c_uint64),
        ('name_length',ctypes.c_uint64),('cookie_start',ctypes.c_uint64),
        ('cookie_length',ctypes.c_uint64),('begin_line',ctypes.c_uint32),
        ('end_line',ctypes.c_uint32),('flags',ctypes.c_uint32)]


class NativeThreadStateSummary(ctypes.Structure):
    _fields_=[('tid',ctypes.c_int64),('running_ns',ctypes.c_uint64),
        ('runnable_ns',ctypes.c_uint64),('sleep_ns',ctypes.c_uint64),
        ('d_ns',ctypes.c_uint64),('interval_count',ctypes.c_uint64)]


class NativeEventKindSummary(ctypes.Structure):
    _fields_=[('kind_offset',ctypes.c_uint64),('kind_length',ctypes.c_uint32),
        ('reserved',ctypes.c_uint32),('count',ctypes.c_uint64)]


class NativeFunctionNameSummary(ctypes.Structure):
    _fields_=[('name_offset',ctypes.c_uint64),('count',ctypes.c_uint64),
        ('total_duration_ns',ctypes.c_uint64),('max_duration_ns',ctypes.c_uint64),
        ('first_start_ns',ctypes.c_int64),('last_end_ns',ctypes.c_int64),
        ('name_length',ctypes.c_uint32),('reserved',ctypes.c_uint32)]


class NativeFunctionCandidate(ctypes.Structure):
    _fields_=[('function_index',ctypes.c_uint64),('start_ns',ctypes.c_int64),
        ('end_ns',ctypes.c_int64),('owner_tid',ctypes.c_int64),
        ('finish_tid',ctypes.c_int64),('parent_index',ctypes.c_int64),
        ('name_offset',ctypes.c_uint64),('name_length',ctypes.c_uint32),
        ('begin_line',ctypes.c_uint32),('end_line',ctypes.c_uint32),('flags',ctypes.c_uint32)]


_TRACE_LEXER_LIBRARY=None


def discover_trace_lexer_library():
    """Return an explicit or locally built native library when available."""
    return discover_native_library()


def trace_lexer_library(required=False):
    global _TRACE_LEXER_LIBRARY
    if _TRACE_LEXER_LIBRARY is not None:return _TRACE_LEXER_LIBRARY
    path=discover_trace_lexer_library()
    if not path:
        if required:raise TraceExtractionError('build the native library with scripts/build_vnext_native.py to use the C++ trace lexer')
        return None
    try:
        library=ctypes.CDLL(str(Path(path).resolve()))
        library.perfsage_trace_lexer_abi.restype=ctypes.c_int
        if library.perfsage_trace_lexer_abi()!=3:raise TraceExtractionError('unsupported trace lexer ABI')
        pointer=ctypes.POINTER(NativeTraceLine)
        library.perfsage_lex_ftrace.argtypes=[ctypes.c_char_p,ctypes.c_size_t,pointer,
            ctypes.c_size_t,ctypes.c_size_t,ctypes.POINTER(ctypes.c_size_t)]
        library.perfsage_lex_ftrace.restype=ctypes.c_int
        if hasattr(library,'perfsage_lex_ftrace_alloc'):
            library.perfsage_lex_ftrace_alloc.argtypes=[ctypes.c_char_p,ctypes.c_size_t,ctypes.c_size_t,
                ctypes.POINTER(pointer),ctypes.POINTER(ctypes.c_size_t)]
            library.perfsage_lex_ftrace_alloc.restype=ctypes.c_int
            library.perfsage_free.argtypes=[ctypes.c_void_p];library.perfsage_free.restype=None
        if hasattr(library,'perfsage_scheduler_facts_alloc'):
            state_pointer=ctypes.POINTER(NativeStateInterval)
            wake_pointer=ctypes.POINTER(NativeWakeInterval)
            library.perfsage_scheduler_facts_alloc.argtypes=[ctypes.c_char_p,ctypes.c_size_t,ctypes.c_size_t,
                ctypes.POINTER(state_pointer),ctypes.POINTER(ctypes.c_size_t),
                ctypes.POINTER(wake_pointer),ctypes.POINTER(ctypes.c_size_t),ctypes.POINTER(ctypes.c_uint32)]
            library.perfsage_scheduler_facts_alloc.restype=ctypes.c_int
        if hasattr(library,'perfsage_extract_ftrace_alloc'):
            line_pointer=ctypes.POINTER(NativeTraceLine)
            state_pointer=ctypes.POINTER(NativeStateInterval);wake_pointer=ctypes.POINTER(NativeWakeInterval)
            function_pointer=ctypes.POINTER(NativeFunctionInterval)
            library.perfsage_extract_ftrace_alloc.argtypes=[ctypes.c_char_p,ctypes.c_size_t,ctypes.c_size_t,
                ctypes.POINTER(line_pointer),ctypes.POINTER(ctypes.c_size_t),
                ctypes.POINTER(state_pointer),ctypes.POINTER(ctypes.c_size_t),
                ctypes.POINTER(wake_pointer),ctypes.POINTER(ctypes.c_size_t),ctypes.POINTER(ctypes.c_uint32),
                ctypes.POINTER(function_pointer),ctypes.POINTER(ctypes.c_size_t),ctypes.POINTER(ctypes.c_uint32)]
            library.perfsage_extract_ftrace_alloc.restype=ctypes.c_int
        if hasattr(library,'perfsage_build_trace_index'):
            library.perfsage_build_trace_index.argtypes=[ctypes.c_char_p,ctypes.c_char_p,ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_uint64),ctypes.POINTER(ctypes.c_uint64)]
            library.perfsage_build_trace_index.restype=ctypes.c_int
        if hasattr(library,'perfsage_index_summaries_alloc'):
            thread_summary_pointer=ctypes.POINTER(NativeThreadStateSummary)
            event_summary_pointer=ctypes.POINTER(NativeEventKindSummary)
            library.perfsage_index_summaries_alloc.argtypes=[ctypes.c_char_p,
                ctypes.POINTER(thread_summary_pointer),ctypes.POINTER(ctypes.c_size_t),
                ctypes.POINTER(event_summary_pointer),ctypes.POINTER(ctypes.c_size_t)]
            library.perfsage_index_summaries_alloc.restype=ctypes.c_int
        if hasattr(library,'perfsage_index_function_catalog_alloc'):
            catalog_pointer=ctypes.POINTER(NativeFunctionNameSummary)
            library.perfsage_index_function_catalog_alloc.argtypes=[ctypes.c_char_p,
                ctypes.POINTER(catalog_pointer),ctypes.POINTER(ctypes.c_size_t)]
            library.perfsage_index_function_catalog_alloc.restype=ctypes.c_int
        if hasattr(library,'perfsage_index_select_functions_alloc'):
            candidate_pointer=ctypes.POINTER(NativeFunctionCandidate)
            library.perfsage_index_select_functions_alloc.argtypes=[ctypes.c_char_p,
                ctypes.POINTER(ctypes.c_uint64),ctypes.c_size_t,ctypes.c_size_t,
                ctypes.POINTER(candidate_pointer),ctypes.POINTER(ctypes.c_size_t)]
            library.perfsage_index_select_functions_alloc.restype=ctypes.c_int
        _TRACE_LEXER_LIBRARY=library;return library
    except (OSError,AttributeError) as exc:
        if required:raise TraceExtractionError('unable to load C++ trace lexer: '+str(exc)) from exc
        return None


def _scheduler_from_arrays(library,states,state_count,wakes,wake_count,status):
    if status!=1:return dict(status='clock_regression' if status==3 else 'fallback',states={},wakes={})
    state_names={1:'running',2:'runnable',3:'sleep',4:'d'};state_rows=defaultdict(list);wake_rows=defaultdict(list)
    try:
        for index in range(state_count):
            row=states[index]
            state_rows[int(row.tid)].append([int(row.start_ns),int(row.end_ns),state_names[int(row.state)],
                int(row.start_line),int(row.end_line),None if row.cpu<0 else int(row.cpu)])
        for index in range(wake_count):
            row=wakes[index];wait_start=None if row.wait_start_ns<0 else int(row.wait_start_ns)
            wake_rows[int(row.wakee_tid)].append(dict(timestamp_ns=int(row.timestamp_ns),
                waker_tid=int(row.waker_tid),wakee_tid=int(row.wakee_tid),source_line=int(row.source_line),
                exited_state=state_names.get(int(row.exited_state),'unknown'),wait_start_ns=wait_start,
                wait_start_line=int(row.wait_start_line) if wait_start is not None else None,
                emitter_context='task_or_interrupt_unresolved',causal_claim=False,
                event_kind={1:'sched_wakeup',2:'sched_wakeup_new',3:'sched_waking'}.get(int(row.event_kind),'unknown')))
    finally:
        if states:library.perfsage_free(states)
        if wakes:library.perfsage_free(wakes)
    return dict(status='observed',states=dict(state_rows),wakes=dict(wake_rows))


def _functions_from_arrays(library,data,functions,function_count,status):
    if status!=1:return dict(status='clock_regression' if status==3 else 'fallback',spans={})
    nodes=[];roots=defaultdict(list)
    try:
        for index in range(function_count):
            row=functions[index]
            node=dict(function_name=data[row.name_start:row.name_start+row.name_length].decode('utf-8'),
                start_ns=int(row.start_ns),end_ns=int(row.end_ns),begin_line=int(row.begin_line),
                end_line=int(row.end_line),children=[])
            if row.flags&1:
                node.update(async_marker=True,
                    cookie=data[row.cookie_start:row.cookie_start+row.cookie_length].decode('utf-8'),
                    owner_tid=int(row.owner_tid),finish_tid=int(row.finish_tid))
            nodes.append((node,int(row.owner_tid),int(row.parent_index)))
        for node,owner,parent in nodes:
            if parent>=0:nodes[parent][0]['children'].append(node)
            else:roots[owner].append(node)
    finally:
        if functions:library.perfsage_free(functions)
    return dict(status='observed',spans=dict(roots))


def native_scheduler_facts(data,max_line_bytes=65536):
    """Return native normalized scheduler facts or an explicit fallback status.

    This is a strict accelerator boundary: damaged/discontinuous input returns
    ``fallback`` and must be reconstructed by the Python integrity state
    machine.  It never publishes a partial native state ledger as complete.
    """
    if not isinstance(data,bytes):raise TypeError('data must be bytes')
    library=trace_lexer_library(True)
    method=getattr(library,'perfsage_scheduler_facts_alloc',None)
    if method is None:raise TraceExtractionError('native scheduler facts ABI unavailable')
    state_pointer=ctypes.POINTER(NativeStateInterval);wake_pointer=ctypes.POINTER(NativeWakeInterval)
    states=state_pointer();wakes=wake_pointer();state_count=ctypes.c_size_t();wake_count=ctypes.c_size_t()
    status=ctypes.c_uint32()
    code=method(data,len(data),max_line_bytes,ctypes.byref(states),ctypes.byref(state_count),
                ctypes.byref(wakes),ctypes.byref(wake_count),ctypes.byref(status))
    if code:
        if code==3:raise TraceExtractionError('trace input budget exceeded')
        if code==5:raise TraceExtractionError('only UTF-8 text Trace without NUL bytes is supported')
        raise TraceExtractionError('native scheduler extraction rejected input: '+str(code))
    return _scheduler_from_arrays(library,states,state_count.value,wakes,wake_count.value,status.value)


_COMPACT_HEADER=struct.Struct('<8sII'+'Q'*16)
_COMPACT_STATE=struct.Struct('<qqqqIII4x')
_COMPACT_WAKE=struct.Struct('<qqqqIIII')
_COMPACT_FUNCTION=struct.Struct('<qqqqqQIIII')
_COMPACT_EVENT=struct.Struct('<qqqQQIIII')
_COMPACT_THREAD=struct.Struct('<qQII')
_COMPACT_STATES={1:'running',2:'runnable',3:'sleep',4:'d'}


def build_compact_trace_index(path,index_path=None,max_line_bytes=65536):
    """Build the native single-pass semantic sidecar for a text Trace.

    The builder does not load the source file into Python memory.  Publication
    is atomic and a returned :class:`CompactTraceIndex` validates the source
    byte length before exposing any records.
    """
    source=Path(path).resolve()
    if index_path is None:index_path=source.with_name(source.name+'.psidx')
    index_path=Path(index_path).resolve();index_path.parent.mkdir(parents=True,exist_ok=True)
    library=trace_lexer_library(True);method=getattr(library,'perfsage_build_trace_index',None)
    if method is None:raise TraceExtractionError('native compact-index ABI unavailable; rebuild the C++ library')
    events=ctypes.c_uint64();issues=ctypes.c_uint64()
    code=method(os.fsencode(source),os.fsencode(index_path),max_line_bytes,
                ctypes.byref(events),ctypes.byref(issues))
    if code:
        messages={3:'trace line budget exceeded',6:'unable to open text Trace',7:'unable to publish compact index'}
        raise TraceExtractionError(messages.get(code,'native compact-index build failed: '+str(code)))
    result=CompactTraceIndex(index_path,source_path=source)
    if result.parsed_events!=events.value or result.quality_issues!=issues.value:
        result.close();raise TraceExtractionError('compact-index publication verification failed')
    return result


def _file_sha256(path):
    digest=hashlib.sha256()
    with Path(path).open('rb') as stream:
        while True:
            block=stream.read(4*1024*1024)
            if not block:break
            digest.update(block)
    return digest.hexdigest()


def ensure_compact_trace_index(path,cache_directory,source_sha256=None,max_line_bytes=65536,
                               lock_timeout_seconds=900):
    """Return a validated content/version-keyed sidecar, building it once.

    ``source_sha256`` should be supplied by the formal engine, which already
    hashes imported sources.  Omitting it is supported for standalone use but
    necessarily performs one source hash pass before the native parse pass.
    """
    source=Path(path).resolve();cache=Path(cache_directory).resolve();cache.mkdir(parents=True,exist_ok=True)
    source_sha256=source_sha256 or _file_sha256(source)
    library_path=discover_trace_lexer_library()
    if library_path is None:raise TraceExtractionError('native compact index requires the C++ library')
    library_path=Path(library_path)
    native_identity='%s:%s' % (library_path.stat().st_size,library_path.stat().st_mtime_ns)
    identity=hashlib.sha256(('%s\0%s\0%s\0%d' % (source_sha256,TRACE_PARSER_VERSION,
        native_identity,max_line_bytes)).encode('utf-8')).hexdigest()
    target=cache/(identity+'.psidx');lock=cache/(identity+'.lock')
    def open_valid():
        if not target.is_file():return None
        try:return CompactTraceIndex(target,source_path=source)
        except (OSError,TraceExtractionError):return None
    existing=open_valid()
    if existing is not None:return existing
    started=monotonic();descriptor=None
    while descriptor is None:
        try:
            descriptor=os.open(str(lock),os.O_CREAT|os.O_EXCL|os.O_WRONLY)
            os.write(descriptor,('%d\n' % os.getpid()).encode('ascii'))
        except FileExistsError:
            existing=open_valid()
            if existing is not None:return existing
            if monotonic()-started>=lock_timeout_seconds:
                raise TraceExtractionError('timed out waiting for compact-index builder: '+str(lock))
            sleep(0.1)
    try:
        existing=open_valid()
        if existing is not None:return existing
        return build_compact_trace_index(source,target,max_line_bytes)
    finally:
        os.close(descriptor)
        try:lock.unlink()
        except FileNotFoundError:pass


class CompactTraceIndex:
    """Read-only mmap view of native scheduling, wake and function facts."""
    def __init__(self,path,source_path=None):
        self._text_cache={}
        self.path=Path(path).resolve();self._stream=self.path.open('rb')
        self._map=mmap.mmap(self._stream.fileno(),0,access=mmap.ACCESS_READ)
        try:
            if len(self._map)<_COMPACT_HEADER.size:raise TraceExtractionError('truncated compact index')
            values=_COMPACT_HEADER.unpack_from(self._map)
            if values[0].rstrip(b'\0')!=b'PSIDX02' or values[1]!=2 or values[2]!=_COMPACT_HEADER.size:
                raise TraceExtractionError('unsupported compact index')
            (self.source_size,self.state_offset,self.state_count,self.wake_offset,self.wake_count,
             self.function_offset,self.function_count,self.event_offset,self.event_count,
             self.thread_offset,self.thread_count,
             self.string_offset,self.string_size,self.parsed_lines,self.parsed_events,
             self.quality_issues)=values[3:]
            if source_path is not None and Path(source_path).stat().st_size!=self.source_size:
                raise TraceExtractionError('compact index does not match source size')
            sections=((self.state_offset,self.state_count,_COMPACT_STATE.size),
                      (self.wake_offset,self.wake_count,_COMPACT_WAKE.size),
                      (self.function_offset,self.function_count,_COMPACT_FUNCTION.size),
                      (self.event_offset,self.event_count,_COMPACT_EVENT.size),
                      (self.thread_offset,self.thread_count,_COMPACT_THREAD.size),
                      (self.string_offset,self.string_size,1))
            if any(offset<_COMPACT_HEADER.size or offset+count*width>len(self._map)
                   for offset,count,width in sections):
                raise TraceExtractionError('compact index section is out of bounds')
        except Exception:
            self.close();raise

    def close(self):
        cache=getattr(self,'_text_cache',None)
        if cache is not None:cache.clear()
        mapping=getattr(self,'_map',None)
        if mapping is not None:self._map=None;mapping.close()
        stream=getattr(self,'_stream',None)
        if stream is not None:self._stream=None;stream.close()

    def __enter__(self):return self
    def __exit__(self,*_):self.close()

    def _string(self,offset,length):
        if offset+length>self.string_size:raise TraceExtractionError('compact-index string is out of bounds')
        key=(offset,length)
        cached=self._text_cache.get(key)
        if cached is not None:return cached
        start=self.string_offset+offset
        value=self._map[start:start+length].decode('utf-8','replace')
        # Interned event kinds and short policy payloads repeat millions of
        # times. Do not retain an unbounded decoded copy of the string arena.
        if length<=128:
            if len(self._text_cache)>=8192:self._text_cache.clear()
            self._text_cache[key]=value
        return value

    @property
    def metadata(self):
        return dict(source_size=self.source_size,parsed_lines=self.parsed_lines,
            parsed_events=self.parsed_events,quality_issues=self.quality_issues,
            states=self.state_count,wakes=self.wake_count,functions=self.function_count,
            resource_events=self.event_count,threads=self.thread_count,
            index_size=len(self._map),format='psidx/2')

    def thread_names(self):
        output={}
        for index in range(self.thread_count):
            tid,offset,length,_=_COMPACT_THREAD.unpack_from(self._map,
                self.thread_offset+index*_COMPACT_THREAD.size)
            output[str(tid)]=self._string(offset,length)
        return output

    def thread_process_ids(self):
        candidates=defaultdict(set)
        for event in self.iter_resource_events(kinds=['__thread_process']):
            candidates[str(event['emitter_tid'])].add(int(event['body'].split('=',1)[1]))
        return {tid:next(iter(pids)) for tid,pids in candidates.items() if len(pids)==1}

    def global_summary(self):
        """Return bounded native aggregates for shallow anomaly discovery."""
        library=trace_lexer_library(True)
        method=getattr(library,'perfsage_index_summaries_alloc',None)
        if method is None:
            raise TraceExtractionError('native compact-summary ABI unavailable; rebuild the C++ library')
        thread_pointer=ctypes.POINTER(NativeThreadStateSummary)
        event_pointer=ctypes.POINTER(NativeEventKindSummary)
        threads=thread_pointer();events=event_pointer()
        thread_count=ctypes.c_size_t();event_count=ctypes.c_size_t()
        code=method(os.fsencode(self.path),ctypes.byref(threads),ctypes.byref(thread_count),
                    ctypes.byref(events),ctypes.byref(event_count))
        if code:raise TraceExtractionError('native compact-summary rejected index: '+str(code))
        names=self.thread_names();thread_rows=[];event_rows={}
        try:
            for position in range(thread_count.value):
                row=threads[position]
                thread_rows.append(dict(thread_id=int(row.tid),thread_name=names.get(str(row.tid),''),
                    running_time_ms=row.running_ns/1_000_000,
                    runnable_time_ms=row.runnable_ns/1_000_000,
                    sleep_time_ms=row.sleep_ns/1_000_000,
                    uninterruptible_sleep_time_ms=row.d_ns/1_000_000,
                    interval_count=int(row.interval_count)))
            for position in range(event_count.value):
                row=events[position]
                event_rows[self._string(int(row.kind_offset),int(row.kind_length))]=int(row.count)
        finally:
            if threads:library.perfsage_free(threads)
            if events:library.perfsage_free(events)
        return dict(thread_states=thread_rows,resource_event_counts=event_rows)

    def function_catalog(self):
        """Return unique function names and numeric aggregates from C++."""
        library=trace_lexer_library(True)
        method=getattr(library,'perfsage_index_function_catalog_alloc',None)
        if method is None:
            raise TraceExtractionError('native function-catalog ABI unavailable; rebuild the C++ library')
        pointer_type=ctypes.POINTER(NativeFunctionNameSummary);rows=pointer_type();count=ctypes.c_size_t()
        code=method(os.fsencode(self.path),ctypes.byref(rows),ctypes.byref(count))
        if code:raise TraceExtractionError('native function catalog rejected index: '+str(code))
        output=[]
        try:
            for position in range(count.value):
                row=rows[position]
                output.append(dict(name_offset=int(row.name_offset),name=self._string(
                    int(row.name_offset),int(row.name_length)),count=int(row.count),
                    total_duration_ns=int(row.total_duration_ns),max_duration_ns=int(row.max_duration_ns),
                    first_start_ns=int(row.first_start_ns),last_end_ns=int(row.last_end_ns)))
        finally:
            if rows:library.perfsage_free(rows)
        return output

    def select_functions(self,name_offsets=(),fallback_limit=0):
        """Materialize records selected by Python policy through one native call."""
        offsets=sorted({int(value) for value in name_offsets})
        if any(value<0 or value>=self.string_size for value in offsets):
            raise ValueError('function name offset is outside the compact string table')
        if isinstance(fallback_limit,bool) or int(fallback_limit)<0:
            raise ValueError('fallback_limit must be a nonnegative integer')
        library=trace_lexer_library(True)
        method=getattr(library,'perfsage_index_select_functions_alloc',None)
        if method is None:
            raise TraceExtractionError('native function-selection ABI unavailable; rebuild the C++ library')
        offset_array=(ctypes.c_uint64*len(offsets))(*offsets) if offsets else None
        pointer_type=ctypes.POINTER(NativeFunctionCandidate);rows=pointer_type();count=ctypes.c_size_t()
        code=method(os.fsencode(self.path),offset_array,len(offsets),int(fallback_limit),
                    ctypes.byref(rows),ctypes.byref(count))
        if code:raise TraceExtractionError('native function selection rejected index: '+str(code))
        output=[]
        try:
            for position in range(count.value):
                row=rows[position]
                output.append(dict(id=int(row.function_index),
                    parent_id=None if row.parent_index<0 else int(row.parent_index),
                    function_name=self._string(int(row.name_offset),int(row.name_length)),
                    start_ns=int(row.start_ns),end_ns=int(row.end_ns),owner_tid=int(row.owner_tid),
                    finish_tid=(int(row.finish_tid) if row.flags&1 else None),
                    begin_line=int(row.begin_line),end_line=int(row.end_line),async_marker=bool(row.flags&1)))
        finally:
            if rows:library.perfsage_free(rows)
        return output

    def states(self,thread_id=None,start_ns=None,end_ns=None):
        output=[]
        for index in range(self.state_count):
            row=_COMPACT_STATE.unpack_from(self._map,self.state_offset+index*_COMPACT_STATE.size)
            left,right,tid,cpu,state,first,last=row
            if thread_id is not None and tid!=int(thread_id):continue
            if start_ns is not None and right<=int(start_ns):continue
            if end_ns is not None and left>=int(end_ns):continue
            output.append([left,right,_COMPACT_STATES.get(state,'unknown'),first,last,None if cpu<0 else cpu])
        return output

    def iter_state_records(self):
        for position in range(self.state_count):
            yield _COMPACT_STATE.unpack_from(self._map,
                self.state_offset+position*_COMPACT_STATE.size)

    def wakes(self,wakee_tid=None,start_ns=None,end_ns=None):
        return list(self.iter_wakes(wakee_tid,start_ns,end_ns))

    def iter_wakes(self,wakee_tid=None,start_ns=None,end_ns=None,*,positions=None):
        for index in range(self.wake_count) if positions is None else positions:
            row=_COMPACT_WAKE.unpack_from(self._map,self.wake_offset+index*_COMPACT_WAKE.size)
            stamp,waker,wakee,wait_start,state,line,wait_line,event_kind=row
            if wakee_tid is not None and wakee!=int(wakee_tid):continue
            if start_ns is not None and stamp<int(start_ns):continue
            if end_ns is not None and stamp>=int(end_ns):continue
            yield dict(timestamp_ns=stamp,waker_tid=waker,wakee_tid=wakee,
                wait_start_ns=None if wait_start<0 else wait_start,
                exited_state=_COMPACT_STATES.get(state,'unknown'),source_line=line,
                wait_start_line=wait_line or None,event_kind={1:'sched_wakeup',2:'sched_wakeup_new',
                3:'sched_waking'}.get(event_kind,'unknown'),
                emitter_context='task_or_interrupt_unresolved',causal_claim=False)

    def functions(self,thread_id=None,start_ns=None,end_ns=None):
        return list(self.iter_functions(thread_id,start_ns,end_ns))

    def iter_functions(self,thread_id=None,start_ns=None,end_ns=None,*,positions=None):
        for index in range(self.function_count) if positions is None else positions:
            row=_COMPACT_FUNCTION.unpack_from(self._map,self.function_offset+index*_COMPACT_FUNCTION.size)
            left,right,owner,finish,parent,name_offset,name_length,first,last,flags=row
            if thread_id is not None and owner!=int(thread_id):continue
            if start_ns is not None and right<=int(start_ns):continue
            if end_ns is not None and left>=int(end_ns):continue
            yield dict(id=index,parent_id=None if parent<0 else parent,
                function_name=self._string(name_offset,name_length),start_ns=left,end_ns=right,
                owner_tid=owner,finish_tid=(finish if flags&1 else None),begin_line=first,end_line=last,
                async_marker=bool(flags&1))

    def resource_events(self,kinds=None,thread_id=None,start_ns=None,end_ns=None):
        """Return indexed non-scheduler facts without reopening the Trace."""
        return list(self.iter_resource_events(kinds,thread_id,start_ns,end_ns))

    def iter_resource_events(self,kinds=None,thread_id=None,start_ns=None,end_ns=None,*,positions=None):
        selected=None if kinds is None else {str(value) for value in kinds}
        for index in range(self.event_count) if positions is None else positions:
            row=_COMPACT_EVENT.unpack_from(self._map,self.event_offset+index*_COMPACT_EVENT.size)
            stamp,tid,cpu,kind_offset,body_offset,kind_length,body_length,line,_=row
            if thread_id is not None and tid!=int(thread_id):continue
            if start_ns is not None and stamp<int(start_ns):continue
            if end_ns is not None and stamp>=int(end_ns):continue
            kind=self._string(kind_offset,kind_length)
            if selected is not None and kind not in selected:continue
            yield dict(timestamp_ns=stamp,emitter_tid=tid,cpu=cpu,event=kind,
                body=self._string(body_offset,body_length),source_line=line)


def trace_records(path,max_bytes,max_line_bytes,lexer_backend='auto',preloaded_data=None,native_context=None,
                  source_digest=None,max_events=1000000):
    """Yield physical line bytes plus an optional native parsed header."""
    path=Path(path);compressed=False
    if preloaded_data is None:
        with path.open('rb') as probe:compressed=probe.read(2)==b'\x1f\x8b'
    direct_sys=(preloaded_data is None and path.suffix.lower()=='.sys')
    if direct_sys:
        if path.stat().st_size>max_bytes:raise TraceExtractionError('trace byte budget exceeded')
        # Hash the immutable binary source, not a decoded representation. The
        # event reader seeks between metadata and raw segments and therefore
        # cannot safely share the digest stream.
        if source_digest is not None:
            with path.open('rb') as stream:
                for block in iter(lambda:stream.read(4*1024*1024),b''):source_digest.update(block)
        if native_context is not None:
            native_context['scheduler']={'status':'fallback','states':{},'wakes':{}}
            native_context['markers']={'status':'fallback','spans':{}}
        try:
            for line,event in iter_sys_event_records(path,max_events=max_events,
                                                     max_segment_bytes=max_bytes,identity_context=native_context,
                                                     **({'backend':lexer_backend} if lexer_backend!='python' else {})):
                # Direct binary event tuple: no systrace line is materialized
                # and the text header regex is never involved.
                if len(event[5].encode('utf-8'))>max_line_bytes:
                    raise TraceExtractionError('decoded event exceeds record budget')
                yield line,b'',event
        except SysTraceError as exc:
            raise TraceExtractionError('invalid OpenHarmony .sys Trace: '+str(exc)) from exc
        return
    library=None if compressed or lexer_backend=='python' else trace_lexer_library(lexer_backend=='cpp')
    # The allocating native ABI is intentionally used only for bounded
    # buffers.  Keeping the complete input, native row vector, returned row
    # array and Python facts resident at once gives multi-hundred-MiB traces a
    # several-times-input peak and can terminate the process before Python can
    # report an error.  Split only on physical line boundaries; the Python
    # semantic state machine below remains alive across chunks.
    if (library is not None and preloaded_data is None and
            path.stat().st_size>32*1024*1024):
        # Four MiB keeps the transient native row buffer bounded on dense
        # traces. The retained semantic facts, not lexer call overhead, are
        # the dominant cost at this scale; callers can still tune 1..128 MiB.
        try:chunk_bytes=int(os.environ.get('PERFSAGE_TRACE_CHUNK_BYTES',4*1024*1024))
        except ValueError:raise TraceExtractionError('PERFSAGE_TRACE_CHUNK_BYTES must be an integer')
        if chunk_bytes<1024*1024 or chunk_bytes>128*1024*1024:
            raise TraceExtractionError('PERFSAGE_TRACE_CHUNK_BYTES must be between 1 MiB and 128 MiB')
        consumed=0;line_offset=0;pending=b''
        if native_context is not None:
            native_context['scheduler']={'status':'fallback','states':{},'wakes':{}}
            native_context['markers']={'status':'fallback','spans':{}}
        with path.open('rb') as stream:
            while True:
                block=stream.read(chunk_bytes)
                if block:
                    consumed+=len(block)
                    if consumed>max_bytes:raise TraceExtractionError('trace input budget exceeded')
                    if source_digest is not None:source_digest.update(block)
                    pending+=block
                if not block:
                    data=pending;pending=b''
                else:
                    boundary=pending.rfind(b'\n')
                    if boundary<0:
                        if len(pending)>max_line_bytes:
                            raise TraceExtractionError('trace input budget exceeded')
                        continue
                    data=pending[:boundary+1];pending=pending[boundary+1:]
                if data:
                    for local_line,raw,header in trace_records(
                            path,len(data),max_line_bytes,lexer_backend,
                            preloaded_data=data,native_context=None,source_digest=None):
                        yield line_offset+local_line,raw,header
                    line_offset+=data.count(b'\n')
                if not block:break
                if len(pending)>max_line_bytes:
                    raise TraceExtractionError('trace input budget exceeded')
        return
    if library is not None:
        data=preloaded_data if preloaded_data is not None else path.read_bytes()
        if not isinstance(data,bytes):raise TypeError('preloaded_data must be bytes')
        if len(data)>max_bytes:raise TraceExtractionError('trace input budget exceeded')
        if source_digest is not None:source_digest.update(data)
        required=ctypes.c_size_t(0);allocated=None;native_markers_complete=False
        if native_context is not None and hasattr(library,'perfsage_extract_ftrace_alloc'):
            pointer=ctypes.POINTER(NativeTraceLine);allocated=pointer()
            state_pointer=ctypes.POINTER(NativeStateInterval);states=state_pointer()
            wake_pointer=ctypes.POINTER(NativeWakeInterval);wakes=wake_pointer()
            function_pointer=ctypes.POINTER(NativeFunctionInterval);functions=function_pointer()
            state_count=ctypes.c_size_t();wake_count=ctypes.c_size_t();function_count=ctypes.c_size_t()
            status=ctypes.c_uint32();marker_status=ctypes.c_uint32()
            code=library.perfsage_extract_ftrace_alloc(data,len(data),max_line_bytes,
                ctypes.byref(allocated),ctypes.byref(required),ctypes.byref(states),ctypes.byref(state_count),
                ctypes.byref(wakes),ctypes.byref(wake_count),ctypes.byref(status),
                ctypes.byref(functions),ctypes.byref(function_count),ctypes.byref(marker_status))
            rows=allocated
            if not code:
                scheduler_result=_scheduler_from_arrays(library,states,state_count.value,
                    wakes,wake_count.value,status.value)
                marker_result=_functions_from_arrays(library,data,functions,function_count.value,
                    marker_status.value)
                native_markers_complete=marker_result.get('status')=='observed'
                if native_context is not None:
                    native_context['scheduler']=scheduler_result;native_context['markers']=marker_result
        elif hasattr(library,'perfsage_lex_ftrace_alloc') and preloaded_data is None:
            pointer=ctypes.POINTER(NativeTraceLine);allocated=pointer()
            code=library.perfsage_lex_ftrace_alloc(data,len(data),max_line_bytes,
                ctypes.byref(allocated),ctypes.byref(required))
            rows=allocated
        else:
            # Compatibility with ABI-1 libraries built before the allocating
            # entry point: still avoid the old count/fill double scan.
            capacity=data.count(b'\n')+(0 if data.endswith(b'\n') else 1)
            rows=(NativeTraceLine*capacity)()
            code=library.perfsage_lex_ftrace(data,len(data),rows,len(rows),max_line_bytes,ctypes.byref(required))
        if code:
            if code==3:raise TraceExtractionError('trace input budget exceeded')
            if code==5:raise TraceExtractionError('only UTF-8 text Trace without NUL bytes is supported')
            raise TraceExtractionError('native trace lexer rejected input: '+str(code))
        name_cache={};kind_cache={};text_cache={}
        def decoded_text(start,length,encoding='utf-8'):
            raw=data[start:start+length]
            cached=text_cache.get(raw)
            if cached is None:
                cached=raw.decode(encoding)
                # Marker names are usually repetitive, but a Trace may carry
                # high-cardinality dynamic labels.  Keep interning bounded so
                # acceleration cannot turn those labels into an unbounded
                # second copy of the input.
                if len(text_cache)<4096:text_cache[raw]=cached
            return cached
        try:
            for position in range(required.value):
                row=rows[position]
                header=None
                if row.valid:
                    scheduler=None;marker=None
                    if row.semantic_status==1:
                        flags=int(row.semantic_flags)
                        if row.semantic_kind==1:
                            state={1:'R',2:'R+',3:'S',4:'D',5:'I',6:'X',7:'Z',8:'T',9:'t',10:'P'}[row.prev_state]
                            scheduler=dict(kind='switch',prev_pid=int(row.semantic_a),next_pid=int(row.semantic_b),
                                prev_prio=int(row.semantic_c) if flags&4 else None,
                                next_prio=int(row.semantic_d) if flags&8 else None,prev_state=state)
                        elif row.semantic_kind==2:
                            scheduler=dict(kind='wakeup',pid=int(row.semantic_a),
                                success=int(row.success) if flags&32 else None)
                        elif row.semantic_kind in (3,4,5,6) and not native_markers_complete:
                            action={3:'B',4:'E',5:'S',6:'F'}[row.semantic_kind]
                            marker=dict(action=action)
                            if action!='E':
                                marker.update(pid=int(row.semantic_a),
                                    name=decoded_text(row.semantic_b,row.semantic_c))
                            if action in ('S','F'):
                                marker['cookie']=decoded_text(row.semantic_d,row.semantic_flags)
                    # A tuple avoids one dictionary allocation per event.  Do
                    # not copy the entire physical line: only malformed rows
                    # need it for integrity-barrier diagnostics.
                    # A successfully typed scheduler row is consumed entirely
                    # from native numeric columns below.  Decoding its body
                    # would allocate a Python string for the hottest event
                    # family only to discard it immediately.
                    keep_info=(scheduler is not None and row.semantic_kind==1 and
                               data.find(b'next_info=',row.body_start,row.body_start+row.body_length)>=0)
                    body='' if scheduler is not None and not keep_info or (native_markers_complete and
                        row.semantic_kind in (3,4,5,6)) else data[
                        row.body_start:row.body_start+row.body_length].decode('utf-8')
                    tid_value=int(row.tid)
                    name_raw=data[row.name_start:row.name_start+row.name_length]
                    cached_name=name_cache.get(tid_value)
                    if cached_name is None or cached_name[0]!=name_raw:
                        cached_name=(name_raw,name_raw.decode('utf-8'));name_cache[tid_value]=cached_name
                    kind_raw=data[row.kind_start:row.kind_start+row.kind_length]
                    kind=kind_cache.get(kind_raw)
                    if kind is None:kind=kind_raw.decode('ascii');kind_cache[kind_raw]=kind
                    header=(cached_name[1],tid_value,int(row.cpu),int(row.timestamp_ns),kind,
                        body,scheduler,marker)
                    raw=b''
                else:
                    raw=data[row.line_start:row.line_start+row.line_length]
                yield int(row.line_number),raw,header
        finally:
            if allocated:library.perfsage_free(allocated)
        return
    opener=((lambda:gzip.open(str(path),'rb')) if compressed else
            (lambda:io.BytesIO(preloaded_data)) if preloaded_data is not None else
            (lambda:path.open('rb')))
    with opener() as stream:
        consumed=0;line=0
        while True:
            raw=stream.readline(max_line_bytes+1)
            if not raw:break
            if source_digest is not None:source_digest.update(raw)
            line+=1;consumed+=len(raw)
            if consumed>max_bytes or len(raw)>max_line_bytes:raise TraceExtractionError('trace input budget exceeded')
            yield line,raw.rstrip(b'\r\n'),None


def parsed_fields(body):
    values=defaultdict(list)
    for name,value in FIELD.findall(body):
        values[name].append(value)
    return values


def integer_field(body,name,fields=None):
    values=(fields if fields is not None else parsed_fields(body)).get(name,[])
    if len(values)!=1 or not values[0].isdigit():
        raise TraceExtractionError('missing, duplicate or invalid '+name)
    return int(values[0])


def optional_integer_field(body,name,fields=None):
    values=(fields if fields is not None else parsed_fields(body)).get(name,[])
    return int(values[0]) if len(values)==1 and values[0].isdigit() else None


def optional_integer_field_auto(body,name,fields=None):
    """Read a single decimal or explicitly-prefixed integer field."""
    values=(fields if fields is not None else parsed_fields(body)).get(name,[])
    if len(values)!=1:return None
    try:return int(values[0],0)
    except ValueError:return None


def microseconds(value):
    if isinstance(value,bool) or not isinstance(value,int) or value<0:
        raise TraceExtractionError('timestamps must be nonnegative integer microseconds')
    return value*1000


class StateIndex:
    def __init__(self,rows):
        self.rows=sorted(rows)
        if any(right[0]<left[1] for left,right in zip(self.rows,self.rows[1:])):
            raise TraceExtractionError('overlapping scheduler intervals; refusing ambiguous totals')
        # Python integers and list slots cost several times their 64-bit
        # payload.  A large Trace used to duplicate every interval boundary
        # into starts, ends and five prefix lists, making the query index much
        # larger than the parsed facts.  Packed arrays preserve bisect/index
        # semantics while keeping these secondary indices at their actual
        # numeric size.
        self.starts=array('q',(r[0] for r in self.rows))
        self.ends=array('q',(r[1] for r in self.rows))
        # Keep the previous unpacking error for incomplete interval rows.
        if any(len(row)<3 for row in self.rows):
            for a,b,state,*_ in self.rows:pass
        self.prefix={name:array('q',accumulate(
            (row[1]-row[0] if name==row[2] else 0 for row in self.rows),initial=0))
            for name in STATES}

    def totals(self,a,b):
        lo=bisect_right(self.ends,a); hi=bisect_left(self.starts,b)
        totals={s:0 for s in STATES}
        if hi<=lo:
            return totals
        totals={s:v[hi]-v[lo] for s,v in self.prefix.items()}
        first,last=self.rows[lo],self.rows[hi-1]
        if first[2] in totals:totals[first[2]]-=max(0,a-first[0])
        if last[2] in totals:totals[last[2]]-=max(0,last[1]-b)
        return totals

    def slices(self,a,b):
        lo=bisect_right(self.ends,a); hi=bisect_left(self.starts,b)
        return [dict(start_time_us=max(a,x)/1000,duration_us=(min(b,y)-max(a,x))/1000,
            state=state,source_lines=[first,last],cpu=(rest[0] if rest else None))
            for x,y,state,first,last,*rest in self.rows[lo:hi]]


class TextTraceSession:
    def __init__(self,path,*,max_bytes=256*1024*1024,max_events=1000000,max_line_bytes=65536,
                 lexer_backend='auto',present_fence_adapter=None):
        self.path=Path(path).resolve()
        present_adapter=validate_present_fence_adapter(present_fence_adapter)
        present_event_names=set(present_adapter['event_names'])
        if self.path.stat().st_size>max_bytes:
            raise TraceExtractionError('trace byte budget exceeded')
        with self.path.open('rb') as probe:head=probe.read(min(max_bytes,1024*1024))
        compressed=head.startswith(b'\x1f\x8b');preloaded_data=None
        self.source_format=('openharmony_sys' if self.path.suffix.lower()=='.sys' else
                            'gzip_text_ftrace' if compressed else 'text_ftrace')
        stripped=head.lstrip().lower()
        if not compressed and head.startswith(ZIP_SIGNATURES):
            try:preloaded_data,self.source_format,self.archive_member=extract_zip_trace(
                    self.path,max_bytes,present_event_names)
            except TraceAdapterError as exc:raise TraceExtractionError(str(exc)) from exc
        elif not compressed and stripped.startswith((b'<html',b'<!doctype',b'<script')):
            try:preloaded_data=extract_systrace_html(self.path.read_bytes(),max_bytes,present_event_names)
            except TraceAdapterError as exc:raise TraceExtractionError(str(exc)) from exc
            self.source_format='html_systrace'
        self.lexer_backend=('python_gzip' if compressed else 'cpp' if lexer_backend=='cpp' or
            (lexer_backend=='auto' and trace_lexer_library(False) is not None) else 'python')
        self.names={}; self.quality=[]; self.event_count=0; self.quality_issue_count=0
        self.clock_sync_points=[];self.async_marker_endpoints=[]
        quality_log_counts=defaultdict(int);quality_logged=set()
        states=defaultdict(list); spans=defaultdict(list); wakes=defaultdict(list)
        priorities=defaultdict(list); next_info=defaultdict(list)
        cpu_frequencies=defaultdict(list);cpu_frequency_limits=defaultdict(list)
        cpu_idle_active={};cpu_idle_intervals=[]
        blocked_reasons=defaultdict(list); binder_events=[]; io_intervals=[]; pending_io=defaultdict(list)
        filemap_events=[]
        present_signals=[]
        thread_lifecycles=defaultdict(list);lifecycle_live={};lifecycle_sequence=defaultdict(int)
        # Codrax keeps interrupt duration lanes separated by family, CPU and
        # typed vector.  Do the same here: an exit on another CPU/vector must
        # never close an unrelated entry merely because it is adjacent.
        interrupt_stacks=defaultdict(list); interrupt_intervals=[]
        active={}; stacks=defaultdict(list);async_pending=defaultdict(list); last_cpu={}; running_cpu={}
        last=0; first=None
        native_schedule=None;native_markers=None;native_context={};native_context_checked=False
        process_candidates=defaultdict(set)
        # For direct, uncompressed text input, compute source identity during
        # the mandatory parse scan.  This avoids a second full-file read while
        # preserving the same SHA-256 integrity check used by the cache.
        digest_during_parse=(hashlib.sha256() if not compressed and preloaded_data is None else None)
        self.scheduler_backend='python';self.marker_backend='python'
        def issue(line,reason):
            self.quality_issue_count+=1
            quality_log_counts[reason]+=1
            if len(self.quality)<20:
                self.quality.append(dict(line=line,reason=reason))
            # Keep one actionable source location per failure class. Repeated
            # events are summarized after indexing instead of flooding batch
            # analysis logs with thousands of equivalent warnings.
            if reason not in quality_logged and len(quality_logged)<8:
                quality_logged.add(reason)
                LOG.warning('stage=native_trace status=partial path=%s line=%d reason=%s',self.path,line,reason)
        def damage(line,reason):
            # Unknown physical damage may invalidate every open continuity.
            issue(line,reason)
            active.clear(); stacks.clear();async_pending.clear(); running_cpu.clear()
        def scheduler_damage(line,reason,tids=(),cpu=None):
            issue(line,reason)
            if tids:
                for target in tids:active.pop(target,None)
            else:active.clear()
            if cpu is None:running_cpu.clear()
            else:running_cpu.pop(cpu,None)
        def marker_damage(line,reason,owner=None):
            issue(line,reason)
            if owner is None:stacks.clear();async_pending.clear()
            else:stacks.pop(owner,None)
        def interrupt_damage(line,reason):
            issue(line,reason);interrupt_stacks.clear()
        def observe_lifecycle(target,stamp,line,authority='first_observed_event'):
            if not target:return
            if target not in lifecycle_live:
                lifecycle_sequence[target]+=1
                item=dict(thread_id=target,incarnation=lifecycle_sequence[target],start_ns=stamp,end_ns=None,
                          start_line=line,start_authority=authority,end_line=None,end_authority=None)
                lifecycle_live[target]=item;thread_lifecycles[target].append(item)
        def close_lifecycle(target,stamp,line,authority):
            if not target:return
            item=lifecycle_live.pop(target,None)
            if item is None:
                issue(line,'thread_lifecycle_end_without_observed_start')
                return
            if stamp<item['start_ns']:
                issue(line,'thread_lifecycle_clock_regression')
                return
            item.update(end_ns=stamp,end_line=line,end_authority=authority)
        def change(tid,stamp,state,line,cpu_id=None):
            if tid==0:
                return
            old=active.get(tid)
            if old and stamp<old[0]:
                scheduler_damage(line,'thread_clock_regression',(tid,)); old=None
            if old and stamp>old[0] and old[1] in STATES:
                states[tid].append((old[0],stamp,old[1],old[2],line,old[3]))
            active[tid]=(stamp,state,line,cpu_id)
        for line,raw,native_header in trace_records(self.path,max_bytes,max_line_bytes,lexer_backend,
                                                     preloaded_data=preloaded_data,native_context=native_context,
                                                     source_digest=digest_during_parse,max_events=max_events):
                self.line_count=line
                if not native_context_checked and self.lexer_backend=='cpp':
                    candidate=native_context.get('scheduler');marker_candidate=native_context.get('markers')
                    native_schedule=candidate if candidate and candidate.get('status')=='observed' else None
                    native_markers=(marker_candidate if marker_candidate and
                                    marker_candidate.get('status')=='observed' else None)
                    self.scheduler_backend='cpp' if native_schedule is not None else 'python'
                    self.marker_backend='cpp' if native_markers is not None else 'python'
                    native_context_checked=True
                if native_header:
                    text=None
                else:
                    try:text=raw.decode('utf-8').rstrip()
                    except UnicodeDecodeError as exc:raise TraceExtractionError('only UTF-8 text Trace is supported') from exc
                    if '\x00' in text or text.lstrip().startswith(('<html','<!DOCTYPE','<script')):
                        raise TraceExtractionError('binary or HTML Trace is not supported')
                    if not text.strip() or text.lstrip().startswith('#'):continue
                match=native_header or HEADER.match(text)
                if not match:
                    # Codrax reference uses family-scoped integrity barriers:
                    # unrelated prose cannot poison scheduler and marker facts.
                    if any(token in text for token in ('sched_switch:','sched_wakeup:','sched_waking:')):
                        scheduler_damage(line,'unparsed_scheduler_line')
                    elif any(token in text for token in ('tracing_mark_write:','trace_marker:')):
                        marker_damage(line,'unparsed_marker_line')
                    elif any(token in text for token in ('irq_handler_','softirq_','ipi_')):
                        interrupt_damage(line,'unparsed_interrupt_line')
                    else:damage(line,'unparsed_line')
                    continue
                self.event_count+=1
                if self.event_count>max_events:
                    raise TraceExtractionError('trace event budget exceeded')
                if native_header:
                    native_name,tid,cpu,stamp,kind,body,native_scheduler,native_marker=native_header
                else:
                    tid=int(match['tid']); cpu=int(match['cpu'])
                    stamp=int(match['seconds'])*1000000000+int(match['fraction'].ljust(9,'0'))
                if first is None or stamp<first:first=stamp
                if stamp>last:last=stamp
                # The authoritative native scheduler batch checks timestamp
                # monotonicity for every admitted row, not only scheduler
                # events. Avoid repeating the same dictionary lookup in the
                # per-row Python consumer when that proof is available.
                if native_schedule is None:
                    if cpu in last_cpu and stamp<last_cpu[cpu]:
                        raise TraceExtractionError('CPU clock regression at line '+str(line))
                    last_cpu[cpu]=stamp
                if tid not in lifecycle_live:observe_lifecycle(tid,stamp,line)
                observed_name=native_name if native_header else match['name'].strip()
                if self.names.get(tid)!=observed_name:self.names[tid]=observed_name
                if not native_header:
                    kind=match['kind'];body=match['body'];native_scheduler=None;native_marker=None
                if is_clock_sync_event(kind,body):
                    point=realtime_sync_point(stamp,body)
                    remember_clock_sync(self.clock_sync_points,point)
                # Markers and unrelated event families do not use key/value
                # fields. Avoid tokenizing every line merely to discard it.
                fields=parsed_fields(body) if (kind in FIELD_EVENT_KINDS or kind in present_event_names) and native_scheduler is None else {}
                try:
                    if kind in present_event_names:
                        def one(field):
                            if field is None:return None
                            values=fields.get(field,[])
                            if len(values)>1:raise TraceExtractionError('duplicate '+field)
                            return values[0] if values else None
                        display=one(present_adapter['display_field']) or 'default'
                        layer=one(present_adapter['layer_field'])
                        sequence=one(present_adapter['sequence_field'])
                        if sequence is None and present_adapter['assume_continuous']:
                            sequence='continuous'
                        slot_text=one(present_adapter['slot_field'])
                        if slot_text is not None and not slot_text.isdigit():
                            raise TraceExtractionError('invalid '+present_adapter['slot_field'])
                        rate_text=one(present_adapter['refresh_hz_field'])
                        try:rate=float(rate_text) if rate_text is not None else None
                        except ValueError:raise TraceExtractionError('invalid '+present_adapter['refresh_hz_field'])
                        if rate is not None and rate<=0:
                            raise TraceExtractionError('invalid '+present_adapter['refresh_hz_field'])
                        virtual_text=one(present_adapter['virtual_field'])
                        if virtual_text is None:virtual=False
                        elif virtual_text.lower() in ('1','true','yes','virtual'):virtual=True
                        elif virtual_text.lower() in ('0','false','no','physical'):virtual=False
                        else:raise TraceExtractionError('invalid '+present_adapter['virtual_field'])
                        present_signals.append(dict(event_id='%s:%d:%d' % (kind,line,stamp),
                            fence_kind='present',signal_ns=stamp,event_name=kind,display_id=display,
                            layer_id=layer,sequence_id=sequence,slot_index=int(slot_text) if slot_text is not None else None,
                            refresh_hz=rate,virtual_display=virtual,active_range_known=sequence is not None,
                            evidence_ref=dict(source_line=line,event_name=kind,signal_ns=stamp)))
                    elif kind=='sched_switch':
                        if native_scheduler:
                            prev=native_scheduler['prev_pid'];nxt=native_scheduler['next_pid']
                            prev_prio=native_scheduler['prev_prio'];next_prio=native_scheduler['next_prio']
                            flags=[native_scheduler['prev_state']]
                        else:
                            prev=integer_field(body,'prev_pid',fields); nxt=integer_field(body,'next_pid',fields)
                            prev_prio=optional_integer_field(body,'prev_prio',fields)
                            next_prio=optional_integer_field(body,'next_prio',fields)
                            flags=fields.get('prev_state',[])
                        if prev and prev not in lifecycle_live:observe_lifecycle(prev,stamp,line)
                        if nxt and nxt not in lifecycle_live:observe_lifecycle(nxt,stamp,line)
                        if prev_prio is not None:priorities[prev].append((stamp,prev_prio,line,'sched_switch'))
                        if next_prio is not None:priorities[nxt].append((stamp,next_prio,line,'sched_switch'))
                        info_fields=parsed_fields(body) if native_scheduler and 'next_info=' in body else fields
                        info=info_fields.get('next_info',[])
                        if nxt and (info or next_info.get(nxt) and next_info[nxt][-1][1]):
                            # Retain malformed snapshots as barriers, never fill zero.
                            next_info[nxt].append((stamp,info[0] if len(info)==1 else '',line))
                        if len(flags)!=1 or flags[0] not in ('R','R+','S','D','I','X','Z','T','t','P'):
                            raise TraceExtractionError('unknown prev_state')
                        if native_schedule is not None:continue
                        if cpu in running_cpu and running_cpu[cpu]!=prev:
                            scheduler_damage(line,'CPU_switch_discontinuity',(prev,running_cpu[cpu]),cpu)
                        if nxt and active.get(nxt,(None,None))[1]=='running' and running_cpu.get(cpu)!=nxt:
                            scheduler_damage(line,'thread_running_on_multiple_CPUs',(nxt,),cpu)
                        running_cpu[cpu]=nxt
                        # Do not invent Running before the first observed switch-in.
                        if active.get(prev,(None,None))[1]=='running':
                            change(prev,stamp,{'R':'runnable','R+':'runnable','S':'sleep','D':'d'}.get(flags[0],'unknown'),line)
                        else:
                            active[prev]=(stamp,{'R':'runnable','R+':'runnable','S':'sleep','D':'d'}.get(flags[0],'unknown'),line,None)
                        if active.get(nxt,(None,None))[1] in ('sleep','d'):
                            issue(line,'missing_wakeup_before_switch_in')
                            active.pop(nxt,None)
                        change(nxt,stamp,'running',line,cpu)
                    elif kind in ('sched_wakeup','sched_wakeup_new','sched_waking'):
                        target=native_scheduler['pid'] if native_scheduler else integer_field(body,'pid',fields)
                        if target and target not in lifecycle_live:observe_lifecycle(target,stamp,line)
                        success=([str(native_scheduler['success'])] if native_scheduler and
                                 native_scheduler['success'] is not None else fields.get('success',[]))
                        if success and success!=['1']:
                            if success==['0']: continue
                            raise TraceExtractionError('invalid wakeup success')
                        if native_schedule is not None:continue
                        before=active.get(target)
                        wakes[target].append(dict(timestamp_ns=stamp,waker_tid=tid,wakee_tid=target,
                            event_kind=kind,
                            source_line=line,exited_state=before[1] if before else 'unknown',
                            wait_start_ns=before[0] if before and before[1] in ('sleep','d') else None,
                            wait_start_line=before[2] if before and before[1] in ('sleep','d') else None,
                            emitter_context='task_or_interrupt_unresolved',causal_claim=False))
                        if not before or before[1] not in ('running','runnable'):
                            change(target,stamp,'runnable',line)
                    elif kind in ('tracing_mark_write','trace_marker','print','tracing_mark_write_xacct','xacct_tracing_mark_write'):
                        # Atrace marker PID is the process, while the event's TID
                        # is the emitting thread (including RenderThread).
                        identity_pid=(native_marker.get('pid') if native_marker else None)
                        if identity_pid is None and body[:2] in ('B|','S|','F|'):
                            identity_text=body.split('|',2)[1]
                            if identity_text.isdigit():identity_pid=int(identity_text)
                        if identity_pid and tid:process_candidates[tid].add(int(identity_pid))
                        # IO transport only: retain exact endpoints before any
                        # existing span pairing can discard an unmatched End.
                        # The shared C++ source validates payload/identity later.
                        if body.startswith(('S|','F|')):
                            self.async_marker_endpoints.append(dict(timestamp_ns=stamp,emitter_tid=tid,
                                body=body,source_line=line,source_ref_kind=('decoded_event_index'
                                    if self.source_format=='openharmony_sys' else 'physical_text_line')))
                        if native_markers is not None:continue
                        action=native_marker['action'] if native_marker else body[:1]
                        if action=='B':
                            parts=(None,str(native_marker['pid']),native_marker['name']) if native_marker else body.split('|',2)
                            if len(parts)!=3 or not parts[1].isdigit() or not parts[2]:raise TraceExtractionError('invalid marker begin')
                            # Marker PID is process identity; header TID owns the call stack.
                            if len(stacks[tid])>=128:
                                # A truncated/concatenated trace can lose marker
                                # ends.  Do not let one damaged thread abort all
                                # later scheduler and resource evidence.
                                marker_damage(line,'marker_nesting_budget_reset',tid)
                                stacks[tid].clear()
                            stacks[tid].append(dict(function_name=parts[2],start_ns=stamp,
                                begin_line=line,children=[],process_id=int(parts[1])))
                        elif action=='E' and (native_marker is not None or body=='E' or body.startswith('E|')):
                            if not stacks[tid]:
                                marker_damage(line,'unmatched_marker_end',tid); continue
                            node=stacks[tid].pop()
                            if stamp<node['start_ns']:
                                raise TraceExtractionError('marker_clock_regression')
                            node.update(end_ns=stamp,end_line=line)
                            if stacks[tid]: stacks[tid][-1]['children'].append(node)
                            else: spans[tid].append(node)
                        elif action=='S':
                            parts=(None,str(native_marker['pid']),native_marker['name'],native_marker['cookie']) if native_marker else body.split('|',3)
                            if len(parts)!=4 or not parts[1].isdigit() or not parts[2] or not parts[3]:
                                raise TraceExtractionError('invalid async marker begin')
                            key=(int(parts[1]),parts[2],parts[3])
                            async_pending[key].append(dict(function_name=parts[2],start_ns=stamp,
                                begin_line=line,children=[],async_marker=True,cookie=parts[3],
                                owner_tid=tid,process_id=int(parts[1])))
                        elif action=='F':
                            parts=(None,str(native_marker['pid']),native_marker['name'],native_marker['cookie']) if native_marker else body.split('|',3)
                            if len(parts)!=4 or not parts[1].isdigit() or not parts[2] or not parts[3]:
                                raise TraceExtractionError('invalid async marker end')
                            key=(int(parts[1]),parts[2],parts[3]);candidates=async_pending[key]
                            if len(candidates)!=1:
                                issue(line,'async_marker_end_without_unique_begin');candidates.clear()
                            else:
                                node=candidates.pop();node.update(end_ns=stamp,end_line=line,finish_tid=tid)
                                spans[node['owner_tid']].append(node)
                    elif kind=='cpu_frequency':
                        frequency=integer_field(body,'state',fields); target_cpu=integer_field(body,'cpu_id',fields)
                        cpu_frequencies[target_cpu].append((stamp,frequency,line))
                    elif kind=='cpu_frequency_limits':
                        minimum=integer_field(body,'min',fields);maximum=integer_field(body,'max',fields)
                        target_cpu=integer_field(body,'cpu_id',fields)
                        cpu_frequency_limits[target_cpu].append((stamp,minimum,maximum,line))
                    elif kind=='cpu_idle':
                        state_match=fields.get('state',[])
                        target_cpu=integer_field(body,'cpu_id',fields)
                        if len(state_match)!=1:
                            raise TraceExtractionError('missing, duplicate or invalid state')
                        idle_state=int(state_match[0])
                        # Linux exports both -1 and UINT_MAX as the idle-exit sentinel.
                        is_exit=idle_state in (-1,4294967295,18446744073709551615)
                        if is_exit:
                            entry=cpu_idle_active.pop(target_cpu,None)
                            if entry is None:
                                issue(line,'cpu_idle_exit_without_entry')
                            elif stamp<=entry['start_ns']:
                                issue(line,'cpu_idle_nonpositive_interval')
                            else:
                                cpu_idle_intervals.append(dict(cpu=target_cpu,idle_state=entry['idle_state'],
                                    start_ns=entry['start_ns'],end_ns=stamp,entry_line=entry['entry_line'],
                                    exit_line=line,relation_kind='typed_cpu_idle_entry_exit'))
                        else:
                            if target_cpu in cpu_idle_active:
                                issue(line,'cpu_idle_duplicate_entry')
                                cpu_idle_active.pop(target_cpu,None)
                            cpu_idle_active[target_cpu]=dict(start_ns=stamp,idle_state=idle_state,entry_line=line)
                    elif kind=='sched_pi_setprio':
                        target=integer_field(body,'pid',fields); new_priority=integer_field(body,'newprio',fields)
                        priorities[target].append((stamp,new_priority,line,'sched_pi_setprio'))
                    elif kind in ('sched_process_fork','task_newtask'):
                        child=optional_integer_field(body,'child_pid',fields)
                        if child is None:child=optional_integer_field(body,'pid',fields)
                        if child is None:
                            issue(line,kind+'_missing_child_identity')
                        else:
                            if child in lifecycle_live:
                                issue(line,'thread_lifecycle_duplicate_birth')
                            else:observe_lifecycle(child,stamp,line,kind)
                    elif kind in ('sched_process_exit','sched_process_free'):
                        target=optional_integer_field(body,'pid',fields)
                        if target is None:target=tid
                        close_lifecycle(target,stamp,line,kind)
                    elif kind=='sched_blocked_reason':
                        target=optional_integer_field(body,'pid',fields)
                        if target is None:
                            issue(line,'sched_blocked_reason_missing_pid')
                        else:
                            caller=(fields.get('caller') or [None])[0]
                            io_wait=optional_integer_field(body,'io_wait',fields)
                            if io_wait is None:io_wait=optional_integer_field(body,'iowait',fields)
                            blocked_reasons[target].append(dict(timestamp_ns=stamp,
                                caller=caller,io_wait=io_wait,
                                source_line=line,raw=body))
                    elif kind in ('binder_transaction','binder_transaction_received'):
                        transaction=optional_integer_field(body,'transaction',fields)
                        if transaction is None:transaction=optional_integer_field(body,'debug_id',fields)
                        if transaction is None:
                            issue(line,'binder_transaction_missing_identity')
                        else:
                            binder_events.append(dict(timestamp_ns=stamp,event=kind,
                                transaction=transaction,emitter_tid=tid,
                                dest_proc=optional_integer_field(body,'dest_proc',fields),
                                dest_thread=optional_integer_field(body,'dest_thread',fields),
                                reply=optional_integer_field(body,'reply',fields),
                                flags=optional_integer_field_auto(body,'flags',fields),source_line=line))
                    elif kind in ('block_rq_issue','block_rq_insert','block_rq_complete'):
                        dev=re.search(r'(?:^|\s)dev=(\S+)',body)
                        sector=re.search(r'(?:^|\s)sector=(\d+)',body)
                        if not dev or not sector:
                            # Legacy vendor block formats are intentionally
                            # ignored: first-version file attribution uses
                            # filemap dev+inode only, not block requests.
                            continue
                        else:
                            nr_sector=optional_integer_field(body,'nr_sector',fields)
                            key=(dev.group(1),int(sector.group(1)),nr_sector)
                            if kind=='block_rq_issue':
                                pending_io[key].append(dict(start_ns=stamp,issuer_tid=tid,
                                    dev=key[0],sector=key[1],nr_sector=nr_sector,
                                    source_line=line,event=kind))
                            elif kind=='block_rq_complete':
                                candidates=pending_io[key]
                                if len(candidates)==1:
                                    request=candidates.pop()
                                    request.update(end_ns=stamp,complete_tid=tid,complete_line=line,
                                                   relation_kind='typed_block_issue_complete')
                                    io_intervals.append(request)
                                elif candidates:
                                    issue(line,'block_rq_complete_ambiguous_pending_identity')
                                    candidates.clear()
                                else:issue(line,'block_rq_complete_without_unique_issue')
                    elif kind=='mm_filemap_add_to_page_cache':
                        # Android kernels commonly print either ``dev=8:0`` /
                        # ``ino=42`` or ``dev 8:0`` / ``ino 42``.
                        dev=re.search(r'(?:^|\s)(?:dev|s_dev)(?:=|\s+)(\S+)',body)
                        ino=re.search(r'(?:^|\s)(?:ino|i_ino)(?:=|\s+)((?:0x)?[0-9A-Fa-f]+)',body)
                        if not dev or not ino:
                            issue(line,'mm_filemap_add_to_page_cache_missing_dev_or_ino')
                        else:
                            ino_text=ino.group(1)
                            # ``page`` in older Android traces is a kernel page
                            # object address, not a byte/page count.  Upstream
                            # kernels may expose folio ``order``; retain it so
                            # attribution can weight an event by 2**order pages.
                            order=optional_integer_field(body,'order',fields)
                            if order is None:
                                order_match=re.search(r'(?:^|\s)order\s+(\d+)(?:\s|$)',body)
                                order=int(order_match.group(1)) if order_match else None
                            page_count=(1<<order if order is not None and 0<=order<=30 else None)
                            filemap_event=dict(timestamp_ns=stamp,issuer_tid=tid,
                                dev=dev.group(1),ino=int(ino_text,16 if ino_text.lower().startswith('0x') else 10),ino_text=ino_text,source_line=line,
                                event='mm_filemap_add_to_page_cache')
                            if page_count is not None:
                                filemap_event.update(folio_order=order,page_count=page_count)
                            filemap_events.append(filemap_event)
                    elif kind in ('irq_handler_entry','irq_handler_exit','softirq_entry','softirq_exit',
                                  'ipi_entry','ipi_exit'):
                        if kind.startswith('irq_handler_'):
                            family='irq'; vector=optional_integer_field(body,'irq',fields)
                        elif kind.startswith('softirq_'):
                            family='softirq'; vector=optional_integer_field(body,'vec',fields)
                        else:
                            family='ipi'
                            reason=re.search(r'(?:^|\s)(?:reason|name)=(.+?)(?=\s+\w+=|$)',body)
                            vector=reason.group(1).strip().lower() if reason else body.strip().lower()
                            if not vector:vector=None
                        if vector is None:
                            issue(line,kind+'_missing_typed_identity')
                        else:
                            key=(family,cpu,vector)
                            if kind.endswith('_entry'):
                                interrupt_stacks[key].append(dict(family=family,cpu=cpu,vector=vector,
                                    start_ns=stamp,entry_tid=tid,entry_line=line))
                            else:
                                candidates=interrupt_stacks[key]
                                if not candidates:
                                    issue(line,kind+'_without_matching_entry')
                                else:
                                    interval=candidates.pop()
                                    interval.update(end_ns=stamp,exit_tid=tid,exit_line=line,
                                                    relation_kind='typed_interrupt_entry_exit')
                                    interrupt_intervals.append(interval)
                except TraceExtractionError as exc:
                    if kind.startswith('sched_') or kind=='binder_set_priority':
                        scheduler_damage(line,str(exc),(tid,),cpu)
                    elif kind in ('tracing_mark_write','trace_marker','print','tracing_mark_write_xacct','xacct_tracing_mark_write'):
                        marker_damage(line,str(exc),tid)
                    elif kind in ('irq_handler_entry','irq_handler_exit','softirq_entry','softirq_exit',
                                  'ipi_entry','ipi_exit'):
                        interrupt_damage(line,str(exc))
                    else:issue(line,str(exc))
        if not self.event_count:
            raise TraceExtractionError('no supported text Trace events found')
        # EOF is not a switch, wakeup, or marker end: leave tails unknown.
        if stacks or async_pending or active:
            self.open_marker_count=sum(len(v) for v in stacks.values())+sum(len(v) for v in async_pending.values())
        if getattr(self,'open_marker_count',0):
            issue(self.line_count,'unclosed_markers_at_eof')
        if any(interrupt_stacks.values()):
            # EOF is not evidence for an interrupt endpoint.  Keep completed
            # lanes and surface the missing endpoints as quality loss.
            issue(self.line_count,'unclosed_interrupt_endpoints_at_eof')
        if cpu_idle_active:
            # EOF is not an idle exit. Keep only fully paired intervals.
            issue(self.line_count,'unclosed_cpu_idle_endpoints_at_eof')
        if native_schedule is not None:
            states=defaultdict(list,native_schedule['states'])
            wakes=defaultdict(list,native_schedule['wakes'])
        if native_markers is not None:
            spans=defaultdict(list,native_markers['spans'])
        # A wakeup from udk-irq is an explicit platform IO signal.  When the
        # wakee was sleeping, reclassify that whole closed Sleep episode as
        # IO. Do not split an interval or alter D/Runnable episodes.
        for wakee_tid,events in wakes.items():
            rows=[list(row) for row in states.get(wakee_tid,[])]
            available={index for index,row in enumerate(rows) if row[2]=='sleep'}
            episode_index=ClosedEpisodeIndex(rows,'sleep')
            for event in sorted(events,key=lambda row:(row['timestamp_ns'],row['source_line'])):
                waker_name=str(self.names.get(event.get('waker_tid'),'')).strip().lower()
                if not re.fullmatch(r'udk-irq-\d+',waker_name) or event.get('exited_state')!='sleep':continue
                wait_start=event.get('wait_start_ns');wait_end=event.get('timestamp_ns')
                if wait_start is None:continue
                candidate=episode_index.take_exact(available,wait_start,wait_end)
                if candidate is None:continue
                rows[candidate][2]='io'
                event.update(exited_state='io',io_classification='udk_irq_wakeup',
                             io_wait_start_ns=int(wait_start),io_wait_end_ns=int(wait_end))
            states[wakee_tid]=rows
        # sched_switch only tells us that a task entered D.  Split that raw
        # scheduler state afterwards using sched_blocked_reason from the same
        # PID.  A D interval is relabelled as IO only when io_wait=1 is tied to
        # that exact blocking episode; it is never counted in both states.
        for blocked_tid,reasons in blocked_reasons.items():
            rows=[list(row) for row in states.get(blocked_tid,[])]
            available={index for index,row in enumerate(rows) if row[2]=='d'}
            episode_index=ClosedEpisodeIndex(rows,'d')
            for reason in sorted(reasons,key=lambda row:(row['timestamp_ns'],row['source_line'])):
                stamp=int(reason['timestamp_ns'])
                candidates=[]
                for index in episode_index.candidates(available,stamp,1_000_000):
                    row=rows[index];start,end=int(row[0]),int(row[1])
                    contained=start<=stamp<end
                    near_start=abs(stamp-start)<=1_000_000
                    if not contained and not near_start:continue
                    candidates.append((0 if contained else 1,abs(stamp-start),
                                       abs(int(reason['source_line'])-int(row[3])),index))
                if not candidates:continue
                index=min(candidates)[-1];available.remove(index)
                row=rows[index]
                reason.update(wait_start_ns=int(row[0]),wait_end_ns=int(row[1]),
                              wait_duration_ns=int(row[1])-int(row[0]),
                              resolved_wait_state='io' if reason.get('io_wait')==1 else 'd')
                if reason.get('io_wait')==1:row[2]='io'
            states[blocked_tid]=rows
        self.first_ns,self.last_ns=first,last
        self.source_sha256=digest_during_parse.hexdigest() if digest_during_parse is not None else None
        self.states={tid:StateIndex(rows) for tid,rows in states.items()}
        self.spans={tid:sorted(rows,key=lambda n:n['start_ns']) for tid,rows in spans.items()}
        self.span_ends={tid:array('q',(n['end_ns'] for n in rows)) for tid,rows in self.spans.items()}
        self.wakes={tid:sorted(rows,key=lambda r:r['timestamp_ns']) for tid,rows in wakes.items()}
        self.priorities={tid:sorted(rows) for tid,rows in priorities.items()}
        self.next_info={tid:sorted(rows) for tid,rows in next_info.items()}
        self.cpu_frequencies={cpu:sorted(rows) for cpu,rows in cpu_frequencies.items()}
        self.cpu_frequency_limits={cpu:sorted(rows) for cpu,rows in cpu_frequency_limits.items()}
        self.blocked_reasons={tid:sorted(rows,key=lambda r:r['timestamp_ns']) for tid,rows in blocked_reasons.items()}
        self.binder_events=sorted(binder_events,key=lambda r:r['timestamp_ns'])
        self.io_intervals=sorted(io_intervals,key=lambda r:r['start_ns'])
        self.filemap_events=sorted(filemap_events,key=lambda r:r['timestamp_ns'])
        self.interrupt_intervals=sorted(interrupt_intervals,key=lambda r:r['start_ns'])
        self.cpu_idle_intervals=sorted(cpu_idle_intervals,key=lambda r:r['start_ns'])
        self.present_signals=sorted(present_signals,key=lambda r:(r['signal_ns'],r['event_id']))
        self.present_fence_adapter=dict(present_adapter,enabled=bool(present_event_names))
        self.thread_lifecycles={tid:rows for tid,rows in thread_lifecycles.items()}
        for tid,pid in native_context.get('thread_process_ids',{}).items():
            if int(tid)>0 and int(pid)>0:process_candidates[int(tid)].add(int(pid))
        self.thread_process_ids={tid:next(iter(pids)) for tid,pids in process_candidates.items() if len(pids)==1}
        for tid,name in native_context.get('thread_names',{}).items():
            self.names.setdefault(int(tid),name)
        self.wake_stamps={tid:array('q',(r['timestamp_ns'] for r in rows)) for tid,rows in self.wakes.items()}
        self.wait_edges={tid:[r for r in rows if r['wait_start_ns'] is not None and r['timestamp_ns']>r['wait_start_ns']] for tid,rows in self.wakes.items()}
        self.wait_starts={tid:array('q',(r['wait_start_ns'] for r in rows)) for tid,rows in self.wait_edges.items()}
        self.wait_ends={tid:array('q',(r['timestamp_ns'] for r in rows)) for tid,rows in self.wait_edges.items()}
        suppressed=self.quality_issue_count-len(quality_logged)
        if suppressed>0:
            reason_counts=','.join('%s:%d' % item for item in sorted(quality_log_counts.items()))
            LOG.warning('stage=native_trace status=partial_summary path=%s quality_issues=%d suppressed=%d reasons=%s',
                        self.path,self.quality_issue_count,suppressed,reason_counts)
        LOG.info('stage=native_trace status=indexed path=%s events=%d quality_issues=%d',self.path,self.event_count,self.quality_issue_count)

    def query_thread(self,thread_id,start_time_us,end_time_us):
        if isinstance(thread_id,bool) or not isinstance(thread_id,int) or thread_id<=0:
            raise TraceExtractionError('thread_id must be a positive integer')
        a,b=microseconds(start_time_us),microseconds(end_time_us)
        if b<=a:
            raise TraceExtractionError('end must exceed start')
        index=self.states.get(thread_id,StateIndex([]))
        totals=index.totals(a,b)
        coverage=sum(totals.values())
        def render(node):
            # Preserve full call bounds, even when the requested window clips it.
            x,y=node['start_ns'],node['end_ns']
            values=index.totals(x,y); complete=sum(values.values())==y-x
            out=dict(function_name=node['function_name'],start_time_us=x/1000,duration_us=(y-x)/1000,
                source_lines=[node['begin_line'],node['end_line']],
                children=[render(c) for c in node['children'] if c['start_ns']<b and c['end_ns']>a],
                state_coverage=dict(complete=complete,observed_ms=sum(values.values())/1000000,
                    unknown_ms=((y-x)-sum(values.values()))/1000000))
            # Known partial durations are lower bounds, not exact node totals.
            if complete:
                out.update({STATES[s]:v/1000000 for s,v in values.items()})
            else:
                out['observed_state_lower_bounds_ms']={s:v/1000000 for s,v in values.items()}
            return out
        roots=self.spans.get(thread_id,[])
        lo=bisect_right(self.span_ends.get(thread_id,[]),a)
        functions=[]
        for position in range(lo,len(roots)):
            node=roots[position]
            if node['start_ns']>=b: break
            functions.append(render(node))
        events=self.wakes.get(thread_id,[]); times=self.wake_stamps.get(thread_id,[])
        wake=[dict(r,timestamp_us=r['timestamp_ns']/1000) for r in events[bisect_left(times,a):bisect_left(times,b)]]
        return dict(thread_id=thread_id,thread_name=self.names.get(thread_id,''),start_time_us=start_time_us,
            end_time_us=end_time_us,function_trees=functions,scheduler_slices=index.slices(a,b),
            wakeup_events=wake,wakeup_trees_status='unsupported_dependency_attribution',
            state_totals_ms={s:v/1000000 for s,v in totals.items()},
            coverage=dict(complete=coverage==b-a and not self.quality,observed_state_ms=coverage/1000000,
                          unknown_state_ms=((b-a)-coverage)/1000000),
            quality=dict(status='partial' if self.quality or coverage!=b-a else 'observed',
                         issues=list(self.quality),issue_count=self.quality_issue_count,
                         open_markers=getattr(self,'open_marker_count',0)),
            source=dict(engine='perfsage_text_trace/0.1',path=str(self.path),
                        lexer_backend=self.lexer_backend,scheduler_backend=self.scheduler_backend,
                        marker_backend=self.marker_backend,
                        unsupported=['binary_trace','binder_dependency','lock_owner','io_file_attribution']))


    def query_wakeup_chain(self,thread_id,start_time_us,end_time_us,*,max_depth=8,max_nodes=256):
        """Bounded graph of observed wake sources; not a blocker/lock-owner tree."""
        if any(isinstance(v,bool) or not isinstance(v,int) or v<1 for v in (thread_id,max_depth,max_nodes)):
            raise TraceExtractionError('thread_id and graph budgets must be positive integers')
        start,end=microseconds(start_time_us),microseconds(end_time_us)
        if end<=start:
            raise TraceExtractionError('end must exceed start')
        queue=[(thread_id,start,end,0)]
        seen=set(); nodes=[]; edges=[]; truncated=False
        while queue:
            tid,a,b,depth=queue.pop()
            identity=(tid,a,b)
            if identity in seen:
                continue
            if len(nodes)>=max_nodes:
                truncated=True; break
            seen.add(identity)
            index=self.states.get(tid,StateIndex([]))
            totals=index.totals(a,b)
            node=dict(thread_id=tid,start_time_us=a/1000,end_time_us=b/1000,
                states_ms={s:v/1000000 for s,v in totals.items()},
                unknown_state_ms=((b-a)-sum(totals.values()))/1000000)
            nodes.append(node)
            rows=self.wait_edges.get(tid,[])
            lo=bisect_right(self.wait_ends.get(tid,[]),a)
            hi=bisect_left(self.wait_starts.get(tid,[]),b)
            if depth>=max_depth:
                if hi>lo: truncated=True
                continue
            for position in range(lo,hi):
                event=rows[position]
                if len(edges)>=max_nodes:
                    truncated=True; break
                low,high=max(a,event['wait_start_ns']),min(b,event['timestamp_ns'])
                edge=dict(wakee_tid=tid,waker_tid=event['waker_tid'],wait_state=event['exited_state'],
                    start_time_us=low/1000,end_time_us=high/1000,wakeup_time_us=event['timestamp_ns']/1000,
                    source_lines=[event['wait_start_line'],event['source_line']],
                    relation='observed_wakeup_source',causal_claim=False,
                    emitter_context=event['emitter_context'])
                edges.append(edge)
                if event['waker_tid']>0:
                    queue.append((event['waker_tid'],low,high,depth+1))
        return dict(nodes=nodes,edges=edges,truncated=truncated,
            status='budget_exhausted' if truncated else 'observed_sources' if edges else 'no_observed_wakeup_source',
            causal_claim=False,source=str(self.path))


class TraceSessionPool:
    """Bounded sessions; lock coalesces concurrent first loads of one Trace."""
    def __init__(self,max_sessions=2,**limits):
        if max_sessions<1: raise ValueError('max_sessions must be positive')
        self.max_sessions=max_sessions; self.limits=limits; self.sessions=OrderedDict(); self.lock=RLock()

    def open(self,path):
        path=Path(path).resolve(); stat=path.stat()
        key=(str(path),stat.st_size,stat.st_mtime_ns)
        with self.lock:
            if key not in self.sessions:
                session=TextTraceSession(path,**self.limits)
                after=path.stat()
                if (after.st_size,after.st_mtime_ns)!=(stat.st_size,stat.st_mtime_ns):
                    raise TraceExtractionError('Trace changed while indexing')
                # Drop stale identities for the same source file.
                for old in list(self.sessions):
                    if old[0]==key[0]: del self.sessions[old]
                self.sessions[key]=session
                while len(self.sessions)>self.max_sessions:
                    self.sessions.popitem(last=False)
            self.sessions.move_to_end(key)
            return self.sessions[key]


class NativeThreadTraceProvider:
    """Opt-in native thread queries; existing provider keeps database/frame APIs."""
    def __init__(self,upstream,trace_paths,*,pool=None):
        self.upstream=upstream; self.trace_paths=trace_paths; self.pool=pool or TraceSessionPool()

    def __getattr__(self,name):
        return getattr(self.upstream,name)

    def extract_thread_interval_facts(self,*,side,trace_id,thread_id,start_time_us,end_time_us):
        return self.extract_thread_interval_facts_batch(side=side,trace_id=trace_id,intervals=[dict(
            thread_id=thread_id,start_time_us=start_time_us,end_time_us=end_time_us)])[0]

    def extract_thread_interval_facts_batch(self,*,side,trace_id,intervals):
        path=self.trace_paths[(side,str(trace_id))]
        session=self.pool.open(path)
        return [dict(session.query_thread(**interval),trace_id=trace_id,
            wakeup_source_graph=session.query_wakeup_chain(**interval)) for interval in intervals]
