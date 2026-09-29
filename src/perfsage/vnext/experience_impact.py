"""Conservative, evidence-backed estimate of *visible* impact.

This is deliberately separate from frame duration and root-cause inference:
neither a slow doFrame nor a PresentFence gap proves that an application
animation visibly stalled.  Unknown is the default, not "no impact".
"""
import re


_FIRST_DRAW = re.compile(r'(?<![\w])(?:FIRST_DRAW_FRAME|first[ _-]?draw[ _-]?frame)(?![\w])', re.I)
_PREDICTION_ERROR = re.compile(r'(?<![\w])PredictionError(?![\w])', re.I)
_TOUCH = re.compile(r'(?<![\w])ACTION_(?:DOWN|UP|MOVE)(?![\w])', re.I)


def _markers(raw, start_ns, end_ns, pattern, thread_ids=None):
    found = []
    for tid, spans in (raw.get('functions') or {}).items():
        if thread_ids is not None and str(tid) not in thread_ids:
            continue
        for span in spans:
            if (pattern.search(span.get('name') or '') and
                    int(span['start_ns']) < end_ns and int(span['end_ns']) > start_ns):
                found.append(span)
    return found


def classify_experience(raw, start_ns, end_ns, *, frames):
    """Return a bounded statement; never infer visibility from missing events.

    `FIRST_DRAW_FRAME` denotes a new Window's first draw, not the first frame
    after touch.  FrameTimeline PredictionError is only a likely-low-impact
    signal if it is explicit and isolated to this observation interval.
    """
    frame_thread_ids={str(frame['thread_id']) for frame in frames if frame.get('thread_id') is not None}
    if frame_thread_ids and _markers(raw, start_ns, end_ns, _FIRST_DRAW, frame_thread_ids):
        return dict(status='likely_low', code='first_window_draw',
                    conclusion='窗口首绘帧延迟，通常不造成动画跳帧',
                    evidence='候选绘帧线程明确标记 FIRST_DRAW_FRAME；不能据此排除启动响应延迟')
    if _markers(raw, start_ns, end_ns, _PREDICTION_ERROR) and len(frames) <= 1:
        return dict(status='likely_low', code='isolated_prediction_error',
                    conclusion='单次显示预测偏差通常不易察觉',
                    evidence='Trace 明确标记 PredictionError；不代表整个区间无体验影响')
    if _markers(raw, start_ns, end_ns, _TOUCH):
        return dict(status='undetermined', code='touch_response_unverified',
                    conclusion='触摸响应是否受影响待核实',
                    evidence='触摸后的首帧不等同于窗口首绘帧，不能仅凭触摸事件判定无感')
    return dict(status='undetermined', code='visibility_unverified',
                conclusion='体验影响待核实',
                evidence='缺少窗口可见性、动画或实际内容更新证据')
