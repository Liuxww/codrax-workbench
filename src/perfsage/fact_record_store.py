"""Read-only, chunk-addressable facts; analysis rules stay outside storage."""
from collections.abc import Mapping, Sequence
from collections import OrderedDict
from contextlib import closing
from dataclasses import dataclass
import hashlib
import marshal
import operator
import os
from pathlib import Path
import sqlite3
import sys
import uuid
import zlib
from threading import RLock
from weakref import WeakValueDictionary


STORE_VERSION = ('fact-records/1', sys.version_info[:2], marshal.version, 'zlib/1')
BLOCK_ROWS = 2048
OWNER_FAMILIES = frozenset(('states', 'functions', 'priorities', 'cpu_frequencies',
                           'cpu_frequency_limits', 'blocked_reasons', 'thread_lifecycles', 'wakes',
                           'binder_pairs'))
ROW_FAMILIES = frozenset(('binder_events', 'io_intervals', 'filemap_events',
                         'present_signals', 'interrupt_intervals', 'cpu_idle_intervals'))


def _digest(path):
    result = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            result.update(block)
    return result.hexdigest()


def _interval(family, row):
    if family == 'states':
        return row[0], row[1]
    if family == 'functions':
        return row['start_ns'], row['end_ns']
    raise ValueError('family has no declared interval bounds')


def _block_bounds(family, rows):
    if family not in ('states', 'functions') or not rows:
        return None, None
    try:
        intervals = [_interval(family, row) for row in rows]
        if any(type(value) is not int for interval in intervals for value in interval):
            return None, None
        left = min(a for a, _ in intervals)
        right = max(b for _, b in intervals)
        if not -(1 << 63) <= left <= right < (1 << 63):
            return None, None
        return left, right
    except (KeyError, IndexError, TypeError):
        return None, None


def _window(start, end):
    try:
        if isinstance(start, bool) or isinstance(end, bool):
            raise ValueError('invalid fact window')
        start, end = operator.index(start), operator.index(end)
    except TypeError:
        raise ValueError('invalid fact window')
    if not 0 <= start < end < (1 << 63):
        raise ValueError('invalid fact window')
    return start, end


@dataclass(frozen=True)
class SnapshotReference:
    path: str
    checksum: str
    fact_checksum: str

    def open(self):
        if _digest(self.path) != self.checksum:
            raise ValueError('fact record store checksum mismatch')
        store = RecordStore(self.path)
        if store.header['fact_checksum'] != self.fact_checksum:
            raise ValueError('fact record store identity mismatch')
        return store.facts()


class RecordRows(Sequence):
    """An immutable sequence that only retains one decoded block while iterating."""
    def __init__(self, store, family, owner, count, kind):
        self.store, self.family, self.owner = store, family, owner
        self.row_count, self.kind = count, kind

    def __len__(self):
        return self.row_count

    def __iter__(self):
        for rows in self.store.iter_blocks(self.family, self.owner, self.row_count):
            yield from rows

    def __getitem__(self, index):
        if isinstance(index, slice):
            blocks = {}
            selected = []
            for position in range(*index.indices(self.row_count)):
                block, offset = divmod(position, BLOCK_ROWS)
                if block not in blocks:
                    blocks[block] = self.store.read_block(self.family, self.owner, block)
                selected.append(blocks[block][offset])
            return tuple(selected) if self.kind == 'tuple' else selected
        position = operator.index(index)
        if position < 0:
            position += self.row_count
        if not 0 <= position < self.row_count:
            raise IndexError('fact record index out of range')
        block, offset = divmod(position, BLOCK_ROWS)
        return self.store.indexed_block(self.family, self.owner, block)[offset]

    def __eq__(self, other):
        value = tuple(self) if self.kind == 'tuple' else list(self)
        return value == other

    def in_window(self, start, end, bounds):
        """Select original rows using half-open overlap, without retaining all rows.

        Bounds are supplied by the facts adapter, never guessed from field names.
        This conservative read preserves ordering and accepts clock regressions.
        """
        start, end = _window(start, end)
        selected = []
        for row in self:
            interval = bounds(row)
            if interval is not None and interval[0] < end and interval[1] > start:
                selected.append(row)
        return selected

    def overlapping(self, start, end):
        """Read only candidate blocks for the declared states/functions intervals."""
        if self.family not in ('states', 'functions'):
            raise ValueError('family has no declared interval bounds')
        start, end = _window(start, end)
        selected = []
        for rows in self.store.window_blocks(self.family, self.owner, start, end):
            for row in rows:
                left, right = _interval(self.family, row)
                if left < end and right > start:
                    selected.append(row)
        return selected


class OwnerRows(Mapping):
    def __init__(self, store, family, owners):
        self.store, self.family = store, family
        self.owners = dict((key, (position, count, kind))
                           for position, (key, count, kind) in enumerate(owners))
        self.rows = WeakValueDictionary()
        self.guard = RLock()

    def __iter__(self):
        return iter(self.owners)

    def __len__(self):
        return len(self.owners)

    def __getitem__(self, key):
        owner, count, kind = self.owners[key]
        if count is None:
            return kind
        with self.guard:
            rows = self.rows.get(key)
            if rows is None:
                rows = RecordRows(self.store, self.family, owner, count, kind)
                self.rows[key] = rows
        return rows


class RecordStore:
    def __init__(self, path):
        self.path = str(Path(path).resolve())
        self.indexed = OrderedDict()
        self.guard = RLock()
        with closing(self.connect()) as db:
            row = db.execute('SELECT payload FROM metadata').fetchone()
        if row is None:
            raise ValueError('missing fact record store metadata')
        try:
            self.header = marshal.loads(row[0])
        except (EOFError, ValueError, TypeError) as exc:
            raise ValueError('invalid fact record store metadata') from exc
        if not isinstance(self.header, dict) or self.header.get('version') != STORE_VERSION:
            raise ValueError('incompatible fact record store version')
        if not isinstance(self.header.get('layout'), list) or not isinstance(self.header.get('fact_checksum'), str):
            raise ValueError('invalid fact record store metadata')

    def connect(self):
        return sqlite3.connect(Path(self.path).as_uri()+'?mode=ro', uri=True)

    def read_block(self, family, owner, block):
        with closing(self.connect()) as db:
            row = db.execute('SELECT payload FROM blocks WHERE family=? AND owner=? AND block=?',
                             (family, owner, block)).fetchone()
        if row is None:
            raise ValueError('missing fact record block')
        return marshal.loads(zlib.decompress(row[0]))

    def iter_blocks(self, family, owner, expected_rows):
        """Stream one owner's blocks through one read-only connection."""
        count = 0
        expected_block = 0
        with closing(self.connect()) as db:
            cursor = db.execute('SELECT block,payload FROM blocks WHERE family=? AND owner=? ORDER BY block',
                                (family, owner))
            for row in cursor:
                if row[0] != expected_block:
                    raise ValueError('missing fact record block')
                values = marshal.loads(zlib.decompress(row[1]))
                count += len(values)
                expected_block += 1
                yield values
        if count != expected_rows:
            raise ValueError('incomplete fact record rows')

    def window_blocks(self, family, owner, start, end):
        with closing(self.connect()) as db:
            cursor = db.execute('SELECT payload FROM blocks WHERE family=? AND owner=? '
                                'AND (start_ns IS NULL OR (start_ns<? AND end_ns>?)) ORDER BY block',
                                (family, owner, end, start))
            for row in cursor:
                yield marshal.loads(zlib.decompress(row[0]))

    def family_blocks(self, family):
        with closing(self.connect()) as db:
            cursor = db.execute('SELECT owner,block,payload FROM blocks WHERE family=? ORDER BY owner,block',
                                (family,))
            for owner, block, payload in cursor:
                yield owner, block, marshal.loads(zlib.decompress(payload))

    def indexed_block(self, family, owner, block):
        key = family, owner, block
        with self.guard:
            rows = self.indexed.get(key)
            if rows is None:
                rows = self.read_block(*key)
                self.indexed[key] = rows
                if len(self.indexed) > 8:
                    self.indexed.popitem(last=False)
            self.indexed.move_to_end(key)
        return rows

    def facts(self):
        value = StoredFacts(self)
        for name, kind, entry in self.header['layout']:
            if kind == 'owners':
                value[name] = OwnerRows(self, name, entry)
            elif kind == 'rows':
                count, container = entry
                value[name] = RecordRows(self, name, 0, count, container)
            else:
                value[name] = entry
        return value


class StoredFacts(dict):
    """Ordinary metadata mapping with a narrow optional residency capability."""
    def __init__(self, store):
        super().__init__()
        self.store = store
        self.views = None

    def acquire_read_cache(self, check=lambda: None):
        """Materialize only a leased source; its query indexes share these records."""
        if self.views is not None:
            return
        views = {key: value for key, value in self.items()
                 if isinstance(value, (OwnerRows, RecordRows))}
        loaded = {}
        for key, value in views.items():
            check()
            if isinstance(value, OwnerRows):
                loaded[key] = _load_owners(value, check)
            else:
                loaded[key] = _load_rows(value, check)
        self.update(loaded)
        self.views = views

    def release_read_cache(self):
        if self.views is not None:
            self.update(self.views)
            self.views = None
        with self.store.guard:
            self.store.indexed.clear()


def _load_rows(rows, check):
    values = []
    for block in rows.store.iter_blocks(rows.family, rows.owner, len(rows)):
        check()
        values.extend(block)
    return tuple(values) if rows.kind == 'tuple' else values


def _load_owners(view, check):
    layout = list(view.owners.items())
    values = [[] if count is not None else kind for _, (_, count, kind) in layout]
    expected = [0]*len(layout)
    for owner, block, rows in view.store.family_blocks(view.family):
        check()
        if not 0 <= owner < len(layout) or block != expected[owner] or layout[owner][1][1] is None:
            raise ValueError('invalid fact record owner blocks')
        values[owner].extend(rows)
        expected[owner] += 1
    result = {}
    for (key, (_, count, kind)), rows in zip(layout, values):
        check()
        if count is not None and len(rows) != count:
            raise ValueError('incomplete fact record rows')
        result[key] = tuple(rows) if count is not None and kind == 'tuple' else rows
    return result


def write_snapshot(path, facts, fact_checksum):
    """Atomically publish a derived store, leaving the original cache untouched."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    integrity = path.with_suffix(path.suffix+'.sha256')
    if path.is_file() and integrity.is_file():
        try:
            store = RecordStore(path)
            checksum = _digest(path)
            if (store.header['fact_checksum'] == fact_checksum and
                    checksum == integrity.read_text(encoding='ascii')):
                return SnapshotReference(str(path.resolve()), checksum, fact_checksum)
        except (OSError, ValueError, sqlite3.Error):
            pass
    temporary = path.with_name(path.name+'.'+uuid.uuid4().hex[:12]+'.tmp')
    try:
        with closing(sqlite3.connect(str(temporary))) as db:
            db.executescript('CREATE TABLE metadata(payload BLOB);'
                             'CREATE TABLE blocks(family TEXT,owner INTEGER,block INTEGER,start_ns INTEGER,'
                             'end_ns INTEGER,payload BLOB,'
                             'PRIMARY KEY(family,owner,block)) WITHOUT ROWID;')
            layout = []
            def write_rows(family, owner, rows):
                for position in range(0, len(rows), BLOCK_ROWS):
                    selected = rows[position:position+BLOCK_ROWS]
                    left, right = _block_bounds(family, selected)
                    db.execute('INSERT INTO blocks VALUES (?,?,?,?,?,?)',
                               (family, owner, position//BLOCK_ROWS,
                                left, right, zlib.compress(marshal.dumps(selected), 1)))
            for name, value in facts.items():
                if name in OWNER_FAMILIES and isinstance(value, dict) and value:
                    owners = []
                    for owner, (key, rows) in enumerate(value.items()):
                        if isinstance(rows, (list, tuple)):
                            owners.append((key, len(rows), 'tuple' if isinstance(rows, tuple) else 'list'))
                            write_rows(name, owner, rows)
                        else:
                            owners.append((key, None, rows))
                    layout.append((name, 'owners', owners))
                elif name in ROW_FAMILIES and isinstance(value, (list, tuple)):
                    write_rows(name, 0, value)
                    layout.append((name, 'rows', (len(value), 'tuple' if isinstance(value, tuple) else 'list')))
                else:
                    layout.append((name, 'scalar', value))
            db.execute('INSERT INTO metadata VALUES (?)',
                       (marshal.dumps(dict(version=STORE_VERSION, fact_checksum=fact_checksum, layout=layout)),))
            db.commit()
        checksum = _digest(temporary)
        os.replace(str(temporary), str(path))
        integrity_temporary = temporary.with_suffix('.sha256.tmp')
        try:
            integrity_temporary.write_text(checksum, encoding='ascii')
            os.replace(str(integrity_temporary), str(integrity))
        finally:
            if integrity_temporary.exists():
                integrity_temporary.unlink()
    finally:
        if temporary.exists():
            temporary.unlink()
    return SnapshotReference(str(path.resolve()), checksum, fact_checksum)


def materialize(facts):
    """Verification adapter; production queries use the sequence views directly."""
    output = {}
    for name, value in facts.items():
        if isinstance(value, OwnerRows):
            output[name] = {key: (tuple(rows) if rows.kind == 'tuple' else list(rows))
                            if isinstance(rows, RecordRows) else rows
                            for key, rows in value.items()}
        elif isinstance(value, RecordRows):
            output[name] = tuple(value) if value.kind == 'tuple' else list(value)
        else:
            output[name] = value
    return output
