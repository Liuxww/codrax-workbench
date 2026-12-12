"""Per-task filesystem publication exclusion, independent of SQLite writers."""
from contextlib import contextmanager
from pathlib import Path
from threading import RLock, local
from time import monotonic, sleep
import errno
import os
from ..stage_cache_vnext import _native_path

if os.name=='nt':
    import msvcrt
    _BUSY=errno.EACCES
else:
    import fcntl
    _BUSY=errno.EWOULDBLOCK


def _lock_conflict(stream):
    """Take the lock or return the OS contention error for the caller's wait policy."""
    stream.seek(0)
    try:
        if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        else:fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno!=_BUSY:raise
        return exc


def open_slot(path):
    """Return an owned slot, or None only if another process holds it."""
    stream=path.open('a+b')
    try:
        if _lock_conflict(stream) is not None:
            stream.close()
            return None
        # Initialize only after locking. The parser writes its PID after byte 0.
        if stream.seek(0,2)==0:
            stream.write(b'0')
            stream.flush()
        return stream
    except BaseException:
        stream.close()
        raise


class PublicationGate:
    def __init__(self,workspace,run_id,*,filename='publication.lock'):
        if not filename or Path(filename).name!=filename:raise ValueError('invalid task lock filename')
        self.path=Path(workspace)/run_id/filename
        self.mutex=RLock()
        self.state=local()

    @contextmanager
    def hold(self,*,timeout_seconds=120):
        with self.mutex:
            if getattr(self.state,'active',False):
                yield
                return
            path=Path(_native_path(self.path))
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open('a+b') as stream:
                # Both flock and Windows byte-range locks support an empty
                # file. Initializing a sentinel races with a concurrent lock
                # owner and can itself fail with EACCES on Windows.
                deadline=monotonic()+timeout_seconds
                while (conflict:=_lock_conflict(stream)) is not None:
                    if monotonic()>=deadline:
                        raise TimeoutError(
                            f'task publication lock timed out: path={self.path} '
                            f'timeout_seconds={timeout_seconds}'
                        ) from conflict
                    sleep(.02)
                self.state.active=True
                try:yield
                finally:
                    self.state.active=False
                    stream.seek(0)
                    if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
                    else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
