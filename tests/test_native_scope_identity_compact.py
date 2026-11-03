"""Real Fence ABI scope snapshots retain exact authorization without FD copies."""
import json

import pytest

from test_native_parallel_1_sources_scopes import _execute
from test_native_same_trace_window_rows import _trace_source, _row


@pytest.mark.parametrize('count', [1, 2])
def test_fence_identity_is_compact_without_changing_canonical_decision(tmp_path, count):
    source = _trace_source(tmp_path, 'long_gap')
    # Keep both scopes admissible: the shared frame ends after the first
    # window, rather than inside a preceding window's excluded range.
    rows=[_row(2)] if count==1 else [_row(2,1060,1070),_row(3,1070,1160)]
    outcome = _execute(tmp_path, [source], rows=rows, kind='fence-gap')
    windows = outcome['analysis']['window_calculations']
    assert len(windows) == count
    refs_by_row = {}
    for window in windows:
        decision = window['frame_decision']
        assert decision['candidate_frames']
        assert 'kind' in decision
        identities = [entry['scope_identity'] for entry in window['observations']]
        assert identities
        for identity in identities:
            observation = identity['observation']
            assert 'frame_decision' not in observation
            ref = observation['frame_decision_ref']
            assert isinstance(ref, str)
            prefix = 'fence-planned-decision/1/sha256:'
            assert ref.startswith(prefix)
            assert len(ref) == len(prefix) + 64
            assert all(char in '0123456789abcdef' for char in ref[len(prefix):])
            assert observation['window']['row'] == window['window']['row']
            refs_by_row.setdefault(window['window']['row'], set()).add(ref)
        assert len(refs_by_row[window['window']['row']]) == 1
        known = {json.dumps(identity, sort_keys=True) for identity in identities}
        for detail in window['details']:
            assert json.dumps(detail['scope_identity'], sort_keys=True) in known
            assert detail['primary_conclusion']
            assert detail['scope_identity']['observation'].get('pipeline_stage') == next(
                identity['observation'].get('pipeline_stage') for identity in identities
                if identity == detail['scope_identity'])
    assert len(refs_by_row) == count  # one Trace legitimately has multiple window rows

    # This protocol versions only internal saved-scope binding digests. Source,
    # observation, window and formal business identities are not rewritten.
    scope_identities = []
    pending = [outcome]
    while pending:
        value = pending.pop()
        if isinstance(value, dict):
            identity = value.get('scope_identity')
            if isinstance(identity, dict):
                scope_identities.append(identity)
                observation = identity.get('observation')
                if isinstance(observation, dict) and 'frame_decision_ref' in observation:
                    assert 'frame_decision' not in observation
            pending.extend(value.values())
        elif isinstance(value, list):
            pending.extend(value)
    assert scope_identities
    for window in windows:
        observed = {(entry['source_id'], entry['observation_id'], json.dumps(entry['scope_identity'], sort_keys=True))
                    for entry in window['observations']}
        for detail in window['details']:
            assert (detail['source_id'], detail['observation_id'], json.dumps(detail['scope_identity'], sort_keys=True)) in observed
        bindings = window.get('category_scope_refs', [])
        for binding in bindings:
            assert binding['source_id']
            assert binding['observation_id']
            assert binding['scope_identity_id']
