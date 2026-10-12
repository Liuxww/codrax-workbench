"""Conservative, evidence-backed estimate of *visible* impact.

This is deliberately separate from frame duration and root-cause inference:
neither a slow doFrame nor a PresentFence gap proves that an application
animation visibly stalled.  Unknown is the default, not "no impact".
"""
import re


_FIRST_DRAW = re.compile(r'(?<![\w])(?:FIRST_DRAW_FRAME|first[ _-]?draw[ _-]?frame)(?![\w])', re.I)
_PREDICTION_ERROR = re.compile(r'(?<![\w])PredictionError(?![\w])', re.I)
_TOUCH = re.compile(r'(?<![\w])ACTION_(?:DOWN|UP|MOVE)(?![\w])', re.I)
_DOWN = re.compile(r'(?<![\w])ACTION_DOWN(?![\w])', re.I)
_MOVE = re.compile(r'(?<![\w])ACTION_MOVE(?![\w])', re.I)
_UP = re.compile(r'(?<![\w])ACTION_UP(?![\w])', re.I)
_EVENT_END = re.compile(r'(?<![\w])(?:ACTION_UP|Activity(?:Start|Resume|Pause|Stop))(?![\w])', re.I)
_FRAME_START = re.compile(r'^\s*(?:Choreographer[#.]doFrame\s+\d+|(?:H:)?OnVsyncEvent(?:\s|$))', re.I)
CLICK_FIRST_FRAME_CONCLUSION='点击首帧（ACTION_DOWN 后初始滑动）'


def normalize_experience(experience):
    """Unify the earlier cohort and selected-frame labels, including saved runs."""
    if experience.get('code')=='first_frame_after_operation':
        return {}  # Removed context rule must not return through saved results.
    if experience.get('code') in ('initial_touch_moves','click_first_frame'):
        return dict(experience,code='click_first_frame',status='contextual',
                    conclusion=CLICK_FIRST_FRAME_CONCLUSION,
                    evidence=experience.get('evidence') or experience.get('conclusion') or '')
    return experience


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


def _first_frame_after_event(raw,frames):
    """Identify a concrete same-thread Trace event, not a supplied operation."""
    frames=[frame for frame in frames or [] if frame.get('start_ns') is not None
            and frame.get('thread_id') is not None]
    if not frames:return None
    frame=min(frames,key=lambda item:int(item['start_ns']))
    start=int(frame['start_ns'])
    spans=(raw.get('functions') or {}).get(str(frame['thread_id']),[])
    markers=[item for item in spans if _EVENT_END.search(item.get('name') or '') and
             0<=start-int(item['end_ns'])<=500_000_000]
    if not markers:return None
    marker=max(markers,key=lambda item:int(item['end_ns']))
    if any(_FRAME_START.search(item.get('name') or '') and
           int(marker['end_ns'])<int(item['start_ns'])<start for item in spans):
        return None
    return marker


def _initial_touch_moves(raw, start_ns, end_ns, thread_ids):
    """Recognize only the first few moves immediately following a traced down."""
    if not thread_ids:return None
    for tid in thread_ids:
        spans=sorted((span for span in (raw.get('functions') or {}).get(tid,[])
                      if start_ns-200_000_000<=int(span['start_ns'])<end_ns),
                     key=lambda span:int(span['start_ns']))
        downs=[span for span in spans if _DOWN.search(span.get('name') or '') and
               int(span['start_ns'])<=start_ns]
        if not downs:continue
        down=max(downs,key=lambda span:int(span['start_ns']))
        events=[span for span in spans if int(span['start_ns'])>=int(down['start_ns'])]
        moves=[span for span in events if _MOVE.search(span.get('name') or '')]
        if (1<=len(moves)<=3 and not any(_UP.search(span.get('name') or '') for span in events)
                and int(moves[0]['start_ns'])-int(down['start_ns'])<=200_000_000):
            return len(moves)
    return None


def classify_experience(raw, start_ns, end_ns, *, frames, operation_name=None):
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
    event=_first_frame_after_event(raw,frames)
    if event:
        name=_EVENT_END.search(event['name']).group(0)
        kind='点击事件' if name.upper()=='ACTION_UP' else '生命周期'
        return dict(status='contextual',code='first_frame_after_event',
                    conclusion='%s%s后的第一帧' % (name,kind),
                    evidence='同一主线程在 %s 后的第一帧；不能据此排除响应延迟' % event['name'])
    initial_moves=_initial_touch_moves(raw,start_ns,end_ns,frame_thread_ids)
    if initial_moves:
        return dict(status='contextual',code='click_first_frame',
            conclusion=CLICK_FIRST_FRAME_CONCLUSION,
            evidence='同一应用帧线程观察到 ACTION_DOWN 后前%d次 ACTION_MOVE，未见 ACTION_UP；'
                     '按触摸初始阶段口径归类，不代表已排除响应延迟' % initial_moves)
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
