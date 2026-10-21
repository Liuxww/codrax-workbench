"""Atomic persistence used by console checkpoints and report publication."""
import json
import os
from pathlib import Path
import tempfile
import logging
import time
from contextlib import contextmanager

LOGGER=logging.getLogger(__name__)


def atomic_text(path, text):
    return _atomic_write(path,lambda stream:stream.write(text))


def atomic_json(path, value, **options):
    """Keep formatted output without materializing a second full result string."""
    return _atomic_write(path,lambda stream:json.dump(value,stream,**options))


def atomic_binary(path, write):
    """Publish bytes supplied to a private stream under the same atomic gate."""
    return _atomic_write(path, write, binary=True)


def _replace_prepared(temporary, path):
    # Readers/virus scanners on Windows can briefly deny delete sharing.
    for attempt in range(6):
        try:
            os.replace(temporary, path)
            return
        except PermissionError as exc:
            if getattr(exc, 'winerror', None) not in (5, 32, 33) or attempt == 5:
                raise
            LOGGER.warning('stage=checkpoint_write event=replace_retry path=%s attempt=%d winerror=%s',
                           path, attempt + 1, exc.winerror)
            time.sleep(0.05 * (2 ** attempt))


@contextmanager
def staged_binary(path):
    """Encode before taking a publication gate, then commit the same file.

    The caller receives a private stream and a one-shot commit function. Commit
    flushes and fsyncs before closing/replacing under the caller's ownership gate.
    An exception before commit or an uncommitted context leaves the old target intact.
    """
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,temporary=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=str(path.parent))
    try:
        with os.fdopen(fd,'w+b') as stream:
            def commit():
                if stream.closed:raise ValueError('staged file is already closed')
                stream.flush();os.fsync(stream.fileno());stream.close()
                _replace_prepared(temporary,path)
            yield stream,commit
    finally:
        if os.path.exists(temporary):os.unlink(temporary)


def _atomic_write(path, write, *, binary=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        options={} if binary else {'encoding':'utf-8'}
        with os.fdopen(fd, 'wb' if binary else 'w', **options) as stream:
            write(stream)
            stream.flush()
            os.fsync(stream.fileno())
        _replace_prepared(temporary,path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
