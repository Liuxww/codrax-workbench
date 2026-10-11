"""Observed AOSP draw completion, never a substitute presentation claim."""
import re
from .trace_markers import is_non_stack_marker
from .aosp_frame_identity import frame_id


def owned_render_threads(row, facts):
    main = row.get('thread_id', row.get('process_id'))
    pids = facts.get('thread_process_ids') or {}
    names = facts.get('thread_names') or {}
    pid = row.get('application_process_id')
    if pid is None:
        pid = pids.get(main, pids.get(str(main)))
    render = set(row.get('render_thread_ids') or [])
    if pid is not None:
        render.update(t for t, name in names.items() if str(name) == 'RenderThread'
                      and pids.get(t, pids.get(str(t))) == pid)
        render = {t for t in render if pids.get(t, pids.get(str(t), pid)) == pid}
        render.update(s['thread_id'] for s in facts.get('slices') or []
                      if frame_id(s.get('name'),render=True) is not None and
                      pids.get(s['thread_id'],pids.get(str(s['thread_id'])))==pid)
    return render


def linked_render_draws(row, facts, anchor, upper):
    """Numbered doFrame -> numbered DrawFrame; no nearest-time substitution."""
    main=row.get('thread_id',row.get('process_id'))
    render=owned_render_threads(row,facts)
    main_frames=[s for s in facts.get('slices') or []
                 if str(s['thread_id'])==str(main) and not s.get('incomplete') and
                 anchor<=s['start_us']<upper and frame_id(s.get('name')) is not None]
    return [s for s in facts.get('slices') or [] if s['thread_id'] in render and
            frame_id(s.get('name'),render=True) is not None and
            len([m for m in main_frames if frame_id(m['name'])==frame_id(s['name'],render=True)
                 and m['start_us']<=s['start_us']])==1 and not s.get('incomplete') and
            not is_non_stack_marker(s) and anchor<=s['start_us']<s['end_us']<=upper]


def first_completed_draw(row, facts, anchor, upper):
    main = row.get('thread_id', row.get('process_id'))
    pids = facts.get('thread_process_ids') or {}
    pid = row.get('application_process_id')
    if pid is None:pid = pids.get(main, pids.get(str(main)))
    render = owned_render_threads(row, facts)
    linked_draws=linked_render_draws(row,facts,anchor,upper)
    candidates = []
    for s in facts.get('slices') or []:
        if (s.get('incomplete') or is_non_stack_marker(s) or
                not anchor <= s['start_us'] < s['end_us'] <= upper):
            continue
        name = str(s['name']).strip()
        if s['thread_id'] in render and s in linked_draws:
            candidates.append((0, s))
        elif s['thread_id'] == main and re.match(r'^(?:H:)?(?:draw|performDraw)(?:\b|#)', name):
            candidates.append((1, s))
    # RenderThread completion covers GPU command recording after UI drawing.
    # doFrame/measure/layout alone do not prove that the application drew.
    if not candidates:
        return None
    rank = min(r for r, _ in candidates)
    selected = min((s for r, s in candidates if r == rank),
                   key=lambda s: (s['start_us'], -s['end_us'], str(s.get('id'))))
    return dict(event_id=selected.get('id'), thread_id=selected['thread_id'],
                process_id=pid, start_us=selected['start_us'], end_us=selected['end_us'],
                name=selected['name'], timestamp_source='AOSP_draw_end_presentation_not_observed')
