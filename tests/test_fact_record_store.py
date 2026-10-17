"""Substitutability, bounded reads and recovery of derived fact records."""
from dataclasses import replace
from contextlib import closing
import pickle
import sqlite3

import pytest

from perfsage.analysis_state import fingerprint


def facts(count=5):
    return {
        'states': {'2': [(i*10, i*10+10, 'running', i, i+1, 0) for i in range(count)], '1': []},
        'functions': {'2': [dict(id=i, parent_id=None, name='\u4e2d\u6587', start_ns=i*10,
                                 end_ns=i*10+10, source_lines=[i, i+1]) for i in range(count)]},
        'priorities': {'2': [(1, -120, 2, 'sched_switch')]},
        'wakes': {'2': [dict(timestamp_ns=5, waker_tid=1, wakee_tid=2)]},
        'binder_events': [], 'io_intervals': [dict(start_ns=1, end_ns=2, device='123:456')],
        'thread_names': {'2': 'main', '1': 'worker'},
        'quality': ['unknown'], 'adapter_caveats': ['payload_lines'],
        'present_fence_adapter': {'event_names': ['present']},
        'first_ns': 0, 'last_ns': count*10, 'large_integer': 2**90,
    }






















def test_committed_cache_identity_does_not_reload_large_values(tmp_path, monkeypatch):
    from perfsage.stage_cache_vnext import StageCache
    cache = StageCache(tmp_path/'cache.sqlite', inline_bytes=0)
    original = facts()
    result = cache.run('parse', 'old-version', {'source': 'hash'}, lambda: original)
    monkeypatch.setattr(cache, '_load', lambda *args: pytest.fail('locator must not reload artifacts'))
    assert cache.stored_identity('parse', 'old-version', {'source': 'hash'}) == (result.key, fingerprint(original))
    assert cache.stored_identity('parse', 'old-version', {'source': 'other'}) is None












