"""Per-attempt role counts. No task data, database writes or per-call file I/O."""
from contextlib import contextmanager
import logging
import mmap
from struct import Struct
from threading import Lock

from .job_progress import progress_directory


ROLES = ('main', 'operation', 'version')
COUNTS = Struct('<III')


@contextmanager
def observe_model_calls(root, job_id, attempt, settings):
    """Bind one writer to the worker's runtime model settings, including its threads."""
    if not settings or not settings.get('enabled'):
        yield settings
        return
    try:
        directory = progress_directory(root, job_id, attempt)
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / 'agent-calls.bin').open('w+b') as file:
            file.truncate(COUNTS.size)
            page = mmap.mmap(file.fileno(), COUNTS.size)
    except (OSError, ValueError):
        logging.getLogger(__name__).warning('stage=agent_activity status=unavailable', exc_info=True)
        yield settings
        return
    counts = dict.fromkeys(ROLES, 0)
    lock = Lock()

    def change(role, delta):
        with lock:
            counts[role] += delta
            page[:] = COUNTS.pack(*counts.values())

    @contextmanager
    def observe(role):
        change(role, 1)
        try:
            yield
        finally:
            change(role, -1)

    with page:
        yield dict(settings, _observe_role=observe)


def read_model_calls(root, job_id, attempt):
    path = progress_directory(root, job_id, attempt) / 'agent-calls.bin'
    try:
        with path.open('rb') as file, mmap.mmap(file.fileno(), COUNTS.size, access=mmap.ACCESS_READ) as page:
            return dict(zip(ROLES, COUNTS.unpack(page)))
    except (OSError, ValueError):
        return None
