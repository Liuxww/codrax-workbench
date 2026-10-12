"""Bind causal witnesses to existing chart events, without inventing spans."""


def marker_events(window, markers, *, origin_ns, label, rank):
    events = []
    for marker in markers:
        for track in window.get('tracks') or []:
            if track.get('kind') != 'slice' or str(track.get('thread_key')) != str(marker['thread_id']):
                continue
            for event in track.get('events') or []:
                start = origin_ns + float(event.get('start_ms') or 0)*1e6
                end = origin_ns + float(event.get('end_ms') or 0)*1e6
                if (event.get('id') is not None and event.get('name') == marker['name']
                        and start < marker['end_ns'] and end > marker['start_ns']):
                    mark = dict(id=event['id'], label=label, rank=rank)
                    if mark not in events:
                        events.append(mark)
    return events
