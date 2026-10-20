"""Atomic persistence used by console checkpoints and report publication."""
import json
import os
from pathlib import Path
import tempfile
import logging
import time

LOGGER=logging.getLogger(__name__)


def atomic_text(path, text):
    return _atomic_write(path,lambda stream:stream.write(text))


def atomic_json(path, value, **options):
    """Keep formatted output without materializing a second full result string."""
    return _atomic_write(path,lambda stream:json.dump(value,stream,**options))


def atomic_binary(path, write):
    """Publish bytes supplied to a private stream under the same atomic gate."""
    return _atomic_write(path, write, binary=True)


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
        # Windows readers/virus scanners can briefly hold the destination
        # without delete sharing. Retry the atomic replacement, never truncate
        # the previous checkpoint or treat a persistent denial as success.
        for attempt in range(6):
            try:
                os.replace(temporary, path)
                break
            except PermissionError as exc:
                if getattr(exc, 'winerror', None) not in (5, 32, 33) or attempt == 5:
                    raise
                LOGGER.warning('stage=checkpoint_write event=replace_retry path=%s attempt=%d winerror=%s',
                               path, attempt + 1, exc.winerror)
                time.sleep(0.05 * (2 ** attempt))
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
