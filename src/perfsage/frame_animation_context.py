"""Observed RS scene intervals as soft context, never application-frame owners.

Only parsed S/F intervals are accepted. Scene, bundle and page are semantic;
wall-clock timestamps, cookies and uid values are capture-local identities.
"""
from bisect import bisect_right
from collections import defaultdict
import re


SCENE = re.compile(r'^H:([^,]+),\s*([^,]+),\s*([^,]*),\s*(\d+),\s*(IMPLICIT_ANIMATOR|DISPLAY_ANIMATOR|EXPLICIT_ANIMATOR),\s*uid\S+')


def scene_identity(name):
    match = SCENE.match(str(name or ''))
    if not match:
        return None
    scene, bundle, page, _, animator = match.groups()
    return (scene.strip(), bundle.strip(), page.strip(), animator)


def scene_intervals(raw):
    """Read small scene facts from either hydrated functions or a fact index."""
    rows = [dict(row, owner_tid=int(tid))
            for tid, spans in (raw.get('functions') or {}).items() for row in spans
            if row.get('async_marker') and scene_identity(row.get('name'))]
    if raw.get('_compact_index_path') and not raw.get('_compact_hydrated'):
        from .trace_streamer import open_fact_index
        from .native_trace import CompactTraceIndex
        with open_fact_index(raw, text_index_factory=CompactTraceIndex) as index:
            selected = {r['name_offset'] for r in index.function_catalog() if scene_identity(r['name'])}
            rows.extend(dict(r, name=r['function_name']) for r in index.select_functions(selected)
                        if r.get('async_marker'))
    unique = {}
    for row in rows:
        start, end = int(row['start_ns']), int(row['end_ns'])
        identity = scene_identity(row.get('name'))
        if identity and end > start:
            unique[(identity, start, end)] = dict(identity=identity, start_ns=start,
                end_ns=end, owner_tid=row['owner_tid'], name=row['name'])
    return sorted(unique.values(), key=lambda r:(r['start_ns'], r['end_ns'], r['identity']))


def attach_animation_context(frames, raw):
    """Attach bounded overlap facts; desktop ownership stays explicit.

    Overlapping instances of one signature are ambiguous and not numbered.
    Occurrence ordinal is local to the observed population, not proof that two
    versions launched the same application. Consumers must treat it as soft.
    """
    if not frames:
        return frames
    grouped = defaultdict(list)
    lower = min(f['_vnext_start_ns'] for f in frames)
    upper = max(f['_vnext_end_ns'] for f in frames)
    for interval in scene_intervals(raw):
        if interval['start_ns'] < upper and interval['end_ns'] > lower:
            grouped[interval['identity']].append(interval)
    for identity, intervals in grouped.items():
        starts = [r['start_ns'] for r in intervals]
        ambiguous = any(a['end_ns'] > b['start_ns'] for a,b in zip(intervals, intervals[1:]))
        if ambiguous:
            continue
        for frame in frames:
            # RS is shared: another application's scene must not become this
            # application's context merely because it overlaps in time.
            if identity[1] != 'com.ohos.sceneboard' and identity[1] != frame.get('app_name'):
                continue
            index = bisect_right(starts, frame['_vnext_start_ns']) - 1
            if index < 0:
                continue
            interval = intervals[index]
            start, end = interval['start_ns'], interval['end_ns']
            if not start <= frame['_vnext_start_ns'] < end:
                continue
            context = frame.setdefault('_animation_context', [])
            if len(context) < 8:
                context.append(dict(identity=identity, ordinal=index+1,
                    start_ns=start, end_ns=end, owner_tid=interval['owner_tid'],
                    phase=(frame['_vnext_start_ns']-start)/float(end-start),
                    ownership='desktop' if identity[1]=='com.ohos.sceneboard' else 'scene_bundle',
                    basis='observed_async_scene_interval', semantic_confirmed=False))
    return frames


def animation_similarity(target, baseline):
    """Positive shared context only: absence/new animation is not a veto."""
    left = {(tuple(r['identity']), r['ordinal']):r for r in target.get('_animation_context', ())}
    right = {(tuple(r['identity']), r['ordinal']):r for r in baseline.get('_animation_context', ())}
    shared = left.keys() & right.keys()
    if not shared:
        return None
    return max(max(0., 1.-abs(left[k]['phase']-right[k]['phase'])) for k in shared)
