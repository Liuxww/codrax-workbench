"""Projection boundaries preserve native scope order and borrowed column ownership."""
import gc
import random
import numpy as np
import pytest

from perfsage.analysis.decision_kernel import supports
from perfsage.interval_ops import StateDurationOperator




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




