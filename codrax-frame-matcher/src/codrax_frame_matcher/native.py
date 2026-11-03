"""Small C ABI client; cancellation and result ownership remain explicit."""
import ctypes
import hashlib
import json
from pathlib import Path
from threading import Event, Thread


class Result(ctypes.Structure):
    _fields_ = [('data', ctypes.c_void_p), ('size', ctypes.c_size_t), ('owner', ctypes.c_void_p)]


def load_library(library_path=None):
    if library_path is None:
        import sys
        name = 'codrax_matching.dll' if sys.platform == 'win32' else 'codrax_matching.dylib' if sys.platform == 'darwin' else 'codrax_matching.so'
        library_path = Path(__file__).resolve().parents[2] / 'lib' / name
    path = Path(library_path).resolve()
    if not path.is_file():
        raise FileNotFoundError('native library missing: ' + str(path))
    receipt = json.loads(path.with_suffix(path.suffix + '.build.json').read_text('utf-8'))
    if hashlib.sha256(path.read_bytes()).hexdigest() != receipt['artifact_sha256']:
        raise ValueError('native library digest differs from build receipt')
    library = ctypes.CDLL(str(path))
    return library, receipt


def execute(request, library_path, cancelled=None):
    library, receipt = load_library(library_path)
    abi = library.perfsage_analysis_unit_abi
    abi.argtypes = ()
    abi.restype = ctypes.c_int
    if abi() != 1:
        raise RuntimeError('native analysis ABI mismatch')
    call = library.perfsage_execute_analysis_unit
    call.argtypes = (ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(Result))
    call.restype = ctypes.c_int
    free = library.perfsage_analysis_unit_result_free
    free.argtypes = (ctypes.c_void_p,)
    free.restype = None
    flag = ctypes.c_uint32()
    stop = Event()
    def watch():
        while not stop.wait(.05):
            if cancelled and cancelled():
                flag.value = 1
                return
    if cancelled and cancelled():
        raise InterruptedError('frame matching cancelled')
    thread = Thread(target=watch, daemon=True)
    thread.start()
    result = Result()
    try:
        request = dict(request, implementation=dict(abi=1, artifact_sha256=receipt['artifact_sha256']),
                       preparation_identity={})
        payload = json.dumps(request, ensure_ascii=False, allow_nan=False).encode('utf-8')
        code = call(payload, len(payload), ctypes.byref(flag), ctypes.byref(result))
        if result.size > 2**31 - 1:
            raise RuntimeError('native matching result exceeds safe transport size')
        body = json.loads(ctypes.string_at(result.data, result.size)) if result.data and result.size else {}
        if code == 5:
            raise InterruptedError(body.get('error', 'frame matching cancelled'))
        if code:
            raise RuntimeError('native matching failed (code %d): %s' % (code, body.get('error', body)))
        if body.get('schema') != 'codrax-standalone-frame-matches/1':
            raise RuntimeError('library lacks standalone frame matching; rebuild the supplied sources')
        if body.get('frame_matching', {}).get('baseline_frame_preference') != 'longer':
            raise RuntimeError('native library lacks longer-baseline preference; rebuild the supplied native sources')
        if body.get('frame_matching', {}).get('thread_selection_policy') != 'target_input_tid_baseline_exact_thread_name/2':
            raise RuntimeError('native library lacks required input thread_id matching; rebuild the supplied native sources')
        if body.get('frame_matching', {}).get('target_time_policy') != 'source_tid_frame_id_nearest_start_canonical_frame_window/2':
            raise RuntimeError('native library lacks canonical target frame windows; rebuild the supplied native sources')
        if body.get('frame_matching', {}).get('target_feature_policy') != 'trace_counter_onvsync_previous_end/3':
            raise RuntimeError('native library lacks counter/onVsync/previous-end frame windows; rebuild the supplied native sources')
        if body.get('frame_matching', {}).get('matching_priority_policy') != 'key_event_first_near_1s_then_longest/1':
            raise RuntimeError('native library lacks key-event priority and longest fallback; rebuild the supplied native sources')
        return body
    finally:
        if result.owner:
            free(result.owner)
        stop.set()
        thread.join()
