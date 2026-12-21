"""Small per-frame display summaries of measurements already persisted by the core."""
from collections import defaultdict


def _without_related_files(ledger):
    """Remove superseded IO associations from old report cards, keeping measured wait objects."""
    def wait(row):
        return {key: value for key, value in row.items() if key not in ('overlapping_files', 'scope_files')}

    result = dict(ledger)
    if ledger.get('io_details'):
        result['io_details'] = [wait(row) for row in ledger['io_details']]
    if ledger.get('io_changes'):
        result['io_changes'] = [dict(row, target=wait(row['target']), baseline=wait(row['baseline']))
                                for row in ledger['io_changes']]
    if ledger.get('wait_rows'):
        obsolete = ('io_details', 'target_io_details', 'baseline_io_details')
        result['wait_rows'] = {
            group: [{k: v for k, v in row.items() if k not in obsolete} if any(k in row for k in obsolete) else row
                    for row in rows] for group, rows in ledger['wait_rows'].items()}
    return result


def display_ledger(ledger):
    """Project scheduler events after native pair comparison, including old saved cards."""
    if 'scheduler' not in ledger:
        return ledger
    result = dict(ledger)
    names, peers = {}, {}
    ready = []
    for row in result.pop('scheduler'):
        tid = row['thread_id']
        names.setdefault(str(tid), row.get('thread_name'))
        if 'start_us' in row and 'end_us' in row:
            parts = row.get('parts_us') or {}
            if row.get('parts_intervals_us'):
                ready.extend([row['entry'], part, tid, start, end]
                             for part, start, end in row['parts_intervals_us'])
            elif len(parts) <= 1:
                ready.append([row['entry'], next(iter(parts), row.get('reason')), tid,
                              row['start_us'], row['end_us']])
        if not (row.get('parts_us') or {}).get('cpu_competition'):
            continue
        for peer in row.get('cpu_occupants', ()):
            # First occurrence breaks ties in the report's stable top-three sort.
            key = row['entry'], tid, peer['thread_id']
            if key not in peers:
                peers[key] = dict(entry=row['entry'], waiter_tid=tid, thread_id=peer['thread_id'],
                                  thread_name=peer.get('thread_name'), overlap_us=0)
            peers[key]['overlap_us'] += peer['overlap_us']
    if names:
        result['scheduler_names'] = names
    if ready:
        result['ready_ranges_us'] = ready
    if peers:
        result['competition_peers'] = list(peers.values())
    return result


def _nearby_events(context, start, end):
    if not isinstance(start, int) or not isinstance(end, int) or end <= start:
        return []
    before, after = {}, {}
    for row in context.get('events') or ():
        kind, name = row.get('kind'), row.get('name')
        left, right = row.get('start_ns'), row.get('end_ns')
        if (kind not in ('touch', 'lifecycle', 'prediction') or not isinstance(name, str) or
                not isinstance(left, int) or not isinstance(right, int) or right < left):
            continue
        if right <= start:
            side, offset, group = 'before', start - right, before
        elif left >= end:
            side, offset, group = 'after', left - end, after
        else:
            continue
        label = name if len(name) <= 120 else name[:119] + '…'
        key = (kind, label)
        if key not in group or offset < group[key]['offset_ns']:
            group[key] = dict(kind=kind, label=label, side=side, offset_ns=offset)
    return [row for group in (before, after)
            for row in sorted(group.values(), key=lambda entry: entry['offset_ns'])[:2]]


def _frequency_row(supply, tid=None, role=None):
    if (supply or {}).get('schema') != 'cpu-frequency-supply/1':
        return None
    observed = defaultdict(set)
    caps = defaultdict(set)
    ipa_caps = defaultdict(set)
    thermal_caps = defaultdict(set)
    for field in ('intervals', 'active_limit_intervals'):
        for row in supply.get(field) or ():
            domain, frequency, ceiling = row.get('domain_id'), row.get('frequency'), row.get('frequency_cap')
            if not isinstance(domain, int) or domain < 0:
                continue
            if field == 'intervals' and isinstance(frequency, int) and frequency > 0:
                observed[domain].add(frequency)
            if isinstance(ceiling, int) and ceiling > 0:
                caps[domain].add(ceiling)
                if row.get('limit_origin') == 'ipa':
                    ipa_caps[domain].add(ceiling)
                elif row.get('limit_origin') == 'thermal':
                    thermal_caps[domain].add(ceiling)
    if not observed and not caps:
        return None
    domains = []
    for domain in sorted(observed.keys() | caps.keys()):
        frequencies = observed[domain]
        limits = sorted(caps[domain])
        domains.append(dict(domain=domain,
                            **(dict(min_khz=min(frequencies), max_khz=max(frequencies)) if frequencies else {}),
                            **(dict(ipa_caps_khz=sorted(ipa_caps[domain])[:4]) if domain in ipa_caps else {}),
                            **(dict(thermal_caps_khz=sorted(thermal_caps[domain])[:4]) if domain in thermal_caps else {}),
                            caps_khz=limits[:4], more_caps=max(0, len(limits) - 4)))
    result = dict(thread_id=tid, role=role, domains=domains[:6], more_domains=max(0, len(domains) - 6))
    if supply.get('limit_context'):
        result['limit_context'] = supply['limit_context']
    running, covered = supply.get('total_running_ns'), supply.get('covered_running_ns')
    if isinstance(running, int) and isinstance(covered, int) and 0 <= covered <= running and running > 0:
        result.update(running_ns=running, covered_running_ns=covered)
    return result


def frame_information(frame, *, finding=None, window=None):
    """Project exact-observation facts without retaining their event arrays in HTML."""
    finding = finding or {}
    saved = frame.get('frame_information') or {}
    context = frame.get('summary_context') or {}
    analysis = frame.get('frame_analysis') or {}
    start, end = finding.get('start_ns'), finding.get('end_ns')
    if start is None or end is None:
        start, end = analysis.get('start_ns'), analysis.get('end_ns')
    if start is None or end is None:
        links = [link for link in (window or {}).get('frame_links') or ()
                 if link.get('thread_id') == context.get('thread_id')
                 and link.get('frame_identity') == frame.get('vsync_id')]
        if len(links) == 1:
            start, end = links[0].get('start_ns'), links[0].get('end_ns')
    events = _nearby_events(context, start, end) or [
        row for row in saved.get('nearby_events', ()) if row['kind'] != 'frame']
    comparison = (finding.get('comparison') or {}).get('investigation') or {}
    attribution = {}
    for key in ('frame_attribution', 'frame_attribution_difference'):
        value = finding.get(key) or frame.get(key) or comparison.get(key)
        if value:
            attribution[key] = _without_related_files(value)
        elif saved.get(key):
            attribution[key] = _without_related_files(saved[key])
    if saved and not finding.get('native_frame_work_facts'):
        return {**{key: value for key, value in saved.items() if key != 'nearby_events'}, **attribution,
                **({'nearby_events': events} if events else {})}
    frequency = []
    seen = set()
    for part in analysis.get('participants') or ():
        tid = part.get('thread_id')
        row = _frequency_row(part.get('frequency_supply'), tid, part.get('thread_role'))
        if row and tid not in seen:
            frequency.append(row)
            seen.add(tid)
    tid = finding.get('thread_id')
    if tid is not None and tid not in seen:
        resources = (finding.get('native_frame_work_facts') or {}).get('resource_context') or {}
        row = _frequency_row(resources.get('frequency_supply'), tid, 'main')
        if row:
            frequency.insert(0, row)
    return {**attribution, **({'nearby_events': events} if events else {}),
            **({'cpu_frequency': frequency[:4]} if frequency else {})}
