"""Explicit event identity facts and cross-version correspondence, not names.

Provider identities must identify the component/page/action being tested.
Unknown or conflicting identities are never upgraded from timestamp proximity.
"""
from collections import Counter, defaultdict


def attach_semantic_events(frames, events):
    if not frames:
        return frames
    ordered = sorted(events, key=lambda e:e['timestamp'])
    duplicates = Counter(e['timestamp'] for e in ordered)
    counts = Counter()
    observed = []
    for event in ordered:
        meaning = str(event.get('semantic_identity') or '').strip()
        kind = str(event.get('type') or event.get('status') or '')
        if not meaning or duplicates[event['timestamp']] != 1:
            continue
        key = (kind, meaning)
        counts[key] += 1
        observed.append(dict(identity=key+(counts[key],), timestamp_us=event['timestamp']))
    ordered_frames = sorted(frames,key=lambda f:f['kernel_time'])
    active = {}; cursor = 0
    for frame in ordered_frames:
        while cursor < len(observed) and observed[cursor]['timestamp_us'] <= frame['kernel_time']:
            event = observed[cursor]
            active[event['identity'][:2]] = event
            cursor += 1
        origin = frame['kernel_time']-frame.get('_operation_offset_us',0)
        frame['_semantic_events'] = tuple(dict(identity=e['identity'],
            offset_us=e['timestamp_us']-origin) for e in
            sorted(active.values(),key=lambda e:e['timestamp_us'])[-16:])
    return frames


def paired_semantic_events(target, baseline):
    catalogs=[]
    for frames in (target,baseline):
        catalog=defaultdict(set)
        for frame in frames:
            for event in frame.get('_semantic_events',()):
                catalog[tuple(event['identity'])].add(round(event['offset_us']))
        catalogs.append({key:next(iter(times)) for key,times in catalog.items() if len(times)==1})
    return [dict(name='semantic:'+str(key), target_us=catalogs[0][key],baseline_us=catalogs[1][key],
        basis='paired_explicit_event',event_kind='input' if key[0] in ('click','swipe','gesture') else 'lifecycle' if key[0] in ('resume','start','bind','pause','stop') else key[0],
        event_identity=[key[0],key[2]],semantic_identity=key[1],semantic_confirmed=True,weight=100.)
        for key in sorted(catalogs[0].keys() & catalogs[1].keys())]


def semantic_compatible(target, baseline):
    """A proven conflicting latest event cannot be rescued by similar work."""
    def latest(frame):
        result={}
        for event in sorted(frame.get('_semantic_events',()),key=lambda e:e['offset_us']):
            key=tuple(event['identity'])
            result[key[0]]=key
        return result
    left,right=latest(target),latest(baseline)
    return all(left[k]==right[k] for k in left.keys() & right.keys())
