"""Behavior witnesses for compact construction and bounded sequential recovery."""
import hashlib
import struct

import pytest

from perfsage.native_facts import NativeFacts
from perfsage.trace_pipeline_vnext import snapshot as oracle_snapshot
from test_sys_native_facts import capture, clean, events, sw


def test_tree_reordering_keeps_parent_identity_async_ties_and_incomplete_subtrees(tmp_path):
    rows = [(0, 'sched_switch', 1, sw(0, 1))]
    for i in range(100):
        start = i * 100
        rows.extend([
            (start + 1, 'print', 1, dict(buf='B|1|root-' + str(i))),
            (start + 1, 'print', 1, dict(buf='S|1|async-' + str(i) + '|7')),
            (start + 2, 'print', 1, dict(buf='B|1|long-owned-child-' + 'x' * 70)),
            (start + 3, 'print', 1, dict(buf='E')),
            (start + 4, 'print', 1, dict(buf='E')),
            (start + 5, 'print', 2, dict(buf='F|1|async-' + str(i) + '|7')),
        ])
    rows.extend([
        (10001, 'print', 1, dict(buf='B|1|unfinished-parent')),
        (10002, 'print', 1, dict(buf='B|1|closed-under-unfinished')),
        (10003, 'print', 1, dict(buf='E')),
        (10004, 'sched_switch', 1, sw(1, 0, 'S')),
    ])
    path = capture(tmp_path / 'trees.sys', rows)
    oracle = oracle_snapshot(path, hashlib.sha256(path.read_bytes()).hexdigest(),
                             dict(lexer_backend='python'))
    expected = clean(oracle)
    # Declared correctness fix: the old Python lexer drops closed descendants
    # of an unfinished ancestor. The independent TraceStreamer contract retains
    # the complete child (docs/native-open-marker-descendant-fix.md); no end is
    # invented for the unfinished parent. All other oracle fields stay exact.
    expected['functions']['1'].append(dict(
        id=300,name='closed-under-unfinished',start_ns=1_000_010_002,end_ns=1_000_010_003,
        parent_id=None,process_id=1,async_marker=False,cookie=None,finish_tid=None,
        marker_complete=True,source_lines=[603,604]))
    with NativeFacts.build(path) as facts:
        assert clean(facts.project()) == expected
        facts.save(tmp_path / 'saved.psfacts')
    with NativeFacts.open(tmp_path / 'saved.psfacts') as restored:
        assert clean(restored.project()) == expected
        restored.save(tmp_path / 'again.psfacts')
    assert (tmp_path / 'saved.psfacts').read_bytes() == (tmp_path / 'again.psfacts').read_bytes()


def test_marker_process_ambiguity_and_explicit_header_priority(tmp_path):
    rows = []
    for i, pid in enumerate([1] * 100 + [2, 3, 1]):
        rows.extend([(i * 2, 'print', 1, dict(buf='B|' + str(pid) + '|work')),
                     (i * 2 + 1, 'print', 1, dict(buf='E'))])
    path = capture(tmp_path / 'ambiguous.sys', rows, processes={99: 99})
    with NativeFacts.build(path) as facts:
        assert '1' not in facts.project()['thread_process_ids']
    path = capture(tmp_path / 'authoritative.sys', rows, processes={1: 1, 99: 99})
    with NativeFacts.build(path) as facts:
        assert facts.project()['thread_process_ids']['1'] == 1


@pytest.mark.parametrize('length', [1, 2**64 - 1])
def test_legacy_recovery_rejects_lengths_beyond_remaining_payload(tmp_path, length):
    path = tmp_path / 'bad-v2.psfacts'
    # Generation 2 has no footer. A string value with no remaining bytes must
    # fail before allocation, including values beyond platform stream limits.
    path.write_bytes(struct.pack('<Q4Q2qBQ', 0x32544341465350, 0, 0, 0, 0, -1, 0, 3, length))
    with pytest.raises(ValueError, match='invalid fact store length'):
        NativeFacts.open(path)


def test_empty_legacy_store_still_upgrades_to_identical_generation_four(tmp_path):
    path = tmp_path / 'valid-v2.psfacts'
    path.write_bytes(struct.pack('<Q4Q2qBQ6Q', 0x32544341465350,
                                0, 0, 0, 0, -1, 0, 5, 0, *([0] * 6)))
    with NativeFacts.open(path) as facts:
        facts.save(tmp_path / 'v4.psfacts')
    with NativeFacts.open(tmp_path / 'v4.psfacts') as facts:
        facts.save(tmp_path / 'v4-again.psfacts')
    assert (tmp_path / 'v4.psfacts').read_bytes() == (tmp_path / 'v4-again.psfacts').read_bytes()


def test_field_only_scheduler_payload_retains_decoded_body_budget(tmp_path):
    path = capture(tmp_path / 'budget.sys', [(0, 'sched_switch', 1, sw(0, 1))])
    with pytest.raises(ValueError, match='decoded event exceeds record budget'):
        NativeFacts.build(path, max_line_bytes=10)


def test_saved_raw_and_ipi_body_fallback_are_retained(tmp_path):
    rows = [*(row for row in events() if row[1] not in ('ipi_entry', 'ipi_exit')),
            (37_000_000, 'ipi_entry', 1, dict(vendor='reschedule')),
            (38_000_000, 'ipi_exit', 1, dict(vendor='reschedule'))]
    path = capture(tmp_path / 'body-consumers.sys', rows)
    oracle = oracle_snapshot(path, hashlib.sha256(path.read_bytes()).hexdigest(),
                             dict(lexer_backend='python'))
    with NativeFacts.build(path) as facts:
        assert clean(facts.project()) == clean(oracle)
