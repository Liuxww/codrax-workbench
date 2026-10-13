"""Select fixed mmap records before decoding, with source-local runtime reuse.

The cache retains only selected records and small global identity metadata.
Expanded coverage replays semantic assembly over the union: pairing, parent
renumbering and quality diagnostics must never be merged as independent facts.
No mmap handles or runtime records are persisted in the stage cache.
"""
from bisect import bisect_right

from . import native_trace


_SECTIONS = {
    'state': (native_trace._COMPACT_STATE, ('start', 'end', 'tid', 'cpu', 'state', 'first', 'last'),
              ('<i8', '<i8', '<i8', '<i8', '<u4', '<u4', '<u4'), (0, 8, 16, 24, 32, 36, 40)),
    'wake': (native_trace._COMPACT_WAKE, ('stamp', 'waker', 'wakee', 'wait', 'state', 'line', 'wait_line', 'kind'),
             ('<i8', '<i8', '<i8', '<i8', '<u4', '<u4', '<u4', '<u4'), tuple(range(0, 32, 8)) + (32, 36, 40, 44)),
    'function': (native_trace._COMPACT_FUNCTION, ('start', 'end', 'tid', 'finish', 'parent', 'name', 'length', 'first', 'last', 'flags'),
                 ('<i8', '<i8', '<i8', '<i8', '<i8', '<u8', '<u4', '<u4', '<u4', '<u4'),
                 (0, 8, 16, 24, 32, 40, 48, 52, 56, 60)),
    'event': (native_trace._COMPACT_EVENT, ('stamp', 'tid', 'cpu', 'kind', 'body', 'kind_length', 'body_length', 'line', 'flags'),
              ('<i8', '<i8', '<i8', '<u8', '<u8', '<u4', '<u4', '<u4', '<u4'),
              (0, 8, 16, 24, 32, 40, 44, 48, 52)),
}
_CHUNK = 65536


def _numpy():
    try:
        import numpy
        return numpy
    except ImportError:
        return None


def _chunks(index, family, np):
    record, names, formats, offsets = _SECTIONS[family]
    dtype = np.dtype(dict(names=names, formats=formats, offsets=offsets, itemsize=record.size))
    count = getattr(index, family + '_count')
    offset = getattr(index, family + '_offset')
    for start in range(0, count, _CHUNK):
        yield start, np.frombuffer(index._map, dtype=dtype, count=min(_CHUNK, count-start),
                                  offset=offset + start*record.size)


def _overlap(left, right, starts, ends, np):
    positions = np.searchsorted(ends, left, side='right')
    return (positions < len(starts)) & (starts[np.minimum(positions, len(starts)-1)] < right)


def selected_positions(index, family, windows, np, blocks=None):
    """Preserve original record order and the existing overlap predicates."""
    starts = [a for a, _ in windows]
    ends = [b for _, b in windows]
    if np is not None:
        starts, ends = np.asarray(starts), np.asarray(ends)
        for base, rows in _chunks(index, family, np):
            if blocks is not None:
                bounds=blocks.get(base)
                if bounds is None:
                    if family in ('state','function'):
                        bounds=(int(rows['start'].min()),int(rows['end'].max()))
                    else:
                        left=rows['stamp']
                        if family=='wake': left=np.minimum(left,np.where(rows['wait']>=0,rows['wait'],left))
                        bounds=(int(left.min()),int(rows['stamp'].max())+1)
                    blocks[base]=bounds
                # Coarse ranges are only an exclusion proof. Actual records
                # still use the original vector predicate, including wake
                # wait intervals, unordered timestamps and regressed clocks.
                offset=int(np.searchsorted(ends,bounds[0],side='right'))
                if offset>=len(starts) or starts[offset]>=bounds[1]:continue
            if family in ('state', 'function'):
                mask = _overlap(rows['start'], rows['end'], starts, ends, np)
            else:
                mask = _overlap(rows['stamp'], rows['stamp']+1, starts, ends, np)
                if family == 'wake':
                    mask |= (rows['wait'] >= 0) & _overlap(rows['wait'], rows['stamp'], starts, ends, np)
            for position in np.flatnonzero(mask):
                yield base + int(position)
    else:
        record = _SECTIONS[family][0]
        offset = getattr(index, family+'_offset')
        def overlap(a, b):
            position = bisect_right(ends, a)
            return position < len(starts) and starts[position] < b
        for position in range(getattr(index, family+'_count')):
            row = record.unpack_from(index._map, offset+position*record.size)
            hit = overlap(row[0], row[1]) if family in ('state', 'function') else overlap(row[0], row[0]+1)
            if family == 'wake':
                hit = hit or (row[3] >= 0 and overlap(row[3], row[0]))
            if hit:
                yield position


def source_metadata(index, np):
    observed = {}
    processes = {}
    kinds = {}
    def observe(tid, stamp, line):
        if tid:
            observed[tid] = min(observed.get(tid, (stamp, line)), (stamp, line))
    for family in ('state', 'function', 'event'):
        if np is None:
            record = _SECTIONS[family][0]
            rows = (record.unpack_from(index._map, getattr(index, family+'_offset')+i*record.size)
                    for i in range(getattr(index, family+'_count')))
            for row in rows:
                observe(row[1] if family == 'event' else row[2], row[0],
                        row[7] if family == 'event' else row[5] if family == 'state' else row[7])
                if family == 'event':
                    if row[3] not in kinds:
                        kinds[row[3]] = index._string(row[3], row[5])
                    kind = kinds[row[3]]
                    if kind == '__thread_process':
                        processes.setdefault(str(row[1]), set()).add(int(index._string(row[4], row[6]).split('=', 1)[1]))
        else:
            stamp_key = 'stamp' if family == 'event' else 'start'
            line_key = 'line' if family == 'event' else 'first'
            for _, rows in _chunks(index, family, np):
                tids, inverse = np.unique(rows['tid'], return_inverse=True)
                stamps = np.full(len(tids), np.iinfo(np.int64).max, dtype=np.int64)
                np.minimum.at(stamps, inverse, rows[stamp_key])
                lines = np.full(len(tids), np.iinfo(np.int64).max, dtype=np.int64)
                np.minimum.at(lines, inverse, np.where(rows[stamp_key] == stamps[inverse],
                                                       rows[line_key], np.iinfo(np.int64).max))
                for tid, stamp, line in zip(tids, stamps, lines):
                    observe(int(tid), int(stamp), int(line))
                if family == 'event':
                    offsets, first = np.unique(rows['kind'], return_index=True)
                    for offset, position in zip(offsets, first):
                        offset = int(offset)
                        if offset not in kinds:
                            kinds[offset] = index._string(offset, int(rows[position]['kind_length']))
                        if kinds[offset] == '__thread_process':
                            for row in rows[rows['kind'] == offset]:
                                body = index._string(int(row['body']), int(row['body_length']))
                                processes.setdefault(str(int(row['tid'])), set()).add(int(body.split('=', 1)[1]))
    return dict(observed=observed, names=index.thread_names(),
                processes={tid: next(iter(pids)) for tid, pids in processes.items() if len(pids) == 1})


class CompactWindowRecords:
    """One immutable source's decoded window records; no policy or root rules."""
    def __init__(self, identity):
        self.identity = identity
        self.metadata = None
        self.records = {family: {} for family in _SECTIONS}

    def __getstate__(self):
        return {'identity': self.identity}

    def __setstate__(self, state):
        self.__init__(state['identity'])

    def view(self, index, windows):
        np = _numpy()
        if self.metadata is None:
            self.metadata = source_metadata(index, np)
        for family, records in self.records.items():
            blocks=self.metadata.setdefault('_window_blocks',{}).setdefault(family,{})
            missing = [position for position in selected_positions(index, family, windows, np,blocks)
                       if position not in records]
            if family == 'state':
                record = native_trace._COMPACT_STATE
                for position in missing:
                    records[position] = record.unpack_from(index._map, index.state_offset+position*record.size)
            else:
                iterator = getattr(index, 'iter_'+{'wake': 'wakes', 'function': 'functions', 'event': 'resource_events'}[family])
                records.update(zip(missing, iterator(positions=missing)))
        return CompactWindowView(index, self)


class CompactWindowView:
    def __init__(self, index, cache):
        self.cache = cache
        for name in ('quality_issues', 'parsed_lines', 'parsed_events'):
            setattr(self, name, getattr(index, name))

    def observed_threads(self):
        return dict(self.cache.metadata['observed'])

    def thread_names(self):
        return dict(self.cache.metadata['names'])

    def thread_process_ids(self):
        return dict(self.cache.metadata['processes'])

    def iter_state_records(self):
        records = self.cache.records['state']
        return (records[position] for position in sorted(records))

    def _rows(self, family):
        records = self.cache.records[family]
        return (dict(records[position]) for position in sorted(records))

    def iter_functions(self):
        return self._rows('function')

    def iter_wakes(self):
        return self._rows('wake')

    def iter_resource_events(self):
        return self._rows('event')
