"""Saved conclusion transport; all identity, grouping and impact rules are native."""
import ctypes
import json
from ..native_unit import (_Result, _validate_result, NativeUnitUnavailable,
                           NativeUnitRejected, available_library)
from .decision_kernel import _bound


def _call(action, **payload):
    library = available_library()
    capability = getattr(library, 'perfsage_report_projection_abi', None)
    if capability is None or capability() != 1:
        raise NativeUnitUnavailable('报告结论及帧标记统计需要配对重建 C++ 原生库')
    encoded = json.dumps(dict(schema='native-report-projection-request/1', action=action,
                              **payload), ensure_ascii=False, allow_nan=False,
                         separators=(',', ':')).encode('utf-8')
    result = _Result()
    call = _bound(library, 'perfsage_project_saved_report',
                  (ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(_Result)))
    release = library.perfsage_saved_report_result_free
    release.argtypes = (ctypes.c_void_p,)
    release.restype = None
    try:
        status = call(encoded, len(encoded), ctypes.byref(result))
        if status == 4:
            raise MemoryError('native saved report projection allocation failed')
        value = json.loads(ctypes.string_at(result.data, _validate_result(result)).decode('utf-8'))
        if status:
            raise NativeUnitRejected('saved report projection %s failed: %s' % (action, value.get('error')))
        return value
    finally:
        if result.owner:
            release(result.owner)


def _context(context, *, owners=False):
    """Only saved identity witnesses cross this boundary, never the Trace facts."""
    context = context or {}
    result = context.get('result') or context
    keys = ('android_frame_scope', 'joint_frame_scope', 'frame_thread_facts',
            'frame_composition_scopes', 'associated_render_functions',
            'causal_dependency_functions')
    raw = {key: result[key] for key in keys if key in result}
    sleep = result.get('sleep_investigation') or {}
    raw['sleep_investigation'] = {key: sleep[key] for key in
                                 (('segments',) if owners else ('blocker_ranking', 'top_blocker')) if key in sleep}
    return dict(thread_id=context.get('thread_id'), result=raw,
                hypotheses=(context.get('hypotheses') or [])[:1])


def _rows(action, causes, context=None, **payload):
    causes = list(causes)
    result = _call(action, causes=list(causes), context=_context(context),
                   context_present=bool(context), **payload)['rows']
    # Preserve the existing borrowed-row convention when native made no change.
    return [next((original for original in causes if original == row), row) for row in result]


def append_explanations(existing, causes, *, preserve_primary=True, context=None):
    return _rows('append', list(existing) + list(causes), context,
                 existing_count=len(existing), preserve_primary=preserve_primary)


def identify_conclusions(causes, context=None, *, normalize=True):
    return _rows('identify', causes, context, normalize=normalize)


def merge_conclusions(causes, context=None):
    return _rows('merge', causes, context)


def java_lock_owners(finding, markers):
    return _call('lock_owners', markers=markers, context=_context(finding, owners=True))['rows']
