"""Complete B/E pairs survive an incomplete ancestor, including durable facts.

Independent reference: the bundled official TraceStreamer was run on the
equivalent text fixture. It retains NeverClosedWrapper with dur=NULL and the
complete doFrame/BusinessPaint callstack rows. The production adapter filters
the NULL-duration wrapper; it does not discard its complete descendants.
This deliberately does not use the old Python lexer as an oracle: that lexer
also drops this subtree and therefore cannot establish correctness here.
"""
import pytest

from perfsage.native_facts import NativeFacts
from test_sys_native_facts import capture, sw


def _capture(path, depth):
    rows = [(0, 'sched_switch', 1, sw(0, 1))]
    for level in range(depth):
        rows.append((1_000_000 + level * 100_000, 'print', 1,
                     dict(buf='B|1|NeverClosedWrapper%s' % level)))
    rows.extend([
        (2_000_000, 'print', 1, dict(buf='B|1|Choreographer#doFrame 42')),
        (3_000_000, 'print', 1, dict(buf='B|1|BusinessPaint')),
        (4_000_000, 'print', 1, dict(buf='E')),
        (82_000_000, 'print', 1, dict(buf='E')),
        (90_000_000, 'print', 1, dict(buf='B|1|Choreographer#doFrame 43')),
        (95_000_000, 'print', 1, dict(buf='E')),
        (98_000_000, 'sched_switch', 1, sw(1, 0, 'S'))])
    return capture(path, rows, names={1: 'com.example.app'}, processes={1: 1})


def _assert_complete_descendants(raw):
    functions = raw['functions']['1']
    assert [row['name'] for row in functions] == [
        'Choreographer#doFrame 42', 'BusinessPaint', 'Choreographer#doFrame 43']
    frame, child, next_frame = functions
    assert frame['parent_id'] is None
    assert child['parent_id'] == frame['id']
    assert next_frame['parent_id'] is None
    assert frame['end_ns'] - frame['start_ns'] == 80_000_000
    assert child['end_ns'] - child['start_ns'] == 1_000_000
    assert next_frame['end_ns'] - next_frame['start_ns'] == 5_000_000
    assert all('NeverClosedWrapper' not in row['name'] for row in functions)
    assert any(row['reason'] == 'unclosed_markers_at_eof' for row in raw['quality'])


@pytest.mark.parametrize('open_depth', [1, 3])
def test_complete_descendants_survive_open_ancestors_and_fact_reopen(tmp_path, open_depth):
    path = _capture(tmp_path / 'open-parent.sys', open_depth)
    saved = tmp_path / 'open-parent.psfacts'
    with NativeFacts.build(path) as facts:
        original = facts.project()
        _assert_complete_descendants(original)
        facts.save(saved)
        thread = facts.thread(1)
        assert 'Choreographer#doFrame 42' in thread.names
        del thread
    with NativeFacts.open(saved) as restored:
        reopened = restored.project()
        _assert_complete_descendants(reopened)
        assert reopened == original

