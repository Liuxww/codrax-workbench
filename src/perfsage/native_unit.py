"""Coarse native execution boundary; no Python fact/rule callbacks."""
import ctypes
import json
import sys
import logging
from time import perf_counter
from threading import Thread
from .memory_observation import MemoryObservation


class NativeUnitUnavailable(RuntimeError):
    code = 'native_unit_unavailable'


class NativeUnitCancelled(RuntimeError):
    code = 'cancelled'


class NativeUnitRejected(ValueError):
    code = 'native_unit_rejected'


class _Result(ctypes.Structure):
    _fields_ = [('data', ctypes.c_void_p), ('size', ctypes.c_size_t), ('owner', ctypes.c_void_p)]


# ctypes.string_at has used a signed C int/long length on supported Python
# builds, even when size_t and Py_ssize_t are 64-bit.  Keep the ABI transport
# within the common safe bound; a large native document is not copied in parts.
_MAX_RESULT_BYTES = min(sys.maxsize, (1 << (ctypes.sizeof(ctypes.c_int) * 8 - 1)) - 1)
LOG=logging.getLogger('perfsage.vnext')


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


def _invoke(request, operation, cancelled, progress=None):
    memory = MemoryObservation(operation, request.get("unit_identity") if isinstance(request, dict) else None)
    memory.mark("before_request_encode")
    library = available_library()
    encode_started=perf_counter()
    transport=request
    if request.get('schema')=='native-analysis-unit-request/1':
        capability=getattr(library,'perfsage_analysis_unit_transport_abi',None)
        if capability is None:
            raise NativeUnitUnavailable('原生结果去重传输能力未编入运行库；需要重新构建原生库')
        capability.argtypes=();capability.restype=ctypes.c_int
        if capability()!=1:raise NativeUnitUnavailable('原生结果传输能力版本不匹配')
        transport=dict(request,transport_codec='native-checkpoint-shared-fields/1')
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
    completed={}
    def compute():
        try:
            started=perf_counter()
            args=(encoded,len(encoded),ctypes.byref(flag),ctypes.byref(result))
            completed['code']=call(*args,observer,None) if observer is not None else call(*args)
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
        try:
            decode_started=perf_counter()
            decoded=raw.decode('utf-8')
            del raw
            document = json.loads(decoded)
            del decoded
            memory.mark('python_result_decoded')
            LOG.warning('stage=native_transport operation=%s action=%s unit=%s request_bytes=%d result_bytes=%d '
                'encode_s=%.6f native_call_s=%.6f copy_release_s=%.6f decode_s=%.6f',
                operation,request.get('action'),request.get('unit_identity'),len(encoded),size,
                encode_s,completed['elapsed_s'],copy_s,perf_counter()-decode_started)
        except (UnicodeError,ValueError) as exc:
            raise NativeUnitRejected('native unit returned invalid UTF-8/JSON') from exc
        if not isinstance(document, dict): raise NativeUnitRejected('native unit returned a non-object result')
        if code:
            raise NativeUnitRejected(document.get('error', 'native analysis unit failed: %s' % code))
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


def execute(request, *, cancelled=lambda: False):
    return _invoke(request, 'perfsage_execute_analysis_unit', cancelled)


def reduce(request, *, cancelled=lambda: False, progress=None):
    return _invoke(request, 'perfsage_reduce_analysis_units', cancelled, progress)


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


def report_versions(request, *, cancelled=lambda: False):
    """Read-only native categories over saved findings, without Trace queries."""
    if request.get('schema')!='native-report-version-comparison/1':
        raise NativeUnitRejected('invalid saved report comparison schema')
    return _invoke(request,'perfsage_execute_analysis_unit',cancelled)
