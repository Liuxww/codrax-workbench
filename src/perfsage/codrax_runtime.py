"""Shared CLI time budgets and best-effort invocation telemetry."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
import hashlib
from pathlib import Path
import time
from collections import deque
from threading import Lock


# Two independent CLI calls per endpoint within one analysis run.
ENDPOINT_CONCURRENCY = 2
MAX_INVOCATION_TIMEOUT_SECONDS = 4500


def invocation_environment():
    """Workbench uses explicit output paths for all agent replies."""
    return dict(os.environ,CODRAX_DISABLE_OUTPUT_DUMP='1')


def invocation_timeout_seconds(limit=None):
    """Freeze one CLI budget in Beijing time; retain tighter caller deadlines."""
    hour = datetime.now(timezone(timedelta(hours=8))).hour
    seconds = MAX_INVOCATION_TIMEOUT_SECONDS if 9 <= hour < 22 else 3600
    return seconds if limit is None else min(seconds, limit)


def progress_path(directory, endpoint_id):
    key = hashlib.sha256(endpoint_id.encode('utf-8')).hexdigest()[:24]
    return directory / ('codrax-progress-' + key + '.json')


def retained_progress_path(directory, endpoint_id):
    """Small monitoring results live outside the disposable invocation folder."""
    return progress_path(directory.parent/'codrax-metrics',endpoint_id) if directory.name=='codrax' else progress_path(directory,endpoint_id)


class EndpointProgress:
    """Bounded per-worker telemetry; failures never affect execution results."""
    def __init__(self, directory, endpoint_id):
        self.endpoint_id = endpoint_id
        self.path = progress_path(directory, endpoint_id)
        self.retained_path = retained_progress_path(directory, endpoint_id)
        self.started = time.time()
        self.successful = self.failed = 0
        self.recent = deque(maxlen=61)
        self.owner = None
        self.ancestors = []
        self.lock = Lock()
        try:
            import psutil
            self.owner = dict(pid=os.getpid(), start_identity=format(psutil.Process(os.getpid()).create_time(), '.6f'))
            for parent in psutil.Process(os.getpid()).parents()[:16]:
                self.ancestors.append(dict(pid=parent.pid,start_identity=format(parent.create_time(),'.6f')))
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
                         failed=self.failed, recent=list(self.recent),ancestors=self.ancestors)
            temporary.write_text(json.dumps(value), encoding='utf-8')
            os.replace(str(temporary), str(self.path))
            if self.retained_path!=self.path:
                self.retained_path.resolve().relative_to(self.path.parent.parent.resolve())
                self.retained_path.parent.mkdir(parents=True,exist_ok=True)
                retained_temporary=self.retained_path.with_suffix('.tmp')
                retained_temporary.write_text(json.dumps(value),encoding='utf-8')
                os.replace(str(retained_temporary),str(self.retained_path))
        except Exception:
            try: temporary.unlink()
            except OSError: pass
            if 'retained_temporary' in locals():
                try:retained_temporary.unlink()
                except OSError:pass


@contextmanager
def running(directory, endpoint, pid):
    if not isinstance(pid,int) or isinstance(pid,bool) or pid<=0:
        yield
        return
    monitor_directory=os.environ.get('PERFSAGE_CODRAX_INVOCATIONS_DIR')
    target=(Path(monitor_directory)/f'{pid}.json' if monitor_directory else directory/'codrax-runtime.json')
    temporary=target.with_suffix('.tmp')
    written=False
    try:
        try:
            import psutil
            identity=format(psutil.Process(pid).create_time(),'.6f')
            if monitor_directory:target.parent.mkdir(parents=True,exist_ok=True)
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
