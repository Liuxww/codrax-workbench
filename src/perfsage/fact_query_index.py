"""Lazy indexes owned by one immutable, materialized fact generation."""
from bisect import bisect_left, bisect_right
from collections import defaultdict


class FactQueryIndex:
    """Index references, never copy Trace records or cache root decisions."""

    def __init__(self):
        self._points = {}
        self._spans = {}
        self._operators = {}

    def __getstate__(self):
        # Runtime accelerators are not persisted facts. In particular, native
        # interval operators may hold process-local library handles.
        return {}

    def __setstate__(self, state):
        self.__init__()

    def state_operator(self, tid, rows, states, factory):
        key = str(tid)
        entry = self._operators.get(key)
        if (entry is None or entry[0] is not rows or entry[1] != len(rows)
                or entry[2] is not factory or entry[3] != states):
            entry = (rows, len(rows), factory, states, factory(rows, states))
            self._operators[key] = entry
        return entry[4]

    def point_rows(self, family, rows, tid, start, end, *, threads, timestamp):
        entry = self._points.get(family)
        if entry is None or entry[0] is not rows or entry[1] != len(rows):
            groups = defaultdict(list)
            for position, row in enumerate(rows):
                stamp = timestamp(row)
                for owner in set(threads(row)):
                    groups[owner].append((stamp, position, row))
            indexed = {}
            for owner, group in groups.items():
                group.sort(key=lambda item: (item[0], item[1]))
                indexed[owner] = ([item[0] for item in group], group)
            entry = (rows, len(rows), indexed)
            self._points[family] = entry
        times, group = entry[2].get(tid, ((), ()))
        selected = group[bisect_left(times, start):bisect_left(times, end)]
        return [item[2] for item in sorted(selected, key=lambda item: item[1])]

    def span_rows(self, family, rows, tid, start, end, *, threads, bounds,
                  include_end=False):
        entry = self._spans.get(family)
        if entry is None or entry[0] is not rows or entry[1] != len(rows):
            groups = defaultdict(list)
            for position, row in enumerate(rows):
                interval = bounds(row)
                if interval is None:
                    continue
                left, right = interval
                for owner in set(threads(row)):
                    groups[owner].append((left, right, position, row))
            indexed = {}
            for owner, group in groups.items():
                group.sort(key=lambda item: (item[0], item[2]))
                maximum = []
                for item in group:
                    maximum.append(max(maximum[-1], item[1]) if maximum else item[1])
                indexed[owner] = ([item[0] for item in group], maximum, group)
            entry = (rows, len(rows), indexed)
            self._spans[family] = entry
        starts, maximum, group = entry[2].get(tid, ((), (), ()))
        left = (bisect_left if include_end else bisect_right)(maximum, start)
        right = bisect_left(starts, end)
        selected = [item for item in group[left:right]
                    if (item[1] >= start if include_end else item[1] > start)]
        return [item[3] for item in sorted(selected, key=lambda item: item[2])]
