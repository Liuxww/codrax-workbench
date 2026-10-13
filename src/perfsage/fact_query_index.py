"""Lazy indexes owned by one immutable, materialized fact generation."""
from bisect import bisect_left, bisect_right
from collections import defaultdict,OrderedDict
from threading import Lock


class FactQueryIndex:
    """Index references, never copy Trace records or cache root decisions."""

    def __init__(self):
        self._points = {}
        self._spans = {}
        self._operators = {}
        self._last_points = {}
        self._native_threads = {}
        self._native_wait_graph = None
        self._frame_functions = None
        self._running_source = None
        self._frequency_maximum = None
        self._thread_contexts=OrderedDict()
        self._thread_context_lock=Lock()

    def thread_business_context(self,name,owner,*,process_id=None,status='resolved',source=None):
        """Memoize name semantics, not root decisions or window ownership."""
        key=(name,owner,process_id,status,source)
        with self._thread_context_lock:
            if key not in self._thread_contexts:
                from .analysis.thread_business import infer
                self._thread_contexts[key]=infer(name,owner,process_id=process_id,status=status,source=source)
                if len(self._thread_contexts)>4096:self._thread_contexts.popitem(last=False)
            else:self._thread_contexts.move_to_end(key)
            value=self._thread_contexts[key]
        return dict(value) if value is not None else None

    def wait_graph(self,raw):
        entry=self._native_wait_graph
        states,wakes=raw.get('states'),raw.get('wakes')
        if entry is None or entry[0] is not states or entry[1] is not wakes:
            from .analysis.wait_graph_kernel import build
            entry=(states,wakes,build(raw,self));self._native_wait_graph=entry
        return entry[2]

    def native_thread(self, tid, functions, operator):
        """Register once for this immutable generation, including empty threads."""
        entry = self._native_threads.get(tid)
        if entry is None or entry[0] is not functions or entry[1] is not operator:
            from .analysis.trace_context import register
            entry = (functions, operator, register(functions, operator))
            self._native_threads[tid] = entry
        return entry[2]

    def running_source(self,states,operator,backend):
        if backend=='python':return None
        signature=tuple((tid,id(rows),len(rows)) for tid,rows in states.items())
        entry=self._running_source
        if entry is None or entry[0] is not states or entry[1]!=signature:
            from .analysis.state_batch_kernel import register
            entry=(states,signature,register(states,operator,backend))
            self._running_source=entry
        return entry[2]

    def frame_functions(self, functions):
        from .frame_function_index import FrameFunctionIndex
        if self._frame_functions is None or self._frame_functions.functions is not functions:
            self._frame_functions=FrameFunctionIndex(functions)
        return self._frame_functions

    def maximum_frequency(self,frequencies,limits):
        signature=tuple((kind,key,id(rows),len(rows)) for kind,mapping in
                        enumerate((frequencies,limits)) for key,rows in mapping.items())
        entry=self._frequency_maximum
        if entry is None or entry[0] is not frequencies or entry[1] is not limits or entry[2]!=signature:
            from .analysis.frequency_kernel import reference_maximum
            entry=(frequencies,limits,signature,reference_maximum(frequencies,limits))
            self._frequency_maximum=entry
        return entry[3]

    def last_point(self, family, rows, bound, *, timestamp):
        """Last input-order point at/before bound, including unordered input.

        This preserves reversed(points) semantics rather than silently turning
        a legacy priority snapshot into a different timestamp-based decision.
        """
        entry=self._last_point_entry(family,rows,timestamp)
        from .fact_point_kernel import LastPointIndex
        if isinstance(entry[2],LastPointIndex):
            position=entry[2].position(bound)
            if position is not None:return rows[position] if position>=0 else None
            return next((row for row in reversed(rows) if timestamp(row)<=bound),None)
        offset=bisect_right(entry[2],bound)-1
        return rows[entry[3][offset]] if offset>=0 else None

    def _last_point_entry(self,family,rows,timestamp):
        entry = self._last_points.get(family)
        if entry is None or entry[0] is not rows or entry[1] != len(rows):
            from .fact_point_kernel import build
            native=build(rows,timestamp)
            if native is not None:
                entry=(rows,len(rows),native)
                self._last_points[family]=entry
            else:
                entry=self._reference_last_points(rows,timestamp)
                self._last_points[family]=entry
        return entry

    @staticmethod
    def _reference_last_points(rows,timestamp):
        ordered = sorted((timestamp(row), position) for position, row in enumerate(rows))
        maximum=[]
        for _, position in ordered:
            maximum.append(max(position,maximum[-1]) if maximum else position)
        return (rows,len(rows),[stamp for stamp,_ in ordered],maximum)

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

    def timeline_rows(self, family, rows, start, end):
        """Borrow tuple timeline points in [start,end), in original order.

        Priority and frequency facts use the same ordered point contract. The
        owner is already encoded in family, so no Trace-wide regrouping occurs.
        """
        from .fact_point_kernel import LastPointIndex
        entry=self._last_point_entry(family,rows,lambda row:row[0])
        if isinstance(entry[2],LastPointIndex):
            positions=entry[2].positions(start,end)
            if positions is not None:return [rows[int(position)] for position in positions]
        return self.point_rows(family, rows, None, start, end,
                               threads=lambda row: (None,), timestamp=lambda row: row[0])

    def timeline_prior(self, family, rows, bound):
        """Carry the last input-order value, not the latest timestamp value."""
        return self.last_point(family, rows, bound, timestamp=lambda row: row[0])

    def span_rows(self, family, rows, tid, start, end, *, threads, bounds,
                  include_end=False, return_positions=False):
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
                # A prefix maximum degenerates to a full suffix scan when a
                # long parent overlaps many already-finished child slices.
                # Subtree maxima prune those children without dropping the
                # parent, duplicates, or original evidence ordering.
                block_size = 32
                block_count = (len(group)+block_size-1)//block_size
                size = 1 << (block_count-1).bit_length()
                maximum = [None] * (2*size)
                for position in range(block_count):
                    maximum[size+position] = max(item[1] for item in
                        group[position*block_size:(position+1)*block_size])
                for position in range(size-1, 0, -1):
                    children = [value for value in maximum[2*position:2*position+2]
                                if value is not None]
                    maximum[position] = max(children) if children else None
                indexed[owner] = ([item[0] for item in group], maximum, group, size, block_size)
            entry = (rows, len(rows), indexed, {})
            self._spans[family] = entry
        selected_index=entry[2].get(tid)
        from .fact_span_kernel import SpanIndex
        if selected_index is not None and not isinstance(selected_index,SpanIndex):
            # Cold numeric packing exceeded the original tree cost on real
            # facts. Promote only a reused group; this is a backend crossover,
            # not an evidence budget or limit. Every query keeps the same rows.
            calls=entry[3].get(tid,0)+1;entry[3][tid]=calls
            if calls==256:
                from .fact_span_kernel import build
                native=build(selected_index[2])
                if native is not None:
                    entry[2][tid]=selected_index=native
        if isinstance(selected_index,SpanIndex):
            positions=selected_index.query(start,end,include_end)
            if positions is not None:
                return positions if return_positions else [rows[position] for position in positions]
            # Non-integer query bounds retain the reference comparison rules.
            selected=[]
            for position,row in enumerate(rows):
                interval=bounds(row)
                if interval is not None and tid in set(threads(row)) and interval[0]<end and (
                        interval[1]>=start if include_end else interval[1]>start):
                    selected.append(position if return_positions else row)
            return selected
        starts, maximum, group, size, block_size = selected_index or ((), (), (), 0, 32)
        right = bisect_left(starts, end)
        selected = []
        stack = [(1, 0, size)] if right else []
        while stack:
            node, left, stop = stack.pop()
            latest = maximum[node]
            if left*block_size >= right or latest is None or (
                    latest < start if include_end else latest <= start):
                continue
            if stop-left == 1:
                selected.extend(item for item in group[left*block_size:min(right,stop*block_size)]
                    if (item[1]>=start if include_end else item[1]>start))
            else:
                middle = (left+stop)//2
                stack.append((2*node+1, middle, stop))
                stack.append((2*node, left, middle))
        ordered=sorted(selected,key=lambda item:item[2])
        return [item[2] if return_positions else item[3] for item in ordered]
