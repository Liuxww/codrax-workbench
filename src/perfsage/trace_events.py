"""Interaction and Activity lifecycle anchors from explicit app-thread spans."""
import re


_TOUCH_ACTION = re.compile(r'(?i)\bACTION_(DOWN|MOVE|UP|CANCEL)\b')
_LIFECYCLE = re.compile(r'(?i)^Activity(Start|Resume|Pause|Pasue|Stop)$')
_BIND_APPLICATION = re.compile(r'(?i)^bindApplication$')
_PUBLISH_MOTION = re.compile(r'(?i)^publishMotionEvent\(inputChannel=(?P<channel>.*?),\s*action=(?P<action>\d+)\)')


def relevant_marker_name(name):
    """Predicate used by the compact-index discovery path."""
    name = str(name or '').strip()
    return bool(_LIFECYCLE.match(name) or _BIND_APPLICATION.match(name) or
                _TOUCH_ACTION.search(name) or _PUBLISH_MOTION.match(name))


def extract(raw, thread_ids, *, app_name=None):
    """Return app-owned anchors; system input needs an explicit window match."""
    names = raw.get('thread_names') or {}
    output = []
    for thread_id in sorted({int(value) for value in thread_ids}):
        thread_name = str(names.get(str(thread_id)) or '').strip()
        if not thread_name:
            continue
        spans = sorted((row for row in (raw.get('functions') or {}).get(str(thread_id), ())
                        if row.get('start_ns') is not None),
                       key=lambda row: (int(row['start_ns']), int(row.get('end_ns') or row['start_ns'])))
        gesture = None
        seen_lifecycle = set()
        for row in spans:
            name = str(row.get('name') or '').strip()
            timestamp_us = int(row['start_ns']) / 1000
            lifecycle = _LIFECYCLE.match(name)
            if lifecycle or _BIND_APPLICATION.match(name):
                kind = lifecycle.group(1).lower() if lifecycle else 'bind'
                if kind == 'pasue':kind = 'pause'
                identity = (kind, timestamp_us)
                if identity not in seen_lifecycle:
                    seen_lifecycle.add(identity)
                    output.append(dict(event_type=kind, event_start_time_us=timestamp_us,
                                       thread_name=thread_name, thread_id=thread_id,
                                       evidence='trace_explicit_lifecycle_marker'))
                continue
            action = _TOUCH_ACTION.search(name)
            if not action:
                continue
            kind = action.group(1).upper()
            if kind == 'DOWN':
                gesture = dict(start_us=timestamp_us, moves=0)
            elif kind == 'MOVE' and gesture is not None:
                gesture['moves'] += 1
            elif kind == 'CANCEL':
                gesture = None
            elif kind == 'UP':
                if gesture is None:
                    continue
                output.append(dict(event_type='swipe' if gesture['moves'] else 'click',
                    event_start_time_us=timestamp_us,
                    thread_name=thread_name, thread_id=thread_id,
                    evidence='trace_paired_touch_actions',
                    gesture_start_time_us=gesture['start_us']))
                gesture = None
    # InputDispatcher emits numeric MotionEvent actions on system_server, not
    # on the application thread. The same physical event can also appear on
    # PointerEventDispatcher0; only the channel naming the selected app is used.
    # MOVE without coordinates is not proof of a swipe (a tap can jitter).
    if app_name:
        app_token=str(app_name).strip().lower()
        numeric=[]
        for thread_id,spans in (raw.get('functions') or {}).items():
            if 'InputDispatcher' not in str(names.get(str(thread_id)) or ''):
                continue
            for row in spans:
                match=_PUBLISH_MOTION.match(str(row.get('name') or '').strip())
                if not match or app_token not in match.group('channel').lower():
                    continue
                numeric.append((int(row['start_ns'])/1000,int(thread_id),
                                match.group('channel'),int(match.group('action'))))
        active={}
        for stamp,thread_id,channel,action in sorted(numeric):
            key=(thread_id,channel)
            if action==0:active[key]=(stamp,0)
            elif action==2 and key in active:
                start,moves=active[key];active[key]=(start,moves+1)
            elif action in (1,3):
                previous=active.pop(key,None)
                if action!=1 or previous is None:continue
                start,moves=previous
                output.append(dict(event_type='gesture' if moves else 'click',
                    event_start_time_us=stamp,gesture_start_time_us=start,
                    thread_name=app_name,thread_id=thread_id,
                    evidence='trace_input_dispatcher_numeric_motion',move_event_count=moves))
    # A device may record both app-thread ACTION_* and InputDispatcher spans.
    # A single physical UP is one anchor, not two independently numbered taps.
    deduped=[]
    for row in sorted(output,key=lambda item:(item['event_start_time_us'],
                             item['evidence']=='trace_input_dispatcher_numeric_motion')):
        if row['event_type'] in {'click','swipe','gesture'} and any(
                prior['event_type'] in {'click','swipe','gesture'} and
                abs(prior['event_start_time_us']-row['event_start_time_us'])<=1
                for prior in deduped[-4:]):
            continue
        deduped.append(row)
    return sorted(deduped, key=lambda row: (row['event_start_time_us'], row['thread_id'], row['event_type']))
