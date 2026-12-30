"""Coarse native execution boundary; no Python fact/rule callbacks."""
import ctypes
import json
import sys
import logging
from dataclasses import dataclass
from typing import BinaryIO
from contextlib import contextmanager
from time import perf_counter
from threading import Thread
from .memory_observation import MemoryObservation
from .trace_clock import measurement_ns


class NativeUnitUnavailable(RuntimeError):
    code = 'native_unit_unavailable'


class NativeUnitCancelled(RuntimeError):
    code = 'cancelled'


class NativeUnitRejected(ValueError):
    code = 'native_unit_rejected'


class _Result(ctypes.Structure):
    _fields_ = [('data', ctypes.c_void_p), ('size', ctypes.c_size_t), ('owner', ctypes.c_void_p)]


class _WindowInput(ctypes.Structure):
    _fields_ = [('data', ctypes.c_void_p), ('size', ctypes.c_uint64)]


@dataclass
class BlockInput:
    stream: BinaryIO
    size: int

    def native_handle(self):
        if sys.platform=='win32':
            from msvcrt import get_osfhandle
            return get_osfhandle(self.stream.fileno())
        return self.stream.fileno()


class Snapshot:
    """Bounded native blocks, owned by one slot in ConsumableInputs."""

    def __init__(self,stream,size,check):
        from weakref import finalize
        library=available_library()
        if not hasattr(library,'perfsage_snapshot_storage_bytes'):
            raise NativeUnitUnavailable('原生压缩快照入口未编入运行库，需要配套构建')
        create=library.perfsage_snapshot_create
        create.argtypes=()
        create.restype=ctypes.c_void_p
        free=library.perfsage_snapshot_free
        free.argtypes=(ctypes.c_void_p,)
        free.restype=None
        append=library.perfsage_snapshot_append
        append.argtypes=(ctypes.c_void_p,ctypes.c_void_p,ctypes.c_size_t)
        append.restype=ctypes.c_int
        self.pointer=create()
        if not self.pointer:raise MemoryError('native Trace snapshot')
        finalize(self,free,self.pointer)
        self.size=size
        buffer=(ctypes.c_ubyte*min(size,8*1024*1024))()
        view=memoryview(buffer).cast('B')
        remaining=size
        while remaining:
            count=min(remaining,len(view))
            offset=0
            while offset<count:
                check()
                length=stream.readinto(view[offset:count])
                if not length:raise OSError('short staged Trace read')
                offset+=length
            code=append(self.pointer,buffer,count)
            if code==4:raise MemoryError('native Trace snapshot block')
            if code:raise NativeUnitRejected('invalid Trace snapshot block')
            remaining-=count
        storage=library.perfsage_snapshot_storage_bytes
        storage.argtypes=(ctypes.c_void_p,)
        storage.restype=ctypes.c_size_t
        self.storage_bytes=storage(self.pointer)

    def __len__(self):
        return self.size


class ConsumableInputs(list):
    """Private buffers and open block inputs for one native call."""

    def consumed(self,index):
        # Parallel text readers release their own slot. The final notification
        # after joining all readers uses the one-past-end index.
        if index==len(self):
            self.clear()
        else:
            self[index]=None


_InputsConsumed = ctypes.CFUNCTYPE(None,ctypes.c_size_t)


# ctypes.string_at has used a signed C int/long length on supported Python
# builds, even when size_t and Py_ssize_t are 64-bit. Contiguous results and
# stream receipt headers retain this bound; stream bodies use bounded chunks.
_MAX_RESULT_BYTES = min(sys.maxsize, (1 << (ctypes.sizeof(ctypes.c_int) * 8 - 1)) - 1)
_MAX_STREAM_BYTES = min(sys.maxsize, (1 << 63) - 1)
_MAX_STREAM_CHUNK_BYTES = 65536
LOG=logging.getLogger('perfsage.vnext')


def _stream_total(current,size):
    """Validate a bounded chunk independently of the contiguous-copy ceiling."""
    if not 0 < size <= _MAX_STREAM_CHUNK_BYTES:
        raise NativeUnitRejected('invalid native stream chunk')
    if current < 0 or current > _MAX_STREAM_BYTES-size:
        raise NativeUnitRejected('native stream exceeds signed 64-bit byte count')
    return current+size


def _validate_result(result):
    if not result.data or not result.owner:
        raise NativeUnitRejected('native unit returned invalid result ownership: data and owner are required')
    size = result.size
    if not 0 < size <= _MAX_RESULT_BYTES:
        raise NativeUnitRejected(
            'native unit result transport size rejected: %s bytes; safe range is 1..%s bytes' %
            (size, _MAX_RESULT_BYTES))
    return size


def available_library():
    from .interval_ops import native_library
    library = native_library()
    required = ('perfsage_analysis_unit_abi', 'perfsage_execute_analysis_unit',
                'perfsage_reduce_analysis_units', 'perfsage_analysis_unit_result_free')
    if not all(hasattr(library, name) for name in required):
        raise NativeUnitUnavailable('完整原生分析模块尚未编入运行库；请在模块集成后构建并更新原生库')
    abi = library.perfsage_analysis_unit_abi
    abi.argtypes = (); abi.restype = ctypes.c_int
    if abi() != 1:
        raise NativeUnitUnavailable('整单元原生 ABI 不匹配；需要重新构建原生库')
    return library


def implementation_identity():
    library = available_library()
    digest = getattr(library, '_codrax_artifact_digest', None)
    if not digest:
        raise NativeUnitUnavailable('原生库缺少已验证的构建身份')
    return dict(abi=1, artifact_sha256=digest)


def _decode_document(text):
    try:
        document=json.loads(text)
    except ValueError as exc:
        raise NativeUnitRejected('native unit returned invalid UTF-8/JSON') from exc
    if not isinstance(document,dict):
        raise NativeUnitRejected('native unit returned a non-object result')
    return document


def _restore_cards(document,cancelled):
    if '_native_subtree_aliases' in document:
        from .vnext.checkpoint_codec import _restore_subtrees
        return _restore_subtrees(document,document.pop('_native_subtree_aliases'),cancelled,read_only=True)
    return document


def frame_card_text(raw):
    """Decode strictly before dropping the sole queue reference to the bytes."""
    try:
        return raw.decode('utf-8')
    except UnicodeError as exc:
        raise NativeUnitRejected('native unit returned invalid UTF-8/JSON') from exc


def decode_frame_cards(text,cancelled):
    """Expand the existing private transport only after the projection worker is admitted."""
    if isinstance(text,bytes):
        text=frame_card_text(text)
    document=_decode_document(text)
    del text
    return _restore_cards(document,cancelled)


def bound_source_config(config):
    """After source selection the kernel receives descriptors and explicit windows."""
    return {k:v for k,v in config.items() if k not in ('source_contexts','prepared_local_tools')}


def _invoke(request, operation, cancelled, progress=None, *, stream=None, checkpoint=False, on_stream=None,
            owned=None,retained=None,summary_cache=None,window_inputs=None,defer_card_decode=False):
    request_metadata = request if isinstance(request, dict) else {}
    metadata_only=(request_metadata.get('schema')=='native-analysis-tools-request/1' and
                   request_metadata.get('action') in ('prepare','reserve','io_plan'))
    # These narrow control messages must not scan the entire retained Trace
    # working set per boundary. RSS/timing remain; resource guards still use USS.
    memory = MemoryObservation(operation, request_metadata.get("unit_identity"),full=not metadata_only)
    memory.mark("before_request_encode")
    library = available_library()
    encode_started=perf_counter()
    transport=request
    if request_metadata.get('schema')=='native-summary-frame-scan-request/1' and request.get('configuration'):
        transport=dict(request,configuration=bound_source_config(request['configuration']))
    if request_metadata.get('schema')=='native-analysis-unit-request/1':
        capability=getattr(library,'perfsage_analysis_unit_transport_abi',None)
        if capability is None:
            raise NativeUnitUnavailable('原生结果去重传输能力未编入运行库；需要重新构建原生库')
        capability.argtypes=();capability.restype=ctypes.c_int
        if capability()!=1:raise NativeUnitUnavailable('原生结果传输能力版本不匹配')
        transport=dict(request,transport_codec='native-checkpoint-shared-fields/1')
        manifest=request.get('manifest') or {}
        config=manifest.get('config') or {}
        for section in ('jank_detection','thresholds'):
            settings=config.get(section) or {}
            times={key:measurement_ns(value)/1_000_000 for key,value in settings.items()
                   if key.endswith('_ms') and type(value) is float}
            if times:
                config={**config,section:{**settings,**times}}
                transport['manifest']={**manifest,'config':config}
    if checkpoint:transport=dict(transport,result_storage='checkpoint')
    encoded = json.dumps(transport, ensure_ascii=False, allow_nan=False,
                         separators=(',', ':')).encode('utf-8')
    encode_s=perf_counter()-encode_started
    memory.mark('request_encoded')
    flag = ctypes.c_uint32()
    errors = []

    def observe():
        try:
            if cancelled(): flag.value = 1
        except BaseException as exc:
            errors.append(exc); flag.value = 1

    observe()
    if errors: raise errors[0]
    if flag.value: raise NativeUnitCancelled('analysis cancelled before native execution')

    result = _Result()
    call = getattr(library, operation)
    call.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(_Result))
    call.restype = ctypes.c_int
    if summary_cache is not None:
        call = library.perfsage_execute_summary_fact_query
        call.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint32),
                         ctypes.POINTER(_Result), ctypes.c_void_p)
        call.restype = ctypes.c_int
    release = library.perfsage_analysis_unit_result_free
    release.argtypes = (ctypes.c_void_p,); release.restype = None
    # The optional extension reports observations only; old ABI 1 callers keep
    # their exact entry point. The synchronous callback lifetime is the entire
    # call including cancellation join. ctypes acquires the GIL for it.
    observer=None;latest_progress={}
    if progress is not None:
        name='perfsage_reduce_analysis_units_observed'
        if not hasattr(library,name):
            raise NativeUnitUnavailable('原生规约进度入口尚未编入运行库；需要匹配的原生构建')
        callback_type=ctypes.CFUNCTYPE(None,ctypes.c_void_p,ctypes.c_char_p,
            ctypes.c_uint64,ctypes.c_uint64,ctypes.c_uint64,ctypes.c_uint64,ctypes.c_uint64)
        def observed(context,phase,verified,reduced,total,verified_bytes,input_bytes):
            try:
                latest_progress.update(phase=phase.decode('ascii'),verified_units=verified,
                    reduced_units=reduced,total_units=total,verified_checkpoint_bytes=verified_bytes,
                    checkpoint_bytes=input_bytes)
                progress(dict(latest_progress))
            except BaseException as exc:
                errors.append(exc);flag.value=1
        observer=callback_type(observed)
        call=getattr(library,name)
        call.argtypes=(ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(_Result),callback_type,ctypes.c_void_p)
        call.restype=ctypes.c_int
    writer=None;streamed_bytes=0
    if stream is not None:
        capability=getattr(library,'perfsage_analysis_unit_stream_abi',None)
        if capability is None:raise NativeUnitUnavailable('原生分块结果能力未编入运行库；需要配套构建')
        capability.argtypes=();capability.restype=ctypes.c_int
        if capability()!=1:raise NativeUnitUnavailable('原生分块结果能力版本不匹配')
        large_stream=getattr(library,'perfsage_analysis_unit_stream64_abi',None)
        if large_stream is None:
            raise NativeUnitUnavailable('原生64位分块结果能力未编入运行库；需要配套构建')
        large_stream.argtypes=();large_stream.restype=ctypes.c_int
        if large_stream()!=1:raise NativeUnitUnavailable('原生64位分块结果能力版本不匹配')
        reducing=operation=='perfsage_reduce_analysis_units'
        name=('perfsage_native_outcome_checkpoint64' if owned is not None else
              'perfsage_reduce_analysis_units_stream64' if reducing else 'perfsage_execute_analysis_unit_stream64')
        if not hasattr(library,name):raise NativeUnitUnavailable('原生64位分块入口未编入运行库: %s；需要配套构建' % name)
        call=getattr(library,name)
        writer_type=ctypes.CFUNCTYPE(ctypes.c_int,ctypes.c_void_p,ctypes.c_void_p,ctypes.c_size_t)
        def write(context,data,size):
            nonlocal streamed_bytes
            try:
                if not data:raise NativeUnitRejected('invalid native stream chunk')
                total=_stream_total(streamed_bytes,size)
                if streamed_bytes==0 and on_stream is not None:on_stream()
                accepted=stream(ctypes.string_at(data,size))
                if accepted is not None and accepted!=size:
                    detail=accepted if isinstance(accepted,int) else 'type='+type(accepted).__name__
                    raise NativeUnitRejected('native stream short write: accepted %s of %s bytes' % (detail,size))
                streamed_bytes=total
                return 0
            except BaseException as exc:
                errors.append(exc);flag.value=1;return 1
        writer=writer_type(write)
        call.argtypes=(ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(_Result))+((ctypes.c_void_p,) if owned is not None else ())+(writer_type,ctypes.c_void_p)+((ctypes.c_void_p,ctypes.c_void_p) if reducing else ())
        call.restype=ctypes.c_int
    elif window_inputs is not None:
        consume=isinstance(window_inputs,ConsumableInputs)
        packed=any(isinstance(raw,Snapshot) for raw in window_inputs)
        block_input=packed or any(isinstance(raw,BlockInput) for raw in window_inputs)
        name=('perfsage_execute_analysis_unit_read_snapshots' if packed else
              'perfsage_execute_analysis_unit_read_files' if block_input else
              'perfsage_execute_analysis_unit_consume_sources' if consume else
              'perfsage_execute_analysis_unit_window_inputs')
        call=getattr(library,name,None)
        if call is None:raise NativeUnitUnavailable('原生窗口输入能力未编入运行库；需要配套构建')
        if block_input and not consume:
            raise NativeUnitRejected('block inputs require private ownership')
        consumed=(_InputsConsumed(window_inputs.consumed),) if consume else ()
        if block_input:
            files=(ctypes.c_ssize_t*len(window_inputs))(*(
                raw.native_handle() if isinstance(raw,BlockInput) else -1 for raw in window_inputs))
            consumed+=(files,)
        if packed:
            snapshots=(ctypes.c_void_p*len(window_inputs))(*(
                raw.pointer if isinstance(raw,Snapshot) else None for raw in window_inputs))
            consumed+=(snapshots,)
        call.argtypes=(ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(_Result),
                       ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(_WindowInput),ctypes.c_size_t)+(
                       (_InputsConsumed,) if consume else ())+((ctypes.POINTER(ctypes.c_ssize_t),) if block_input else ())+(
                       (ctypes.POINTER(ctypes.c_void_p),) if packed else ())
        call.restype=ctypes.c_int
        raw_inputs=(_WindowInput*len(window_inputs))(*(
            _WindowInput(None,raw.size) if isinstance(raw,(BlockInput,Snapshot)) else
            _WindowInput(ctypes.addressof(raw),len(raw)) if raw is not None else _WindowInput()
            for raw in window_inputs))
    elif owned is not None or retained is not None:
        name='perfsage_native_outcome_tools' if owned is not None else 'perfsage_execute_analysis_unit_owned'
        if not hasattr(library,name):raise NativeUnitUnavailable('原生结果所有权能力未编入运行库；需要配套构建')
        call=getattr(library,name)
        call.argtypes=(ctypes.c_char_p,ctypes.c_size_t,ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(_Result),
            ctypes.c_void_p if owned is not None else ctypes.POINTER(ctypes.c_void_p))
        call.restype=ctypes.c_int
    completed={}
    def compute():
        try:
            started=perf_counter()
            args=(encoded,len(encoded),ctypes.byref(flag),ctypes.byref(result))
            if writer is not None:
                extra=(ctypes.cast(observer,ctypes.c_void_p) if observer is not None else None,None) if reducing else ()
                owner_arg=(owned._pointer(),) if owned is not None else ()
                completed['code']=call(*args,*owner_arg,writer,None,*extra)
            elif summary_cache is not None:completed['code']=call(*args,summary_cache)
            elif owned is not None:completed['code']=call(*args,owned._pointer())
            elif window_inputs is not None:
                completed['code']=call(*args,ctypes.byref(retained) if retained is not None else None,
                                       raw_inputs,len(raw_inputs),*consumed)
            elif retained is not None:completed['code']=call(*args,ctypes.byref(retained))
            else:completed['code']=call(*args,observer,None) if observer is not None else call(*args)
            completed['elapsed_s']=perf_counter()-started
        except BaseException as exc:completed['error']=exc
    # Keep the calling thread responsive to Ctrl+C even when a synchronous
    # ctypes call would otherwise defer Python's signal handler until return.
    # This is still exactly one native computation, with no analysis callback.
    worker=Thread(target=compute,name='native-unit-computation',daemon=True)
    worker.start()
    try:
        while worker.is_alive():
            worker.join(.1)
            observe()
        observe()
        if errors: raise errors[0]
        if 'error' in completed:raise completed['error']
        code=completed['code']
        memory.mark('native_returned')
        if flag.value or code == 5: raise NativeUnitCancelled('analysis cancelled during native execution')
        if code == 4: raise MemoryError('native unit allocation failed')
        size = _validate_result(result)
        if progress is not None and not code:
            progress(dict(latest_progress,phase='result_decoding'))
        # The call has returned: copy the transport bytes, then release the
        # native JSON allocation before building the much larger Python tree.
        # Keep cancellation/error cleanup single-owner even if decoding fails.
        try:
            copy_started=perf_counter()
            raw = ctypes.string_at(result.data, size)
        except (OverflowError, SystemError) as exc:
            raise NativeUnitRejected('native unit result transport copy rejected') from exc
        if result.owner:
            owner=result.owner;result.owner=None;release(owner)
        memory.mark('native_buffer_released_transport_copy_retained')
        copy_s=perf_counter()-copy_started
        cards=request_metadata.get('marker_learning_transport') in (
            'native-frame-card-projection/1','native-frame-card-projection/2')
        if cards and defer_card_decode and not code:
            LOG.warning('stage=native_transport operation=%s unit=%s result_bytes=%d native_call_s=%.6f decode=projection',
                        operation,request_metadata.get('unit_identity'),size,completed['elapsed_s'])
            return raw
        try:
            decode_started=perf_counter()
            decoded=raw.decode('utf-8')
            del raw
            document = _decode_document(decoded)
            del decoded
            memory.mark('python_result_decoded')
            LOG.warning('stage=native_transport operation=%s action=%s unit=%s request_bytes=%d result_bytes=%d '
                'encode_s=%.6f native_call_s=%.6f copy_release_s=%.6f decode_s=%.6f',
                operation,request_metadata.get('action'),request_metadata.get('unit_identity'),len(encoded),size,
                encode_s,completed['elapsed_s'],copy_s,perf_counter()-decode_started)
        except UnicodeError as exc:
            raise NativeUnitRejected('native unit returned invalid UTF-8/JSON') from exc
        if code:
            raise NativeUnitRejected(document.get('error', 'native analysis unit failed: %s' % code))
        if stream is not None and (type(document.get('streamed_bytes')) is not int or
                                   document['streamed_bytes']!=streamed_bytes):
            raise NativeUnitRejected('native stream length does not match receipt: received=%s receipt=%r' %
                                     (streamed_bytes,document.get('streamed_bytes')))
        if cards:
            document=_restore_cards(document,cancelled)
        if 'checkpoint_codec' in document:
            from .vnext.checkpoint_codec import decode
            document=decode(document)
        return document
    except BaseException:
        flag.value=1
        raise
    finally:
        # Native owns borrowed request/result buffers until it observes the
        # flag and exits. Never free a live result or detach a cancelled call.
        while worker.is_alive():
            try:worker.join(.1)
            except KeyboardInterrupt:flag.value=1
        if result.owner:
            owner=result.owner;result.owner=None;release(owner)

        encoded = None
        memory.mark("request_buffer_released_result_retained")


def execute(request, *, cancelled=lambda: False,window_inputs=None,defer_card_decode=False):
    return _invoke(request, 'perfsage_execute_analysis_unit', cancelled,window_inputs=window_inputs,
                   defer_card_decode=defer_card_decode)


def reduce(request, *, cancelled=lambda: False, progress=None):
    return _invoke(request, 'perfsage_reduce_analysis_units', cancelled, progress)


def execute_checkpoint(request, write, *, cancelled=lambda:False,on_stream=None):
    if request.get('schema')!='native-analysis-unit-request/1':
        raise NativeUnitRejected('checkpoint stream requires an analysis unit request')
    return _invoke(request,'perfsage_execute_analysis_unit',cancelled,stream=write,checkpoint=True,on_stream=on_stream)


def require_tool_pipeline():
    library=available_library()
    capability=getattr(library,'perfsage_analysis_unit_tool_pipeline_abi',None)
    if capability is None:
        raise NativeUnitUnavailable('原生工具流水线能力未编入运行库；需要配套构建')
    capability.argtypes=();capability.restype=ctypes.c_int
    if capability()!=1:
        raise NativeUnitUnavailable('原生工具流水线 ABI 不匹配；需要配套构建')


def require_io_mapping():
    library=available_library()
    capability=getattr(library,'perfsage_analysis_unit_io_mapping_abi',None)
    if capability is None:
        raise NativeUnitUnavailable('原生独立 IO 映射能力未编入运行库；需要配套构建')
    capability.argtypes=();capability.restype=ctypes.c_int
    if capability()!=1:
        raise NativeUnitUnavailable('原生独立 IO 映射 ABI 不匹配；需要配套构建')


def require_marker_learning_transport():
    library = available_library()
    capability = getattr(library, 'perfsage_marker_learning_transport_abi', None)
    if capability is None or capability() != 1:
        raise NativeUnitUnavailable('原生帧标记统计传输能力缺失；需要配对重建原生库')


@contextmanager
def summary_fact_cache(directory):
    library=available_library()
    open_cache=library.perfsage_summary_fact_cache_open
    open_cache.argtypes=(ctypes.c_char_p,);open_cache.restype=ctypes.c_void_p
    close_cache=library.perfsage_summary_fact_cache_close
    close_cache.argtypes=(ctypes.c_void_p,);close_cache.restype=None
    cache=open_cache(str(directory).encode('utf8'))
    if not cache:
        raise NativeUnitUnavailable('无法创建原生总结事实缓存')
    try:
        def query(request, *, cancelled):
            return _invoke(request,'perfsage_execute_analysis_unit',cancelled,summary_cache=cache)

        exports={'text_ftrace':library.perfsage_summary_export_ftrace,
                 'openharmony_sys':library.perfsage_summary_export_sys}
        export_types=(ctypes.c_void_p,ctypes.c_char_p,ctypes.c_char_p,
            ctypes.POINTER(ctypes.c_int64),ctypes.c_size_t,ctypes.c_uint64,ctypes.c_uint64,
            ctypes.c_uint64,ctypes.c_uint64,ctypes.POINTER(ctypes.c_uint32),ctypes.POINTER(ctypes.c_uint64))
        for export in exports.values():
            export.argtypes=export_types
            export.restype=ctypes.c_int

        def export_source(source,*args):
            asset=json.dumps(source,ensure_ascii=False,allow_nan=False).encode('utf8')
            return exports[source['format']](cache,asset,*args)

        query.export_source=export_source
        yield query
    finally:
        close_cache(cache)


class NativeOwnedOutcome:
    """One explicit native result owner, never a Trace/fact cache or registry."""
    def __init__(self,pointer,header,library):
        self._handle=pointer;self.header=header;self._library=library
    def _pointer(self):
        if not self._handle.value:raise NativeUnitRejected('native outcome is closed')
        return self._handle
    def close(self):
        if self._handle.value:
            release=self._library.perfsage_native_outcome_free
            release.argtypes=(ctypes.c_void_p,);release.restype=None
            release(self._handle);self._handle.value=None
    def __enter__(self):return self
    def __exit__(self,*exc):self.close()
    def __del__(self):self.close()
    def get(self,key,default=None):return self.header.get(key,default)
    def __getitem__(self,key):return self.header[key]
    def plan_tools(self,state,cancelled):
        return _invoke(dict(schema='native-analysis-tools-request/1',action='plan',state=state),
            'perfsage_execute_analysis_unit',cancelled,owned=self)
    def prepare_tools(self,cancelled):
        require_tool_pipeline()
        return _invoke(dict(schema='native-analysis-tools-request/1',action='prepare'),
            'perfsage_execute_analysis_unit',cancelled,owned=self)
    def materialize_tools(self,reservation,cancelled):
        require_tool_pipeline()
        return _invoke(dict(schema='native-analysis-tools-request/1',action='materialize',reservation=reservation),
            'perfsage_execute_analysis_unit',cancelled,owned=self)
    def apply_tools(self,plan,replies,cancelled):
        self.header=_invoke(dict(schema='native-analysis-tools-request/1',action='apply',plan=plan,replies=replies),
            'perfsage_execute_analysis_unit',cancelled,owned=self)
        return self
    def plan_io(self,cancelled):
        require_io_mapping()
        return _invoke(dict(schema='native-analysis-tools-request/1',action='io_plan'),
            'perfsage_execute_analysis_unit',cancelled,owned=self)
    def finalize_frames(self,manifest,cancelled,*,marker_learning=False,execution_slots=1,card_projection=False):
        extra={}
        if marker_learning or card_projection:
            require_marker_learning_transport()
            extra['marker_learning_transport']=('native-frame-card-projection/1' if card_projection else 'native-marker-learning-batches/1')
        return _invoke(dict(schema='native-analysis-tools-request/1',action='finalize_frames',manifest=manifest,
                            execution_slots=execution_slots,**extra),
            'perfsage_execute_analysis_unit',cancelled,owned=self)
    def write_checkpoint(self,write,*,cancelled,on_stream=None):
        self.header=_invoke(dict(schema='native-owned-checkpoint-request/1'),
            'perfsage_execute_analysis_unit',cancelled,owned=self,stream=write,checkpoint=True,on_stream=on_stream)
        return self.header


def execute_owned(request,*,cancelled=lambda:False,window_inputs=None):
    pointer=ctypes.c_void_p();library=available_library()
    required=('perfsage_execute_analysis_unit_owned','perfsage_native_outcome_tools',
              'perfsage_native_outcome_checkpoint','perfsage_native_outcome_free')
    if any(not hasattr(library,name) for name in required):
        raise NativeUnitUnavailable('原生结果所有权能力未编入运行库；需要配套构建')
    try:
        header=_invoke(request,'perfsage_execute_analysis_unit',cancelled,retained=pointer,window_inputs=window_inputs)
        if not pointer.value:raise NativeUnitRejected('native outcome owner is missing')
        return NativeOwnedOutcome(pointer,header,library)
    except BaseException:
        if pointer.value:NativeOwnedOutcome(pointer,{},library).close()
        raise


def reduce_streamed(request, *, workspace,cancelled=lambda:False,progress=None,findings=None,compute=None):
    """Decode a reduction; an optional internal row sink remains caller-owned."""
    from tempfile import TemporaryFile
    from .json_stream import read_json_chunks
    frozen=request.get('frozen_input')
    subtree_codec='native-result-shared-subtrees/2' if isinstance(frozen,dict) and frozen.get('kind')=='fence-gap' and findings is None else None
    if subtree_codec:request=dict(request,result_subtree_codec=subtree_codec)
    with TemporaryFile(mode='w+b',dir=workspace) as stream:
        if compute is None:
            metadata=_invoke(request,'perfsage_reduce_analysis_units',cancelled,progress,stream=stream.write)
        else:
            from contextlib import ExitStack
            pending=bytearray()
            def write_pending():
                if stream.write(pending)!=len(pending):
                    raise OSError('short write of native reduction output')
                pending.clear()
            with ExitStack() as grant:
                request=dict(request,execution_slots=grant.enter_context(compute()))
                def write(chunk):
                    pending.extend(chunk)
                    if len(pending)>=1024*1024:
                        # The synchronous native writer callback has paused encoding.
                        # Coalesce chunks to avoid a worker round trip on every callback.
                        grant.close()
                        write_pending()
                        grant.enter_context(compute())
                    return len(chunk)
                metadata=_invoke(request,'perfsage_reduce_analysis_units',cancelled,progress,stream=write)
            if pending:write_pending()
        if metadata.get('schema')!='native-stream-result/1':raise NativeUnitRejected('invalid native stream receipt')
        if subtree_codec and (metadata.get('subtree_codec')!=subtree_codec or metadata.get('subtree_aliases_field')!='_native_subtree_aliases'):
            raise NativeUnitRejected('native subtree transport codec unavailable; rebuild the paired native library')
        stream.seek(0)
        try:value=read_json_chunks(stream,cancelled,findings=findings)
        except (ValueError,UnicodeError) as exc:
            raise NativeUnitRejected('native stream returned invalid UTF-8/JSON') from exc
        if not isinstance(value,dict):raise NativeUnitRejected('native stream returned a non-object calculation')
        if subtree_codec:
            aliases=value.pop('_native_subtree_aliases',None)
            if not isinstance(aliases,list):raise NativeUnitRejected('invalid native streamed subtree aliases')
            if aliases:
                from .vnext.checkpoint_codec import _restore_subtrees
                value=_restore_subtrees({'analysis':value},aliases,cancelled)['analysis']
        return value


def plan_fragments(request, *, cancelled=lambda: False):
    """Plan bounded fragment work from native candidate catalogue receipts."""
    if request.get('schema')!='native-fragment-plan-request/1':
        raise NativeUnitRejected('invalid native fragment plan request schema')
    return _invoke(request, 'perfsage_execute_analysis_unit', cancelled)


def tools(request, *, cancelled=lambda: False):
    """Native admission/application of external transport; no Trace reanalysis."""
    if request.get('schema')!='native-analysis-tools-request/1':
        raise NativeUnitRejected('invalid native tool request schema')
    return _invoke(request, 'perfsage_execute_analysis_unit', cancelled)
