"""Compact observed behavior context; no scheduler or causal decisions."""
from bisect import bisect_left
from collections import Counter, defaultdict
import re

from .progressive_facts import canonicalize_dynamic_name

COMMON = re.compile(r'^(?:H:)?(?:Choreographer#doFrame|ReceiveVsync|doFrame|inflate|measure|layout|draw|traversal|animation|dispatch|performTraversals|Record View#|ViewRootImpl)', re.I)


def anchor_name(name):
    # Binder object addresses are instances; service class/package are identity.
    name = re.sub(r'token=[^\s}]+', 'token=<instance>', name)
    return canonicalize_dynamic_name(name)['template']


def enrich_frames(frames, functions, *, function_index=None):
    """Attach bounded preceding and in-frame names, retaining observed durations."""
    by_thread = defaultdict(list)
    if function_index is None:
        from .frame_function_index import FrameFunctionIndex
        function_index=FrameFunctionIndex(functions)
    for frame in frames:
        by_thread[int(frame['thread_id'])].append(frame)
    for tid, members in by_thread.items():
        members.sort(key=lambda f:f['_vnext_start_ns'])
        rows,starts,templates,root_counts,_=function_index.thread(tid)
        origin = min(f.get('operation_start_us',f.get('atom_scene_operate_begin_time',f['kernel_time'])) for f in members)
        frame_starts=sorted(f['_vnext_start_ns'] for f in members)
        for frame in members:
            left, right = frame['_vnext_start_ns'], frame['_vnext_end_ns']
            lo, hi = bisect_left(starts, left), bisect_left(starts, right)
            intervals = defaultdict(list)
            for row, name in zip(rows[lo:hi], templates[lo:hi]):
                if row['end_ns'] > row['start_ns'] and row.get('id') != frame['_vnext_row_id']:
                    intervals[name].append((row['start_ns'], min(right, row['end_ns'])))
            behavior = {}
            for name, spans in intervals.items():
                end = -1; total = 0
                for a, b in spans:
                    total += max(0, b-max(a,end)); end = max(end,b)
                behavior[name] = dict(count=len(spans), duration_ms=total/1e6)
            frame['_behavior_profile'] = behavior
            # Three preceding frames at most, and no distant one-second marker.
            index = bisect_left(frame_starts, left)
            # Until three preceding frames exist, retain the initial gap's
            # business markers as well. An inserted short frame must not hide
            # the event immediately preceding the first captured frame.
            nearby = frame_starts[index-3] if index>=3 else left-200_000_000
            begin = bisect_left(starts, max(left-200_000_000, nearby))
            anchors = []
            evidence = []
            gaps = {}
            for row, name in zip(rows[begin:hi], templates[begin:hi]):
                if name and row.get('id') != frame['_vnext_row_id']:
                    anchors.append((name, (left-row['start_ns'])/1000))
                    gaps[name]=max(0,bisect_left(frame_starts,left)-bisect_left(frame_starts,row['end_ns']))
                    owner=bisect_left(frame_starts,row['start_ns']+1)-1
                    evidence.append(dict(name=name,start_ns=row['start_ns'],end_ns=row['end_ns'],
                        relation='in_frame' if row['start_ns']>=left else 'preceding',
                        frame_start_ns=frame_starts[owner] if owner>=0 and row['start_ns'] < members[owner]['_vnext_end_ns'] else None))
            # Keep the closest observed occurrence per name, not every call.
            nearest = {}
            for item, proof in zip(anchors, evidence):
                if item[0] not in nearest or abs(item[1]) < abs(nearest[item[0]][0][1]):
                    nearest[item[0]] = (item, proof)
            frame['_behavior_anchors'] = tuple(pair[0] for pair in nearest.values())
            frame['_behavior_anchor_evidence'] = [pair[1] for pair in nearest.values()]
            frame['_behavior_anchor_gaps'] = {name:max(0,index-bisect_left(frame_starts,pair[1]['end_ns'])) for name,pair in nearest.items()}
            # Event context is independent of the three-frame drawing context.
            # Only uniquely observed root events can act as inferred time anchors.
            event_begin=bisect_left(starts,left-200_000_000)
            frame['_event_anchors']=tuple((name,(left-row['start_ns'])/1000)
                for row,name in zip(rows[event_begin:lo],templates[event_begin:lo])
                if row.get('parent_id') is None and root_counts[name]==1)
            frame['_operation_offset_us'] = frame['kernel_time']-origin
    return frames


def compare_behavior(target, baseline, threshold_ms=33.3):
    """Population findings, not paired deltas or unproven layout causality."""
    populations = []
    for frames in (target, baseline):
        result = defaultdict(list)
        for frame in frames:
            for name, value in frame.get('_behavior_profile', {}).items():
                if value['duration_ms'] >= 1 and value['duration_ms'] >= frame['function_cost']*.1:
                    result[name].append((frame, value))
        populations.append(result)
    findings = []
    for name, rows in populations[0].items():
        if COMMON.match(name): continue
        other = populations[1].get(name, [])
        risky = [(f,v) for f,v in rows if f['function_cost'] >= threshold_ms*.8]
        base_risky = [(f,v) for f,v in other if f['function_cost'] >= threshold_ms*.8]
        if len(risky) < 2 or len(risky) <= len(base_risky): continue
        findings.append(dict(name=name, title=name+' 涉及的高风险绘制帧增加',
            target_frame_count=len(rows), baseline_frame_count=len(other),
            target_risk_count=len(risky), baseline_risk_count=len(base_risky),
            target_frames=[dict(frame=f['function_name'],duration_ms=f['function_cost'],
                behavior_ms=v['duration_ms'],calls=v['count']) for f,v in risky],
            causal_claim=False, basis='observed_behavior_frame_population'))
    return sorted(findings, key=lambda r:(-r['target_risk_count']+r['baseline_risk_count'],r['name']))[:10]
