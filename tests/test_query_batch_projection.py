"""Projection boundaries preserve native scope order and borrowed column ownership."""
import gc
import random
import numpy as np
import pytest

from perfsage.analysis.trace_context import register, _scope_offsets
from perfsage.analysis.decision_kernel import supports
from perfsage.interval_ops import StateDurationOperator


def _context():
    if not supports('perfsage_trace_context_abi'):
        pytest.skip('registered Trace kernel unavailable')
    rng = random.Random(934)
    functions = [dict(id=i, parent_id=None if i%5==0 else i-1,
                      name='work%d'%(i%17), start_ns=rng.randrange(0, 900),
                      end_ns=1000, marker_complete=i%7!=0) for i in range(200)]
    functions += [dict(id=201, parent_id=None, name='late', start_ns=1100, end_ns=1200)]
    operator = StateDurationOperator([(i, i+5, 'running' if i%10==0 else 'sleep')
                                     for i in range(0, 1200, 5)],
                                    ('running','runnable','sleep','d','io'))
    return functions, register(functions, operator)


def _rows(functions, batch, local):
    return [dict(functions[source], states_ns=dict(running=int(batch.values[local, source][0])),
                 complete=True) for source in batch.selected[local]]


def _old_columns(batch, rows, local):
    left, right = batch.offsets.get(local, (0, 0))
    scheduler = np.ascontiguousarray(batch.running[batch.running[:,0]==local,1:])
    global_names = batch.names[batch.names[:,0]==local,1]
    names = tuple(batch.context.names[int(group)] for group in global_names)
    ranks = np.ascontiguousarray(batch.context.ranks[global_names])
    sources = [[] for _ in names]
    for row, encoded in zip(rows, batch.calls[left:right]):
        if encoded[7] and encoded[8] and row.get('id') is not None:
            sources[int(encoded[6])].append(row['id'])
    return batch.calls[left:right], scheduler, names, ranks, tuple(sources)


def test_random_sparse_repeated_empty_scopes_match_masks_and_keep_owner():
    functions, context = _context()
    rng = random.Random(943)
    windows = [(rng.randrange(0, 1400), 1500) for _ in range(150)]
    windows += [(0,0),(1500,1600),(1000,1100),(0,1200),(0,1200)]
    batch = context.query(windows)
    kept = []
    order = list(range(len(windows))); rng.shuffle(order)
    for local in order:
        rows = _rows(functions, batch, local)
        expected = _old_columns(batch, rows, local)
        result = batch.attach(rows, local)
        assert result == rows
        columns = result._native_scope
        assert np.array_equal(columns.calls, expected[0])
        assert np.array_equal(columns.scheduler, expected[1])
        assert columns.names == expected[2]
        assert np.array_equal(columns.ranks, expected[3])
        assert columns.sources == expected[4]
        assert not columns.calls.flags.writeable and not columns.scheduler.flags.writeable
        kept.append((local, result))
    del batch, context
    gc.collect()
    for local, result in kept:
        left, right = result._native_scope.owner.offsets.get(local, (0,0))
        assert np.array_equal(result._native_scope.calls, result._native_scope.owner.calls[left:right])


def test_anonymous_rows_keep_original_path_and_empty_offsets():
    functions, context = _context()
    batch = context.query([(0,1200),(1200,1300)])
    rows = [dict(name='anonymous')]
    assert batch.attach(rows,0) is rows
    assert _scope_offsets(np.empty((0,3), dtype=np.int64)) == {}
    assert _scope_offsets(np.asarray([[0,1],[0,2],[3,4],[9,5],[9,6]], dtype=np.int64)) == {
        0:(0,2),3:(2,3),9:(3,5)}
