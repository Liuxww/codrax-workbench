"""Public query equivalence and replaceable evidence/interval contracts."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest





def facts():
    return dict(
        states={'10': [(0, 20_000_000, 'running', 1, 2, 0),
                       (20_000_000, 40_000_000, 'runnable', 2, 3, None),
                       (40_000_000, 60_000_000, 'sleep', 3, 4, None),
                       (60_000_000, 80_000_000, 'd', 4, 5, None),
                       (80_000_000, 100_000_000, 'io', 5, 6, None)],
                '20': [(0, 100_000_000, 'running', 7, 8, 0)]},
        functions={'10': [dict(id=1, parent_id=None, name='Choreographer#doFrame 7',
                              start_ns=0, end_ns=100_000_000, marker_complete=True),
                          dict(id=2, parent_id=1, name='decodeImage',
                               start_ns=5_000_000, end_ns=15_000_000, marker_complete=True)],
                   '20': [dict(id=3, parent_id=None, name='DrawFrames 7',
                               start_ns=0, end_ns=100_000_000, marker_complete=True)]},
        quality={'scheduler': 'complete'}, thread_names={'10': 'main', '20': 'RenderThread'},
        thread_process_ids={'10': 10, '20': 10}, wakes={},
        priorities={'10': [(0, 120, 1)], '20': [(0, 130, 7)]},
        first_ns=0, last_ns=100_000_000,
        cpu_frequencies={'0': [(0, 1000, 9), (50_000_000, 1500, 10)]},
        cpu_frequency_limits={'0': [(0, 500, 2000, 11)]},
        interrupt_intervals=[dict(cpu=0, start_ns=1_000_000, end_ns=3_000_000,
                                  family='irq', vector='1')],
        cpu_idle_intervals=[dict(cpu=0, start_ns=25_000_000, end_ns=30_000_000)],
        thread_lifecycles={'10': [dict(start_ns=0, end_ns=100_000_000)]},
        blocked_reasons={'10': [dict(timestamp_ns=65_000_000, caller='mutex_lock',
                                    wait_start_ns=60_000_000, wait_end_ns=80_000_000)]},
        filemap_events=[dict(timestamp_ns=85_000_000, issuer_tid=10,
                             dev='123:456', ino='0x123')],
        binder_events=[dict(timestamp_ns=45_000_000, emitter_tid=10, dest_thread=20)],
        binder_pairs={'pairs': [dict(start_ns=40_000_000, end_ns=60_000_000,
                                    sender_tid=10, receiver_tid=20)], 'ambiguous': []},
        network_requests=[dict(id='network', thread_id=20, start_ns=0, end_ns=100_000_000,
                               relationship=dict(waiting_thread_id=10, intervals=[
                                   dict(start_ns=0, end_ns=100_000_000)]))])


def requests():
    profiles = ['all', 'running', 'runnable', 'sleep', 'd', 'io', 'unknown']
    queries = [dict(thread_id=10, start_time_us=0, end_time_us=100000,
                    investigation_profile=profile, max_wakeup_nodes=8,
                    include_frame_trace=True, frame_vsync_id=7) for profile in profiles]
    queries.append(dict(queries[0], analysis_depth='shallow'))
    # Interleaved threads and overlapping windows must retain request order.
    queries.extend([dict(queries[0], thread_id=20, start_time_us=10000, end_time_us=90000),
                    dict(queries[0], start_time_us=10000, end_time_us=50000)])
    return queries








    # Frozen historic digests are deliberately not rewritten by this test.






