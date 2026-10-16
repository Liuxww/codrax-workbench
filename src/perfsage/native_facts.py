"""Migration verification: source IO, native fact handles and oracle projection.

No event decoding, pairing, scheduler repair or index construction lives here.
Not the new production execution boundary; native_analysis submits the complete
unit once. The explicit TextTraceSession backend temporarily supplies the oracle.
"""
import ctypes
import json
import mmap
import os
from pathlib import Path
import uuid
import weakref

from .analysis.decision_kernel import _bound

_VP=ctypes.c_void_p
_IP=ctypes.POINTER(ctypes.c_int64)


def library():
    from .interval_ops import native_library
    value=native_library()
    if not hasattr(value,'perfsage_sys_facts_abi') or value.perfsage_sys_facts_abi()!=1:
        raise RuntimeError('native SYS fact ABI unavailable; rebuild the C++ library')
    return value


def _error(lib,sys=False):
    method=getattr(lib,'perfsage_sys_facts_error' if sys else 'perfsage_facts_error')
    method.restype=ctypes.c_char_p
    return (method() or b'native fact operation failed').decode('utf-8','replace')


class NativeFacts:
    def __init__(self,lib,handle):
        self.library,self.handle=lib,handle
        free=_bound(lib,'perfsage_facts_free',(_VP,));free.restype=None
        self._release=weakref.finalize(self,free,handle)

    def close(self):self._release()
    def _ensure_open(self):
        if not self._release.alive:raise ValueError('native fact session is closed')
    def __enter__(self):
        self._ensure_open();return self
    def __exit__(self,*_):self.close()

    @classmethod
    def build(cls,path,*,max_bytes=256*1024*1024,max_events=1000000,max_line_bytes=65536,cancelled=None,present_fence_adapter=None):
        path=Path(path);lib=library();handle=_VP()
        if path.stat().st_size>max_bytes:raise ValueError('trace byte budget exceeded')
        if max_events<0:raise ValueError('trace event budget exceeded')
        flag=cancelled if cancelled is not None else ctypes.c_uint32()
        from .native_trace import validate_present_fence_adapter
        adapter=validate_present_fence_adapter(present_fence_adapter)
        names=(ctypes.c_char_p*len(adapter['event_names']))(*(name.encode('utf-8') for name in adapter['event_names']))
        fields=(ctypes.c_char_p*6)(*(adapter[key].encode('utf-8') if adapter[key] is not None else None
            for key in ('display_field','layer_field','sequence_field','slot_field','refresh_hz_field','virtual_field')))
        build=_bound(lib,'perfsage_sys_facts_build',(_VP,ctypes.c_uint64,ctypes.c_uint64,
            ctypes.c_uint64,ctypes.c_uint64,ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(ctypes.c_char_p),ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_char_p),ctypes.c_int,ctypes.POINTER(_VP)))
        with path.open('rb') as stream:
            if path.stat().st_size==0:raise ValueError('truncated HiTrace file header')
            with mmap.mmap(stream.fileno(),0,access=mmap.ACCESS_COPY) as mapped:
                buffer=(ctypes.c_ubyte*len(mapped)).from_buffer(mapped)
                try:
                    if build(buffer,len(mapped),max_bytes,max_events,max_line_bytes,ctypes.byref(flag),names,len(names),fields,
                             int(adapter['assume_continuous']),ctypes.byref(handle)):
                        raise ValueError(_error(lib,True))
                finally:del buffer
        return cls(lib,handle)

    @classmethod
    def open(cls,path):
        lib=library();handle=_VP()
        if _bound(lib,'perfsage_facts_open',(ctypes.c_char_p,ctypes.POINTER(_VP)))(os.fsencode(path),ctypes.byref(handle)):
            raise ValueError(_error(lib))
        return cls(lib,handle)

    def save(self,path):
        self._ensure_open()
        if _bound(self.library,'perfsage_facts_save',(_VP,ctypes.c_char_p))(self.handle,os.fsencode(path)):
            raise ValueError(_error(self.library))

    def project(self,windows=None):
        self._ensure_open()
        values=[value for row in (windows or ()) for value in row]
        packed=(ctypes.c_int64*len(values))(*values);pointer=ctypes.c_void_p();size=ctypes.c_size_t()
        if _bound(self.library,'perfsage_facts_project',(_VP,_IP,ctypes.c_size_t,
            ctypes.POINTER(_VP),ctypes.POINTER(ctypes.c_size_t)))(self.handle,packed,len(values)//2,ctypes.byref(pointer),ctypes.byref(size)):
            raise ValueError(_error(self.library))
        result=json.loads(ctypes.string_at(pointer,size.value).decode('utf-8','replace'))
        # Public tuple/list shape is part of the legacy evidence contract.
        for family in ('priorities','next_info','cpu_frequencies','cpu_frequency_limits'):
            for key,rows in result[family].items():result[family][key]=list(map(tuple,rows))
        for key,rows in result['states'].items():
            if key not in result['wakes'] and key not in result['blocked_reasons']:
                result['states'][key]=list(map(tuple,rows))
        return result

    def decode_statistics(self):
        """Read bounded build diagnostics, without projecting any Trace facts."""
        if not hasattr(self.library,'perfsage_facts_decode_statistics'):
            raise ValueError('native SYS decode diagnostics unavailable; rebuild the C++ library')
        self._ensure_open();pointer=_VP();size=ctypes.c_size_t()
        if _bound(self.library,'perfsage_facts_decode_statistics',(_VP,
            ctypes.POINTER(_VP),ctypes.POINTER(ctypes.c_size_t)))(self.handle,ctypes.byref(pointer),ctypes.byref(size)):
            raise ValueError(_error(self.library))
        return json.loads(ctypes.string_at(pointer,size.value).decode('utf-8'))

    def thread(self,tid):
        self._ensure_open()
        import numpy as np
        from .analysis.trace_context import RegisteredThread
        handle=_VP();pointer=_VP();size=ctypes.c_size_t()
        if _bound(self.library,'perfsage_facts_thread',(_VP,ctypes.c_int64,ctypes.POINTER(_VP),
            ctypes.POINTER(_VP),ctypes.POINTER(ctypes.c_size_t)))(self.handle,int(tid),ctypes.byref(handle),ctypes.byref(pointer),ctypes.byref(size)):
            raise ValueError(_error(self.library))
        try:
            names=json.loads(ctypes.string_at(pointer,size.value).decode('utf-8','replace'))
            lexical={name:index for index,name in enumerate(sorted(names))}
            ranks=np.asarray([lexical[name] for name in names],dtype=np.int64);ranks.flags.writeable=False
            # Kernel capacity is obtained from native columns, not Python facts.
            capacity=_bound(self.library,'perfsage_facts_thread_count',(_VP,ctypes.c_int64))
            capacity.restype=ctypes.c_size_t
            count=capacity(self.handle,int(tid))
            return RegisteredThread(self.library,handle,tuple(names),ranks,count,count+1)
        except BaseException:
            _bound(self.library,'perfsage_trace_thread_free',(_VP,))(handle)
            raise

    def state_source(self,operator):
        self._ensure_open()
        from .analysis.state_source import StateSource
        handle=_VP();pointer=_VP();size=ctypes.c_size_t()
        if _bound(self.library,'perfsage_facts_state_source',(_VP,ctypes.POINTER(_VP),
            ctypes.POINTER(_VP),ctypes.POINTER(ctypes.c_size_t)))(self.handle,ctypes.byref(handle),ctypes.byref(pointer),ctypes.byref(size)):
            raise ValueError(_error(self.library))
        try:
            tids=json.loads(ctypes.string_at(pointer,size.value).decode('utf-8','replace'))
            operators=[operator(tid) for tid in tids]
            return StateSource(self.library,handle,tuple(tids),operators,[True]*len(tids))
        except BaseException:
            _bound(self.library,'perfsage_state_source_free',(_VP,))(handle)
            raise


def snapshot(path,expected_digest,cache_root,limits,*,immutable_identity=None):
    """Prepare durable native facts without sending raw events into Python."""
    from .source_identity import validate_identity
    from .trace_pipeline_vnext import file_digest
    path=Path(path).resolve();root=Path(cache_root);root.mkdir(parents=True,exist_ok=True)
    destination=root/(expected_digest+'.psfacts')
    options={key:limits[key] for key in ('max_bytes','max_events','max_line_bytes','present_fence_adapter') if key in limits}
    # Limits are validated even when a caller already has a cached artifact.
    with NativeFacts.build(path,**options) as facts:
        observed=validate_identity(path,immutable_identity) if immutable_identity is not None else file_digest(path)
        if observed!=expected_digest:raise ValueError('source changed while parsing; refusing to cache')
        temporary=destination.with_name(destination.name+'.'+uuid.uuid4().hex+'.tmp')
        try:
            facts.save(temporary);os.replace(str(temporary),str(destination))
        finally:
            if temporary.exists():temporary.unlink()
        result=facts.project()
    stat=destination.stat()
    result.update(_native_fact_path=str(destination),_native_fact_identity=[stat.st_size,stat.st_mtime_ns])
    return result
