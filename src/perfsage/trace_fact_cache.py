"""Durable raw Trace facts, isolated by source version/date and guarded per Trace.

No analysis decisions are stored here. File locks cover extraction, not merely
publication, so another worker waits and then reads the first worker's result.
"""
from contextlib import contextmanager
import errno
import hashlib
import json
import logging
import math
import os
from pathlib import Path
from threading import Lock, RLock
import time
from weakref import WeakValueDictionary

from .report_recovery import atomic_text, _default

LOGGER = logging.getLogger('perfsage.pipeline')
_LOCKS = WeakValueDictionary()
_LOCKS_GUARD = Lock()
SCHEMA = 'provider_trace_facts/1'


def _encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, default=_default)


def _digest(value):
    return hashlib.sha256(_encode(value).encode('utf-8')).hexdigest()


def cache_options(output, run_id, sides, config=None):
    from .config import DEFAULT_CONFIG_PATH, PROJECT_ROOT, load_config
    if config is None:
        config = load_config(DEFAULT_CONFIG_PATH).get('trace_fact_cache', {}) if DEFAULT_CONFIG_PATH.exists() else {}
    if not isinstance(config, dict):
        raise ValueError('trace_fact_cache must be an object')
    directory = config.get('directory')
    if directory is not None and not isinstance(directory, str):
        raise ValueError('trace_fact_cache.directory must be a path string')
    root = Path(directory) if directory else Path(output)/'trace_fact_cache'
    if not root.is_absolute():
        root = (PROJECT_ROOT/root) if directory else root.resolve()
    sources = {}
    for side in sides:
        values = config.get(side, {})
        if not isinstance(values, dict):
            raise ValueError('trace_fact_cache.'+side+' must be an object')
        parts = {}
        for field in ('test_version', 'test_date'):
            value = values.get(field, '')
            if not isinstance(value, str):
                raise ValueError('trace_fact_cache.'+side+'.'+field+' must be a string')
            parts[field] = value.strip()
        if all(parts.values()):
            sources[side] = parts
        else:
            # Source selection is opaque. A case name or Trace ID alone is not
            # permission to reuse facts from a different version/date.
            sources[side] = {'run_id': run_id}
            LOGGER.warning('stage=trace_cache status=run_only side=%s '
                'reason=test_version_or_test_date_missing action=configure_trace_fact_cache_for_cross_run_reuse', side)
    return dict(root=str(root.resolve()), sources=sources)


class TraceFactCache:
    def __init__(self, root, sources, *, lock_timeout_seconds=1800, heartbeat_seconds=30):
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0
               for v in (lock_timeout_seconds, heartbeat_seconds)):
            raise ValueError('Trace cache lock timeout and heartbeat must be positive finite numbers')
        self.root = Path(root).resolve()
        if os.name == 'nt':
            # Cache identities add path components under potentially deep run
            # directories. Python 3.8 still needs extended Windows paths here.
            text = str(self.root)
            if not text.startswith('\\\\?\\'):
                self.root = Path('\\\\?\\UNC\\'+text[2:] if text.startswith('\\\\') else '\\\\?\\'+text)
        self.sources = dict(sources)
        self.lock_timeout_seconds = lock_timeout_seconds
        self.heartbeat_seconds = heartbeat_seconds

    def _identity(self, side, trace_id):
        if side not in self.sources:
            raise ValueError('Trace cache source identity missing for '+str(side))
        return [SCHEMA, side, self.sources[side], str(trace_id)]

    def _directory(self, side, trace_id):
        identity = self._identity(side, trace_id)
        return self.root/_digest(identity[:-1])[:32]/_digest(identity[-1])[:32]

    def _path(self, side, trace_id, kind, key):
        return self._directory(side, trace_id)/(kind+'-'+_digest(key)[:32]+'.json')

    def get(self, side, trace_id, kind, key, validate):
        path = self._path(side, trace_id, kind, key)
        try:
            raw = path.read_text(encoding='utf-8')
        except FileNotFoundError:
            return None
        try:
            record = json.loads(raw)
            if record['identity'] != self._identity(side, trace_id)+[kind, key]:
                raise ValueError('cached source identity mismatch')
            payload = record['payload']
            if record['checksum'] != _digest(payload):
                raise ValueError('cached facts checksum mismatch')
            return validate(payload)
        except (KeyError, TypeError, ValueError) as exc:
            LOGGER.warning('stage=trace_cache status=invalid path=%s error_type=%s action=reextract',
                           path, type(exc).__name__)
            return None

    def put(self, side, trace_id, kind, key, payload):
        path = self._path(side, trace_id, kind, key)
        try:
            atomic_text(path, _encode(dict(identity=self._identity(side, trace_id)+[kind, key],
                                          checksum=_digest(payload), payload=payload)))
        except Exception:
            LOGGER.exception('stage=trace_cache status=failed path=%s action=check_cache_write_access', path)
            raise

    @contextmanager
    def trace_lock(self, side, trace_id):
        path = self._directory(side, trace_id)/'trace.lock'
        path.parent.mkdir(parents=True, exist_ok=True)
        with _LOCKS_GUARD:
            local = _LOCKS.get(str(path.resolve()))
            if local is None:
                local = RLock()
                _LOCKS[str(path.resolve())] = local
        started, notified = time.monotonic(), float('-inf')

        def waiting():
            nonlocal notified
            now = time.monotonic()
            if now-started >= self.lock_timeout_seconds:
                raise TimeoutError('Trace cache extraction lock timed out: '+str(path))
            if now-notified >= self.heartbeat_seconds:
                LOGGER.info('stage=trace_cache event=heartbeat status=waiting side=%s trace_id=%s elapsed_ms=%.1f',
                            side, trace_id, (now-started)*1000)
                notified = now

        while not local.acquire(timeout=.1):
            waiting()
        try:
            with path.open('a+b') as stream:
                # Windows byte-range locking requires at least one byte.
                if stream.seek(0, os.SEEK_END) == 0:
                    stream.write(b'0')
                    stream.flush()
                locked = False
                try:
                    while not locked:
                        try:
                            if os.name == 'nt':
                                import msvcrt
                                stream.seek(0)
                                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                            else:
                                import fcntl
                                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                            locked = True
                        except OSError as exc:
                            if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                                raise
                            waiting()
                            time.sleep(.1)
                    yield
                finally:
                    if locked:
                        if os.name == 'nt':
                            import msvcrt
                            stream.seek(0)
                            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                        else:
                            import fcntl
                            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            local.release()
