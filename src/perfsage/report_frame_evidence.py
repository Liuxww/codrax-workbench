"""Bound the evidence embedded in an offline frame card."""
from collections import defaultdict
from math import fsum, isfinite


_BUILD = 'harmony_custom_build'
_BUILD_CPU = 'oh_ui_build_execution'


def merge_component_build(causes, window, key_evidence):
    build = next((row for row in causes if row.get('root_cause_id') == _BUILD), None)
    cpu = next((row for row in causes if row.get('root_cause_id') == _BUILD_CPU), None)
    if not build or not cpu or not window:
        return causes, window
    measured = build.get('impact_duration_ns')
    if not isinstance(measured, int) or measured <= 0 or measured != cpu.get('impact_duration_ns'):
        return causes, window
    first = causes.index(build)
    second = causes.index(cpu)
    if first >= second:
        return causes, window
    build_rank, cpu_rank = build.get('rank', first + 1), cpu.get('rank', second + 1)
    if build_rank == cpu_rank or any(
        isinstance(row, dict) and (row.get('rank') == cpu_rank or row.get('root_cause_id') == _BUILD_CPU)
        for row in key_evidence
    ):
        return causes, window
    if any(row.get('rank') == cpu_rank for field in ('evidence_relation_marks', 'supply_bands')
           for row in window.get(field, ())):
        return causes, window
    if any(row.get('rank') == cpu_rank and row.get('ranges') for row in window.get('evidence_causes', ())):
        return causes, window

    def binding(mark):
        return (mark.get('source_id'), mark.get('thread_id'), mark.get('refkind'), mark.get('id'),
                tuple((span['start_ms'], span['end_ms']) for span in mark.get('ranges', ())))

    marks = window.get('evidence_events', ())
    primary = {binding(mark) for mark in marks if mark.get('rank') == build_rank}
    secondary = {binding(mark) for mark in marks if mark.get('rank') == cpu_rank}
    if not secondary or not secondary <= primary:
        return causes, window
    def display_rank(rank):
        return rank - 1 if isinstance(rank, int) and rank > cpu_rank else rank

    projected = dict(window)
    for field in ('evidence_events', 'evidence_causes', 'evidence_relation_marks', 'supply_bands', 'selection_events'):
        if field in window:
            projected[field] = [dict(row, rank=display_rank(row['rank'])) if 'rank' in row else row
                                for row in window[field] if row.get('rank') != cpu_rank]
    return ([dict(row, report_rank=display_rank(row.get('rank', index + 1)))
             for index, row in enumerate(causes) if index != second], projected)


def _select_io_relations(window, io_causes):
    io_decisions = {cause['native_decision_id']: rank for rank, cause in io_causes.items()
                    if cause.get('native_decision_id')}
    ranks_by_id = defaultdict(set)
    for mark in window.get('evidence_relation_marks', ()):
        ranks_by_id[mark['id']].add(mark.get('rank', 1))
    candidates = defaultdict(list)
    selected = set()
    for edge in window.get('relations', ()):
        ranks = ranks_by_id[edge['id']] | {io_decisions.get(identity)
                                        for identity in edge.get('root_decision_ids', ())}
        if edge['kind'] == 'wakeup' and ranks and ranks <= io_causes.keys():
            for rank in ranks:
                candidates[rank].append(edge)
        else:
            selected.add(edge['id'])
    main = str(window.get('main_thread_key'))
    for rank, edges in candidates.items():
        blocker = str(io_causes[rank]['sleep_detail']['blocker_thread_id'])
        pairs = set()
        for edge in sorted(edges, key=lambda row: (
            bool(row.get('source_event_id') and row.get('target_event_id')),
            str(row['target_thread']) == main, str(row['source_thread']) == blocker,
            row['target_ms'],
        ), reverse=True):
            pair = (edge['source_thread'], edge['target_thread'])
            if pair not in pairs:
                selected.add(edge['id'])
                pairs.add(pair)
                if len(pairs) == 3:
                    break
    return selected


def _nearby_ranges(spans, max_gap):
    group = []
    right = 0
    for span in sorted(spans):
        start, end, _, _ = span
        if group and start - right > max_gap:
            yield group
            group = []
        right = max(end, right) if group else end
        group.append(span)
    if group:
        yield group


def compact_dense_marks(window):
    """Fold nearby outlines while keeping source, thread, cause and coverage."""
    if (not window or window.get('context_kind') == 'requested_window_raw_facts'
            or window.get('source_kind') == 'startup_trace_facts'
            or window.get('preview_profile') == 'startup_support_evidence/1'):
        return window
    marks = window.get('evidence_events') or ()
    duration = window.get('duration_ms')
    if not marks or not isinstance(duration, (int, float)) or not isfinite(duration) or duration <= 0:
        return window
    event_ids = {mark['id'] for mark in marks if 'id' in mark and 'events' not in mark}
    if not event_ids:
        return window
    tracks = window.get('tracks') or ()
    bindings = defaultdict(list)
    for index, track in enumerate(tracks):
        for event in track.get('events', ()):
            if event.get('id') in event_ids:
                scope = (event.get('source_id', track.get('source_id', window.get('source_id'))),
                         event.get('thread_id', track.get('thread_id', track.get('thread_key'))),
                         event.get('refkind', track.get('refkind')))
                bindings[event['id']].append((index, event, scope))
    buckets = defaultdict(list)
    positions = {}
    for index, mark in enumerate(marks):
        if ('id' not in mark or 'events' in mark or not isinstance(mark.get('rank'), int)
                or mark['rank'] < 1 or not isinstance(mark.get('label'), str)):
            continue
        declared = (mark.get('source_id', window.get('source_id')), mark.get('thread_id'), mark.get('refkind'))
        matches = [(track_index, event, scope) for track_index, event, scope in bindings[mark['id']]
                   if all(value is None or str(value) == str(bound) for value, bound in zip(declared, scope))]
        if len(matches) != 1:
            continue
        track_index, event, scope = matches[0]
        if (tracks[track_index].get('kind') not in ('state', 'slice')
                or event.get('marker_type') in ('S', 'F', 'C') or event.get('ph') in ('S', 'F', 'C')
                or event.get('kind') in ('counter', 'async') or event.get('async_marker')):
            continue
        spans = [(max(0, event['start_ms'], span['start_ms']), min(duration, event['end_ms'], span['end_ms']))
                 for span in mark.get('ranges') or (event,)]
        if any(start >= end for start, end in spans):
            continue
        positions[index] = spans
        buckets[track_index, scope, mark['rank'], mark['label']].extend(
            (start, end, index, position) for position, (start, end) in enumerate(spans))

    groups_by_track = defaultdict(list)
    merged_positions = defaultdict(set)
    # The timeline is 920px wide and an individual numbered badge needs about 14px.
    max_gap = duration * 14 / 920
    for (track_index, _, rank, label), spans in buckets.items():
        ranges = []
        for group in _nearby_ranges(spans, max_gap):
            if len(group) < 2:
                continue
            left = right = group[0][0]
            covered = []
            for start, end, index, position in group:
                covered.append(max(0, end - max(right, start)))
                right = max(end, right)
                merged_positions[index].add(position)
            packed = [left, right, round(fsum(covered), 6), len(group)]
            if tracks[track_index]['kind'] == 'slice':
                packed.append([[marks[index]['id'], start, end] for start, end, index, _ in group])
            ranges.append(packed)
        if ranges:
            groups_by_track[track_index].append(dict(rank=rank, label=label, ranges=ranges))
    if not groups_by_track:
        return window
    remaining = []
    for index, mark in enumerate(marks):
        merged = merged_positions.get(index)
        if not merged:
            remaining.append(mark)
        elif len(merged) < len(positions[index]):
            remaining.append(dict(mark, ranges=[dict(start_ms=start, end_ms=end)
                                  for position, (start, end) in enumerate(positions[index]) if position not in merged]))
    return dict(window, evidence_events=remaining, tracks=[
        dict(track, evidence_groups=[*track.get('evidence_groups', ()), *groups_by_track[index]])
        if index in groups_by_track else track for index, track in enumerate(tracks)
    ])


def compact_dependency_io(causes, window):
    """Publish observed anchors and grouped IO ranges for this preview only."""
    if (not window or window.get('io_context_compacted')
            or window.get('context_kind') == 'requested_window_raw_facts'
            or window.get('source_kind') in ('startup_trace_facts', 'fence_window_cohort')):
        return window
    selection = window.get('preview_selection') or {}
    if selection.get('schema') != 'native-preview-selection/1' or not selection.get('authoritative'):
        return window
    io_causes = {row.get('report_rank', row.get('rank', index)): row for index, row in enumerate(causes, 1)
                 if row.get('root_cause_id') == 'io_blocking'
                 and (row.get('sleep_detail') or {}).get('blocker_thread_id') is not None}
    if not io_causes or not window.get('duration_ms') or not window.get('source_id'):
        return window
    selected_ids = _select_io_relations(window, io_causes)
    relations = [edge for edge in window.get('relations', ()) if edge['id'] in selected_ids]
    anchors = defaultdict(set)
    for edge in relations:
        for end in ('source', 'target'):
            anchors[str(edge[end + '_thread'])].add(edge.get(end + '_event_id'))
    fixed = set(map(str, selection.get('fixed_thread_ids', ())))
    causal = set(map(str, selection.get('causal_thread_ids', ())))
    # These threads carry independently displayed facts that need their state context.
    protected = fixed | {str(row.get('thread_id')) for field in
                        ('frame_links', 'supply_bands', 'selection_events') for row in window.get(field, ())}
    protected |= {str(row.get('thread_id')) for cause in window.get('evidence_causes', ())
                  for row in cause.get('ranges', ())}
    marks = window.get('evidence_events', ())
    marked_ids = {mark.get('id') for mark in marks}
    tracks = []
    changed = len(relations) != len(window.get('relations', ()))
    for track in window.get('tracks', ()):
        thread = str(track.get('thread_id', track.get('thread_key')))
        if track.get('kind') != 'state' or thread not in causal or thread in protected or None in anchors[thread]:
            tracks.append(track)
            continue
        retain_ids = anchors[thread] | marked_ids
        retained = [event for event in track.get('events', ()) if event['id'] in retain_ids]
        if len(retained) != len(track.get('events', ())):
            changed = True
            if track.get('evidence_groups') or retained:
                compact = {key: value for key, value in track.items()
                           if key not in ('omitted_state_ranges', 'omitted_state_count', 'omitted_state_ns')}
                tracks.append(dict(compact, events=retained))
        else:
            tracks.append(track)
    if not changed:
        return window
    kept_threads = {str(track.get('thread_id', track.get('thread_key'))) for track in tracks}
    return dict(
        window, io_context_compacted=True, tracks=tracks, relations=relations,
        event_count=sum(len(track['events']) for track in tracks),
        evidence_relations=[identity for identity in window.get('evidence_relations', ()) if identity in selected_ids],
        evidence_relation_marks=[mark for mark in window.get('evidence_relation_marks', ()) if mark['id'] in selected_ids],
        preview_selection=dict(selection, relation_ids=[identity for identity in selection['relation_ids']
                                                     if identity in selected_ids],
                               causal_thread_ids=[tid for tid in selection['causal_thread_ids']
                                                  if str(tid) in kept_threads]),
    )
