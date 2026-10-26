"""Per-task filesystem publication exclusion, independent of SQLite writers."""
from contextlib import contextmanager
from pathlib import Path
from threading import RLock, local
from time import monotonic, sleep
import os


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
            self.path.parent.mkdir(parents=True,exist_ok=True)
            with self.path.open('a+b') as stream:
                if self.path.stat().st_size==0:stream.write(b'0');stream.flush()
                deadline=monotonic()+timeout_seconds
                while True:
                    try:
                        stream.seek(0)
                        if os.name=='nt':
                            import msvcrt
                            msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
                        else:
                            import fcntl
                            fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                        break
                    except OSError as exc:
                        if monotonic()>=deadline:
                            raise TimeoutError(
                                f'task publication lock timed out: path={self.path} '
                                f'timeout_seconds={timeout_seconds}'
                            ) from exc
                        sleep(.02)
                self.state.active=True
                try:yield
                finally:
                    self.state.active=False
                    stream.seek(0)
                    if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
                    else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
