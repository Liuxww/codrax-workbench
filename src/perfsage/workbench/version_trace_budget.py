"""Cross-process admission for private version downloads, independent of service SQL."""
import json
import logging
import os
from pathlib import Path
import shutil
import time

from ..report_recovery import atomic_json
from ..stage_cache_vnext import _native_path
from ..vnext.task_publication import PublicationGate
from .contracts import WorkbenchError
from .version_trace_retention import gate

LOG = logging.getLogger(__name__)
UNKNOWN = 250 * 1024**2


def _free(directory):
    root = Path(_native_path(directory))
    while not root.exists() and root != root.parent:
        root = root.parent
    return shutil.disk_usage(root).free


def _physical(paths):
    total = 0
    for directory in paths:
        root = Path(_native_path(directory))
        for path in root.glob('*/*'):
            try:
                if path.is_file():
                    total += path.stat().st_size
            except FileNotFoundError:
                continue
    return total


class TraceBudget:
    """One ledger per store. Caller holds the existing job gate for its lifetime."""

    def __init__(self, store, job):
        self.store = store
        self.job = job
        self.limit = int(os.getenv('CODRAX_TRACE_RESIDENT_BYTES', 200 * 1024**3))
        self.floor = int(os.getenv('CODRAX_TRACE_MIN_FREE_BYTES', 1024**3))
        if self.limit <= 0 or self.floor < 0:
            raise ValueError('invalid version Trace disk limits')
        self.lock = PublicationGate(store.root, 'version-trace-budget')
        self.path = self.lock.path.parent / 'units.json'
        with self.lock.hold():
            units = self._read()
            if self._refresh(units):
                atomic_json(self.path, units)

    def _read(self):
        try:
            return json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {}

    def _refresh(self, units, *, starting=True):
        # A crash releases the job gate. Never probe a live job's partial files.
        changed = False
        for key, row in list(units.items()):
            if row['job'] == self.job and not starting and row['active']:
                continue
            if row['job'] != self.job:
                try:
                    with gate(self.store, row['job']).hold(timeout_seconds=0):
                        size = _physical(row['paths'])
                except TimeoutError:
                    continue
            else:
                size = _physical(row['paths'])
            if row['active'] or size != row['actual'] or not size:
                self._retain(units, key, size)
                changed = True
        return changed

    @staticmethod
    def _retain(units, key, size):
        if size:
            units[key].update(active=False, reserved=size, actual=size)
        else:
            del units[key]

    def reserve(self, key, paths, incoming, check, *, direct=False):
        """Run in submission order, before borrowing any transfer/compute slot."""
        paths = sorted(str(p.absolute()) for p in paths)
        existing = _physical(paths)
        requested = existing + incoming
        start = time.monotonic()
        waiting = False
        refresh_at = start
        while True:
            check()
            with self.lock.hold():
                units = self._read()
                old = units.get(key)
                if old and old['active']:
                    return old['reserved']
                others = [row for k, row in units.items() if k != key]
                used = sum(row['reserved'] for row in others)
                pending = sum(row['reserved'] - row['actual'] for row in others)
                free = _free(paths[0])
                fits = used + requested <= self.limit or not used
                safe = free >= self.floor + pending + requested - existing
                if not incoming or (fits and safe):
                    units[key] = dict(job=self.job, paths=paths, active=True,
                                      reserved=requested, actual=existing)
                    atomic_json(self.path, units)
                    LOG.warning('stage=trace_budget status=admitted job=%s unit=%s reserved_bytes=%d '
                                'total_reserved_bytes=%d limit_bytes=%d exclusive=%s wait_s=%.3f',
                                self.job, key, requested, used + requested, self.limit,
                                requested > self.limit, time.monotonic() - start)
                    return requested
                reason = 'resident_limit' if not fits else 'free_space'
                if not waiting:
                    LOG.warning('stage=trace_budget status=waiting job=%s unit=%s reason=%s '
                                'reserved_bytes=%d required_bytes=%d free_bytes=%d limit_bytes=%d',
                                self.job, key, reason, used, requested, free, self.limit)
                    waiting = True
                active = any(row['active'] for row in others)
                if not active or time.monotonic() >= refresh_at:
                    refresh_at = time.monotonic() + 3
                    if self._refresh(units, starting=False):
                        atomic_json(self.path, units)
                        continue
                # On-demand recovery may hold a compute slot ahead of already
                # prefetched units. It cannot wait for its own ordered tail.
                if direct and any(row['active'] and row['job'] == self.job for row in others):
                    raise WorkbenchError('capacity_exceeded', 507, message=
                        f'On-demand Trace cannot wait for its own units: reserved={used} required={requested}')
                if not active:
                    raise WorkbenchError('capacity_exceeded', 507, message=
                        f'Trace admission blocked by {reason}: retained={used} required={requested} '
                        f'limit={self.limit} free={free} floor={self.floor}')
            time.sleep(.1)

    def extend(self, key, delta):
        # An unknown-length stream must never wait while holding a download slot.
        with self.lock.hold():
            units = self._read()
            used = sum(row['reserved'] for row in units.values())
            pending = sum(row['reserved'] - row['actual'] for row in units.values())
            free = _free(units[key]['paths'][0])
            if free < self.floor + delta or (len(units) > 1 and
                    (used + delta > self.limit or free < self.floor + pending + delta)):
                raise WorkbenchError('capacity_exceeded', 507, message=
                    f'Unknown Trace exceeds shared budget: reserved={used} growth={delta} limit={self.limit}')
            units[key]['reserved'] += delta
            atomic_json(self.path, units)

    def settle(self, key, *, retired=False):
        with self.lock.hold():
            units = self._read()
            if key not in units:
                return
            row = units[key]
            size = _physical(row['paths'])
            previous = row['actual']
            if retired:
                self._retain(units, key, size)
            else:
                row.update(actual=size, reserved=size)
            atomic_json(self.path, units)
            LOG.warning('stage=trace_budget status=%s job=%s unit=%s resident_bytes=%d '
                        'reserved_bytes=%d released_bytes=%d',
                        'retired' if retired else 'downloaded', self.job, key,
                        sum(item['actual'] for item in units.values()),
                        sum(item['reserved'] for item in units.values()), max(0, previous - size))

    def close(self):
        with self.lock.hold():
            units = self._read()
            for key, row in list(units.items()):
                if row['job'] == self.job and row['active']:
                    self._retain(units, key, _physical(row['paths']))
            atomic_json(self.path, units)
