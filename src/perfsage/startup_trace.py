"""Small, local ftrace fact reader for startup analysis (no LLM, no inference).

Supports synchronous atrace B/E and sched_switch. Other event families are not
invented as calls or dependencies. Times in the exported facts are microseconds.
"""
import re
from collections import defaultdict

PARSER_VERSION = 'startup-ftrace-3'
LINE = re.compile(r'^\s*(?P<comm>.+)-(?P<tid>\d+)\s+(?:\([^)]*\)\s+)?\[(?P<cpu>\d+)\].*?\s(?P<time>\d+\.\d+):\s+(?P<event>[\w_]+):\s*(?P<body>.*)$')
SWITCH = re.compile(r'prev_comm=(.*?) prev_pid=(\d+) prev_prio=.*? prev_state=(\S+)\s+==>\s+next_comm=(.*?) next_pid=(\d+)')


def parse_ftrace(path):
    stacks, pending, names, pids = defaultdict(list), {}, {}, {}
    slices, states, diagnostics = [], [], defaultdict(int)
    binder = []
    first, last, recognized, serial = None, None, 0, 0
    with open(path, encoding='utf-8', errors='replace') as stream:
        for line in stream:
            match = LINE.match(line)
            if not match:
                continue
            recognized += 1
            ts = float(match['time']) * 1000000
            first = ts if first is None else min(first, ts)
            last = ts if last is None else max(last, ts)
            tid, event, body = int(match['tid']), match['event'], match['body']
            names[tid] = match['comm'].strip()
            if event in ('binder_transaction', 'binder_transaction_received'):
                fields = {k:int(v,16 if v.startswith('0x') else 10) for k,v in re.findall(r'(transaction|dest_proc|dest_thread|reply|flags)=(0x[0-9a-fA-F]+|\d+)',body)}
                if 'transaction' in fields:
                    binder.append(dict(fields,event=event,thread_id=tid,time_us=ts))
            elif event in ('sched_wakeup', 'sched_wakeup_new'):
                wake = re.search(r'\bpid=(\d+)\b', body)
                if wake:
                    thread = int(wake[1])
                    old = pending.get(thread)
                    if old and old[1] not in ('Running', 'Runnable') and ts >= old[0]:
                        states.append(dict(thread_id=thread, start_us=old[0], end_us=ts, state=old[1]))
                        pending[thread] = (ts, 'Runnable')
            elif event == 'sched_switch':
                switch = SWITCH.search(body)
                if not switch:
                    diagnostics['malformed_sched_switch'] += 1
                    continue
                prev, nxt = int(switch[2]), int(switch[5])
                names[prev], names[nxt] = switch[1], switch[4]
                for thread, new_state in ((prev, 'Runnable' if switch[3].startswith('R') else
                                           'Uninterruptible' if switch[3].startswith('D') else
                                           'Sleep' if switch[3].startswith('S') else 'Other'),
                                          (nxt, 'Running')):
                    if thread == 0:
                        continue
                    old = pending.get(thread)
                    if old and ts >= old[0]:
                        states.append(dict(thread_id=thread, start_us=old[0], end_us=ts, state=old[1]))
                    pending[thread] = (ts, new_state)
            elif event in ('tracing_mark_write', 'trace_marker'):
                if body.startswith('B|'):
                    fields = body.split('|', 2)
                    try:
                        pid = int(fields[1])
                    except (ValueError, IndexError):
                        diagnostics['malformed_begin'] += 1
                        continue
                    if len(fields) != 3:
                        diagnostics['malformed_begin'] += 1
                        continue
                    serial += 1
                    pids[tid] = pid
                    stacks[tid].append(dict(id=serial, thread_id=tid, process_id=pid,
                        name=fields[2], start_us=ts, depth=len(stacks[tid]),
                        path=[r['name'] for r in stacks[tid]]+[fields[2]]))
                elif body == 'E' or body.startswith('E|'):
                    if stacks[tid]:
                        row = stacks[tid].pop()
                        if ts >= row['start_us']:
                            slices.append(dict(row, end_us=ts))
                        else:
                            diagnostics['reversed_slice'] += 1
                    else:
                        diagnostics['unmatched_end'] += 1
    if not recognized:
        raise ValueError('UNSUPPORTED_TRACE: no supported text ftrace records; expected synchronous atrace B/E and sched_switch')
    diagnostics['open_slices'] = sum(len(rows) for rows in stacks.values())
    # Open slices are retained as incomplete evidence, never as measured costs.
    for rows in stacks.values():
        slices.extend(dict(row, end_us=last, incomplete=True) for row in rows)
    for tid, (ts, state) in pending.items():
        if last > ts:
            states.append(dict(thread_id=tid, start_us=ts, end_us=last, state=state))
    for row in slices:
        row['thread_name'] = names.get(row['thread_id'], str(row['thread_id']))
        row['thread_role'] = ('main' if row['thread_id'] == row['process_id'] else
                              'render' if row['thread_name'] == 'RenderThread' else 'other')
    return dict(parser_version=PARSER_VERSION, start_us=first, end_us=last,
                slices=slices, states=states, diagnostics=dict(diagnostics),
                binder_events=binder,thread_names=names,
                capabilities=['atrace_sync_slices', 'sched_switch_states','binder_transactions'])
