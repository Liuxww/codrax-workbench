"""Coarse native execution boundary; no Python fact/rule callbacks."""
import ctypes
import json
from threading import Thread


class NativeUnitUnavailable(RuntimeError):
    code = 'native_unit_unavailable'


class NativeUnitCancelled(RuntimeError):
    code = 'cancelled'


class NativeUnitRejected(ValueError):
    code = 'native_unit_rejected'


class _Result(ctypes.Structure):
    _fields_ = [('data', ctypes.c_void_p), ('size', ctypes.c_size_t), ('owner', ctypes.c_void_p)]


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


def _invoke(request, operation, cancelled):
    library = available_library()
    encoded = json.dumps(request, ensure_ascii=False, allow_nan=False,
                         separators=(',', ':')).encode('utf-8')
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
    completed={}
    def compute():
        try:completed['code']=call(encoded,len(encoded),ctypes.byref(flag),ctypes.byref(result))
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
        if flag.value or code == 5: raise NativeUnitCancelled('analysis cancelled during native execution')
        if code == 4: raise MemoryError('native unit allocation failed')
        if not result.data:raise NativeUnitRejected('native unit returned an empty result')
        # The call has returned: copy the transport bytes, then release the
        # native JSON allocation before building the much larger Python tree.
        # Keep cancellation/error cleanup single-owner even if decoding fails.
        raw = ctypes.string_at(result.data, result.size)
        if result.owner:
            owner=result.owner;result.owner=None;release(owner)
        try:
            decoded=raw.decode('utf-8')
            del raw
            document = json.loads(decoded)
            del decoded
        except (UnicodeError,ValueError) as exc:
            raise NativeUnitRejected('native unit returned invalid UTF-8/JSON') from exc
        if not isinstance(document, dict): raise NativeUnitRejected('native unit returned a non-object result')
        if code:
            raise NativeUnitRejected(document.get('error', 'native analysis unit failed: %s' % code))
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
        if result.owner: release(result.owner)


def execute(request, *, cancelled=lambda: False):
    return _invoke(request, 'perfsage_execute_analysis_unit', cancelled)


def reduce(request, *, cancelled=lambda: False):
    return _invoke(request, 'perfsage_reduce_analysis_units', cancelled)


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
