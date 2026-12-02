"""Bounded native text export; Python owns cancellation and atomic publication."""
import ctypes
from collections import OrderedDict
from contextlib import nullcontext
import logging
import os
from pathlib import Path
import tempfile
from threading import Event,Lock,Thread
from time import perf_counter

from .native_unit import available_library,NativeUnitCancelled,NativeUnitUnavailable
from .stage_cache_vnext import _native_path

LOG=logging.getLogger(__name__)
_ORDER_PROOFS=OrderedDict()
_ORDER_LOCK=Lock()


class TraceWindowEmpty(ValueError):
    """The export completed without any decodable events in the requested window."""


def export_frame_window(source, output, start_ns, end_ns, *, cancelled=lambda: False, native_export=None,compute_admission=None):
    """Export the shared 200 ms context on either side of a saved frame."""
    result,=_export(source,[(output,max(0,start_ns-200_000_000),min(2**63-1,end_ns+200_000_000))],
                    cancelled,512*1024*1024,compute_admission,native_export,verify_order=True)
    if isinstance(result,Exception):raise result
    return result


def export_window(source,output,start_ns,end_ns,*,cancelled=lambda:False,max_output_bytes=512*1024*1024,
                  native_export=None,compute_admission=None):
    """Stream a window; max_output_bytes=None disables the output byte budget."""
    result,=_export(source,[(output,start_ns,end_ns)],cancelled,max_output_bytes,compute_admission,native_export)
    if isinstance(result,Exception):raise result
    return result


def export_windows(source,windows,*,cancelled=lambda:False,max_output_bytes=512*1024*1024,compute_admission=None):
    """Stream one source into ordered (output, start_ns, end_ns) destinations.

    Return each receipt or its individual export error. Source read failures
    and cancellation abort the batch before publishing any unfinished output.
    """
    windows=tuple(windows)
    if not windows:return []
    return _export(source,windows,cancelled,max_output_bytes,compute_admission,None)


def _export(source,windows,cancelled,max_output_bytes,compute_admission,native_export,*,verify_order=False):
    path=Path(source['path']);resolved=path.resolve()
    targets=[Path(output) for output,_,_ in windows]
    target_identities={target.resolve() for target in targets}
    if resolved in target_identities:raise ValueError('Trace export cannot overwrite its source')
    if len(target_identities)!=len(targets):raise ValueError('Trace export destinations must be distinct')
    if not all(0<=start<end<=2**63-1 for _,start,end in windows):raise ValueError('invalid Trace export window')
    count=len(targets);batch=count>1
    library=available_library()
    family='sys' if source['format']=='openharmony_sys' else 'ftrace' if source['format']=='text_ftrace' else None
    if family is None:raise ValueError('startup text export requires native SYS or plain ftrace input')
    prefix='perfsage_'+family
    if not hasattr(library,prefix+'_text_export_abi'):raise NativeUnitUnavailable('rebuild native library: '+prefix+'_text_export_abi is missing')
    abi=getattr(library,prefix+'_text_export_abi');abi.argtypes=();abi.restype=ctypes.c_int
    if abi()!=1:raise NativeUnitUnavailable('native Trace text export ABI mismatch')
    windowed=verify_order and native_export is None and family=='ftrace' and hasattr(library,'perfsage_ftrace_export_text_windowed')
    name=prefix+('_export_text_windowed' if windowed else '_export_text_batch' if batch else '_export_text')
    if not hasattr(library,name):raise NativeUnitUnavailable('rebuild native library: '+name+' is missing')
    call=getattr(library,name)
    call.argtypes=(ctypes.c_char_p,ctypes.POINTER(ctypes.c_char_p) if batch else ctypes.c_char_p,
        ctypes.POINTER(ctypes.c_int64),ctypes.c_size_t,
        ctypes.c_uint64,ctypes.c_uint64,ctypes.c_uint64,ctypes.c_uint64,
        ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(ctypes.c_uint64))+(
        (ctypes.POINTER(ctypes.c_int),) if batch else (ctypes.POINTER(ctypes.c_uint64),) if windowed else ())
    call.restype=ctypes.c_int
    error=getattr(library,prefix+'_text_export_error');error.argtypes=();error.restype=ctypes.c_char_p
    before=path.stat()
    identity=(before.st_size,before.st_mtime_ns,before.st_ctime_ns,before.st_ino,before.st_dev)
    proof_key=(resolved,identity)
    with _ORDER_LOCK:
        ordered=windowed and proof_key in _ORDER_PROOFS
        if ordered:_ORDER_PROOFS.move_to_end(proof_key)
    order=(ctypes.c_uint64*3)(int(ordered))
    scratch=[]
    receipts=[None]*count
    flag=ctypes.c_uint32();stop=Event();errors=[]
    def check():
        if cancelled():raise NativeUnitCancelled('startup Trace export cancelled')
    def watch():
        while not stop.wait(.05):
            try:check()
            except BaseException as exc:errors.append(exc);flag.value=1;return
    thread=Thread(target=watch,daemon=True)
    try:
        check()
        active=[]
        for i,(target,(_,start,end)) in enumerate(zip(targets,windows)):
            try:
                target.parent.mkdir(parents=True,exist_ok=True)
                fd,name=tempfile.mkstemp(dir=_native_path(target.parent),suffix='.part')
            except OSError as exc:
                receipts[i]=exc
                continue
            scratch.append(name);os.close(fd)
            active.append((i,target,start,end))
        count=len(active)
        if not count:return receipts
        stats=(ctypes.c_uint64*(6*count))()
        ranges=(ctypes.c_int64*(2*count))(*(value for _,_,start,end in active for value in (start,end)))
        statuses=(ctypes.c_int*count)()
        destinations=(ctypes.c_char_p*count)(*(name.encode() for name in scratch)) if batch else scratch[0].encode()
        export_call,source_argument=(native_export,source) if native_export is not None else (
            call,_native_path(path).encode())
        with compute_admission.acquire(1,check) if compute_admission is not None else nullcontext():
            thread.start()
            started=perf_counter()
            code=export_call(source_argument,destinations,ranges,count,max(1,before.st_size),
                20_000_000,1024*1024,0 if max_output_bytes is None else max_output_bytes,ctypes.byref(flag),stats,
                *((statuses,) if batch else (order,) if windowed else ()))
        if errors:raise errors[0]
        if code==5:raise NativeUnitCancelled('startup Trace export cancelled')
        if code:raise RuntimeError('startup Trace export failed (code %d): %s'%(code,(error() or b'').decode('utf-8','replace')))
        after=path.stat()
        if identity!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns,after.st_ino,after.st_dev):
            raise ValueError('Trace changed during startup export')
        if windowed and order[0] and not ordered:
            with _ORDER_LOCK:
                _ORDER_PROOFS[proof_key]=None
                if len(_ORDER_PROOFS)>256:_ORDER_PROOFS.popitem(last=False)
        if batch:
            LOG.info('stage=trace_export_batch format=%s windows=%d source_passes=1 scanned_records=%d elapsed_s=%.6f',
                family,count,stats[0],perf_counter()-started)
        elif windowed:
            LOG.info('stage=trace_export format=ftrace mode=%s order_proven=%s scanned_records=%d source_bytes_examined=%d locate_s=%.6f elapsed_s=%.6f',
                'timestamp_seek' if ordered else 'full_scan',bool(order[0]),stats[0],
                order[1] if ordered else before.st_size,order[2]/1e6,perf_counter()-started)
        else:
            LOG.debug('stage=trace_export format=%s source_passes=1 scanned_records=%d elapsed_s=%.6f',
                family,stats[0],perf_counter()-started)
        for i,((index,target,start,end),name) in enumerate(zip(active,scratch)):
            check()
            _,selected,written,unknown,size,escaped=stats[6*i:6*i+6]
            if statuses[i]:
                receipts[index]=RuntimeError('Trace window [%d,%d) export failed (code %d)'%(start,end,statuses[i]))
                continue
            if not written:
                receipts[index]=TraceWindowEmpty('startup context contains no Trace events')
                continue
            try:os.replace(name,_native_path(target))
            except OSError as exc:
                receipts[index]=exc
                continue
            receipt=dict(start_ns=start,end_ns=end,event_count=written,bytes=size,
                unknown_events=unknown,escaped_events=escaped,complete=unknown==0 and escaped==0)
            if family=='sys':
                receipt['malformed_events']=selected-written
                receipt['complete']=receipt['complete'] and not receipt['malformed_events']
            receipts[index]=receipt
        return receipts
    finally:
        stop.set()
        if thread.ident is not None:thread.join()
        for name in scratch:Path(name).unlink(missing_ok=True)
