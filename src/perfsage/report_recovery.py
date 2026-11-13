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


@contextmanager
def prepared_json(path,value,check=lambda:None,**options):
    """One streamed write and sync, yielding only the final rename operation."""
    from .json_stream import utf8_chunks
    with staged_binary(path) as (stream,commit):
        encoder=json.JSONEncoder(**options)
        for chunk in utf8_chunks(value,encoder):
            check()
            if stream.write(chunk)!=len(chunk):raise OSError('short staged JSON write')
        commit.prepare()
        yield commit.publish


def fenced_json(path,value,guard,check=lambda:None,**options):
    with prepared_json(path,value,check,**options) as publish:
        with guard():check();publish()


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

    The caller receives a private stream and a one-shot commit function. Legacy
    commit() syncs and replaces. Fenced callers call commit.prepare() outside
    their gate, then commit.publish() inside; the same bytes are never rewritten.
    An exception before commit or an uncommitted context leaves the old target intact.
    """
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    fd,temporary=tempfile.mkstemp(prefix=path.name+'.',suffix='.tmp',dir=str(path.parent))
    try:
        with os.fdopen(fd,'w+b') as stream:
            def prepare():
                if not stream.closed:
                    stream.flush();os.fsync(stream.fileno());stream.close()
            def commit():
                if stream.closed:raise ValueError('staged file is already closed')
                prepare()
                _replace_prepared(temporary,path)
            def publish():
                if not stream.closed:raise ValueError('staged file is not prepared')
                _replace_prepared(temporary,path)
            commit.prepare=prepare
            commit.publish=publish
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
