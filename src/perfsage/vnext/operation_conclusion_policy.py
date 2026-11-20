"""Choose the operation findings shown in the report from structured evidence."""
from collections import defaultdict
from dataclasses import dataclass, field, replace
from html import escape


@dataclass(frozen=True)
class Candidate:
    source: str
    target_count: int
    baseline_count: int | None
    delta_ns: int | None
    html: str
    role: str = ''
    frames: frozenset[str] = frozenset()
    metric: str = ''
    windows: dict = field(default_factory=dict)
    impact_by_frame: dict = field(default_factory=dict)
    class_bounds: dict = field(default_factory=dict)
    label: str = ''
    example: str = ''
    table: tuple[str, str, str, str] | None = None


def select_conclusions(candidates):
    """Return ordered conclusions and evidence still available in the drawer."""
    top, details, art_locks = [], [], []
    slices = sorted((item for item in candidates if item.role == 'slice'),
                    key=lambda item: (-item.target_count, -item.delta_ns))
    selected_slices = []
    contained_slices = defaultdict(list)
    for item in slices:
        parent = next((other for other in selected_slices if item.metric == other.metric
                       and item.frames and item.windows.keys() == item.frames
                       and item.frames <= other.windows.keys() and all(
                           other.windows[frame][0] <= start < end <= other.windows[frame][1]
                           and delta < other.windows[frame][2]
                           and (start, end) != other.windows[frame][:2]
                           for frame, (start, end, delta) in item.windows.items())), None)
        if parent is None:
            selected_slices.append(item)
        else:
            details.append(item)
            contained_slices[id(parent)].append(item)
    detailed_slices = {id(item) for item in details}
    concrete_gaps = [item for item in candidates if item.role == 'callback_gap']
    stronger_timing = {}
    for item in (*(item for item in selected_slices if item.metric == 'running_ns'), *concrete_gaps):
        for frame, duration in item.impact_by_frame.items():
            stronger_timing[frame] = max(stronger_timing.get(frame, 0), duration)
    for item in candidates:
        if item.role == 'lock' and item.baseline_count is not None and (
                item.target_count <= item.baseline_count and item.delta_ns <= 0):
            details.append(item)
        elif item.role == 'lock' and item.metric == 'art_runtime_lock':
            art_locks.append(item)
        elif id(item) in detailed_slices:
            continue
        elif item.role == 'render_wait' and all(
                duration < stronger_timing.get(frame, 0) for frame, duration in item.impact_by_frame.items()):
            details.append(item)
        elif item.role == 'class_work' and all(
                (lower if item.target_count == 1 else upper) < baseline_gap
                for lower, upper, baseline_gap in item.class_bounds.values()):
            details.append(item)
        else:
            if children := contained_slices.get(id(item)):
                notes = ''.join(f'其中 {child.target_count} 帧的 <code>{escape(child.label)}</code> '
                                '切片也有同类时间增量。' for child in children)
                item = replace(item, html=item.html.removesuffix('</li>')+notes+'</li>')
            top.append(item)

    art_frames = frozenset().union(*(item.frames for item in art_locks))
    saved_art = [item for item in top if item.role == 'saved_art_lock' and item.frames
                 and item.frames <= art_frames]
    if len(art_locks) > 1 or saved_art:
        for item in saved_art:
            top.remove(item)
        details.extend((*art_locks, *saved_art))
        examples = ''.join(item.example for item in
                           sorted(art_locks, key=lambda item: -item.target_count))
        top.append(Candidate('root-increase', len(art_frames), None, None,
                             '<li data-conclusion-kind="root-increase"><strong>ART 运行时锁竞争</strong>，'
                             f'涉及 {len(art_frames)} 个目标丢帧样本。{examples}</li>',
                             table=('ART 运行时锁竞争', f'{len(art_frames)} 帧', '按锁类型查看', '—')))
    else:
        top.extend(art_locks)

    represented = {item.source for item in top if item.role != 'status'}
    if 'unresolved' in represented:
        details.extend(item for item in top if item.role == 'status' and item.source == 'unresolved')
    top = [item for item in top if item.role != 'status' or item.source not in represented]
    top.sort(key=lambda item: (item.role == 'status',
                               item.baseline_count-item.target_count if item.baseline_count is not None else float('inf'),
                               item.baseline_count if item.baseline_count is not None else float('inf'),
                               -item.target_count if item.baseline_count is None else 0,
                               -item.delta_ns if item.delta_ns is not None else float('inf')))
    return top, details
