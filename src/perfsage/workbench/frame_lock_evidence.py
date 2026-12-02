"""Measure locks on the selected callback in the already exported frame clip."""
from .. import native_unit


def collect_frame_lock_evidence(clip_path, frame, frame_platform, *, cancelled=lambda: False):
    callback = frame.get('callback') or frame
    platform = frame_platform or callback.get('platform')
    if frame.get('vsync_id') is None or platform not in ('aosp', 'android', 'guest', 'harmony', 'openharmony'):
        return dict(status='insufficient', reason='callback_identity_unavailable', waits=[])
    start, end = callback['start_ns'], callback['end_ns']
    anchor = dict(thread_id=frame['thread_id'], frame_id=frame['vsync_id'], start_ns=start, end_ns=end)
    source = dict(source_id=frame['source_id'], side=frame['side'], platform=platform,
                  frame_platform=platform, format='text_ftrace', path=str(clip_path))
    request = dict(schema='native-summary-frame-scan-request/1', source=source,
                   configuration=dict(frame_platform=platform), thread_id=0,
                   start_ns=max(0, start-200_000_000), end_ns=end+200_000_000,
                   frame_issue_sample=dict(kind='frame_lock_evidence', frames=[anchor],
                       source_integrity_status=frame.get('source_integrity_status', 'not_reported'),
                       evidence_input='exported_clip'))
    result = native_unit.execute(request, cancelled=cancelled)
    if result.get('schema') != 'native-frame-lock-evidence/1':
        raise native_unit.NativeUnitRejected('原生库没有返回选中回调的结构化锁证据')
    return result
