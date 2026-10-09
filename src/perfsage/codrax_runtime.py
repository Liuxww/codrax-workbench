"""Best-effort invocation telemetry; never part of analysis or cache decisions."""
from contextlib import contextmanager
import json
import os
import hashlib
import time
from collections import deque
from threading import Lock


# Two independent CLI calls per endpoint within one analysis run.
ENDPOINT_CONCURRENCY = 2


def progress_path(directory, endpoint_id):
    key = hashlib.sha256(endpoint_id.encode('utf-8')).hexdigest()[:24]
    return directory / ('codrax-progress-' + key + '.json')


class EndpointProgress:
    """Bounded per-worker telemetry; failures never affect execution results."""
    def __init__(self, directory, endpoint_id):
        self.endpoint_id = endpoint_id
        self.path = progress_path(directory, endpoint_id)
        self.started = time.time()
        self.successful = self.failed = 0
        self.recent = deque(maxlen=61)
        self.owner = None
        self.lock = Lock()
        try:
            import psutil
            self.owner = dict(pid=os.getpid(), start_identity=format(psutil.Process(os.getpid()).create_time(), '.6f'))
        except Exception:
            pass
        self._save()

    def finished(self, status):
        with self.lock:
            self._finished(status)

    def _finished(self, status):
        try:
            if status == 'succeeded':
                self.successful += 1
                second = int(time.time())
                if self.recent and self.recent[-1][0] == second:
                    self.recent[-1][1] += 1
                else:
                    self.recent.append([second, 1])
            elif status == 'failed':
                self.failed += 1
            self._save()
        except Exception:
            pass

    def _save(self):
        if self.owner is None:
            return
        temporary = self.path.with_suffix('.tmp')
        try:
            value = dict(schema=1, endpoint_id=self.endpoint_id, owner=self.owner,
                         started_at=self.started, updated_at=time.time(), successful=self.successful,
                         failed=self.failed, recent=list(self.recent))
            temporary.write_text(json.dumps(value), encoding='utf-8')
            os.replace(str(temporary), str(self.path))
        except Exception:
            try: temporary.unlink()
            except OSError: pass


@contextmanager
def running(directory, endpoint, pid):
    if not isinstance(pid,int) or isinstance(pid,bool) or pid<=0:
        yield
        return
    target=directory/'codrax-runtime.json';temporary=directory/'codrax-runtime.tmp'
    written=False
    try:
        try:
            import psutil
            identity=format(psutil.Process(pid).create_time(),'.6f')
            temporary.write_text(json.dumps(dict(schema=1,endpoint_id=endpoint['id'],pid=pid,start_identity=identity)),encoding='utf-8')
            os.replace(str(temporary),str(target));written=True
        except (ImportError,OSError,KeyError):pass
        except Exception:
            # Process disappearance/permission failures must not change results.
            pass
        yield
    finally:
        for path in ([target,temporary] if written else [temporary]):
            try:path.unlink()
            except OSError:pass
