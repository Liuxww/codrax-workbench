"""Bounded native text export; Python owns cancellation and atomic publication."""
import ctypes
from contextlib import nullcontext
import os
from pathlib import Path
import tempfile
from threading import Event,Thread

from .native_unit import available_library,NativeUnitCancelled,NativeUnitUnavailable
from .stage_cache_vnext import _native_path


class TraceWindowEmpty(ValueError):
    """The export completed without any decodable events in the requested window."""


def export_frame_window(source, output, start_ns, end_ns, *, cancelled=lambda: False, native_export=None,compute_admission=None):
    """Export the shared 200 ms context on either side of a saved frame."""
    return export_window(source, output, max(0, start_ns - 200_000_000),
                         min(2**63 - 1, end_ns + 200_000_000), cancelled=cancelled,
                         native_export=native_export,compute_admission=compute_admission)


def export_window(source,output,start_ns,end_ns,*,cancelled=lambda:False,max_output_bytes=512*1024*1024,
                  native_export=None,compute_admission=None):
    """Stream a window; max_output_bytes=None disables the output byte budget."""
    path=Path(source['path']);target=Path(output)
    if path.resolve()==target.resolve():raise ValueError('Trace export cannot overwrite its source')
    if not 0<=start_ns<end_ns<=2**63-1:raise ValueError('invalid Trace export window')
    library=available_library()
    family='sys' if source['format']=='openharmony_sys' else 'ftrace' if source['format']=='text_ftrace' else None
    if family is None:raise ValueError('startup text export requires native SYS or plain ftrace input')
    prefix='perfsage_'+family
    if not hasattr(library,prefix+'_text_export_abi'):raise NativeUnitUnavailable('rebuild native library: '+prefix+'_text_export_abi is missing')
    abi=getattr(library,prefix+'_text_export_abi');abi.argtypes=();abi.restype=ctypes.c_int
    if abi()!=1:raise NativeUnitUnavailable('native Trace text export ABI mismatch')
    call=getattr(library,prefix+'_export_text')
    call.argtypes=(ctypes.c_char_p,ctypes.c_char_p,ctypes.POINTER(ctypes.c_int64),ctypes.c_size_t,
        ctypes.c_uint64,ctypes.c_uint64,ctypes.c_uint64,ctypes.c_uint64,
        ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(ctypes.c_uint64));call.restype=ctypes.c_int
    error=getattr(library,prefix+'_text_export_error');error.argtypes=();error.restype=ctypes.c_char_p
    before=path.stat();identity=(before.st_size,before.st_mtime_ns,before.st_ino)
    target.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(dir=_native_path(target.parent),suffix='.part');os.close(fd)
    flag=ctypes.c_uint32();stop=Event();errors=[]
    def check():
        if cancelled():raise NativeUnitCancelled('startup Trace export cancelled')
    def watch():
        while not stop.wait(.05):
            try:check()
            except BaseException as exc:errors.append(exc);flag.value=1;return
    thread=Thread(target=watch,daemon=True)
    try:
        check();stats=(ctypes.c_uint64*6)();window=(ctypes.c_int64*2)(start_ns,end_ns)
        export_call,source_argument=(native_export,source) if native_export is not None else (
            call,_native_path(path).encode())
        with compute_admission.acquire(1,check) if compute_admission is not None else nullcontext():
            thread.start()
            code=export_call(source_argument,name.encode(),window,1,max(1,before.st_size),
                  20_000_000,1024*1024,0 if max_output_bytes is None else max_output_bytes,ctypes.byref(flag),stats)
        if errors:raise errors[0]
        if code==5:raise NativeUnitCancelled('startup Trace export cancelled')
        if code:raise RuntimeError('startup Trace export failed (code %d): %s'%(code,(error() or b'').decode('utf-8','replace')))
        after=path.stat()
        if identity!=(after.st_size,after.st_mtime_ns,after.st_ino):raise ValueError('Trace changed during startup export')
        if not stats[2]:raise TraceWindowEmpty('startup context contains no Trace events')
        check();os.replace(name,_native_path(target))
        receipt=dict(start_ns=start_ns,end_ns=end_ns,event_count=stats[2],bytes=stats[4],
            unknown_events=stats[3],escaped_events=stats[5],complete=stats[3]==0 and stats[5]==0)
        if family=='sys':
            receipt['malformed_events']=stats[1]-stats[2]
            receipt['complete']=receipt['complete'] and not receipt['malformed_events']
        return receipt
    finally:
        stop.set()
        if thread.ident is not None:thread.join()
        Path(name).unlink(missing_ok=True)
