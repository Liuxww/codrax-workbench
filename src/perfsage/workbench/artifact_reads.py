"""File stamps and bounded, process-local caching for published results."""
from collections import OrderedDict
from concurrent.futures import Future
from stat import S_ISREG
from threading import Lock

from .contracts import WorkbenchError


class ArtifactReadCache:
    def __init__(self, max_entries=32):
        self.max_entries = max_entries
        self._lock = Lock()
        self._results = OrderedDict()
        self._pending = {}

    def get(self, key, compute=None, *, retain=True):
        with self._lock:
            if key in self._results:
                self._results.move_to_end(key)
                return self._results[key]
            if compute is None:
                return None
            pending = self._pending.get(key)
            if pending is None:
                future = self._pending[key] = Future()
        if pending is not None:
            return pending.result()

        try:
            result = compute()
        except BaseException as error:
            future.set_exception(error)
            raise
        else:
            if retain:
                with self._lock:
                    self._results[key] = result
                    if len(self._results) > self.max_entries:
                        self._results.popitem(last=False)
            future.set_result(result)
            return result
        finally:
            with self._lock:
                del self._pending[key]


def file_stamp(path):
    stat = path.stat()
    if not S_ISREG(stat.st_mode):
        raise WorkbenchError('artifact_changed', 409)
    return stat.st_size, stat.st_mtime_ns


def record_stamp(db, artifact_id, path, sha256, stamp):
    db.execute('INSERT OR REPLACE INTO artifact_file_stamps VALUES(?,?,?,?,?)',
               (artifact_id, str(path), sha256, *stamp))


def verify_content(store, artifact, path, identity, cancelled=None):
    """Share a digest between the card and index checks of the same file generation."""
    from .artifacts import _digest
    from .report_index import file_identity
    def verify():
        if _digest(path, cancelled=cancelled) != artifact['sha256'] or file_identity(path) != identity:
            raise WorkbenchError('artifact_changed', 409)
    key = ('content', artifact['id'], str(path), artifact['sha256'], *identity)
    store.artifact_reads.get(key, verify)


def verified_file(store, artifact, *, db=None, cancelled=None):
    from .artifacts import _controlled
    from .report_index import file_identity

    path = _controlled(store, artifact['project_id'], artifact['path'], db=db)
    observed = file_stamp(path)
    artifact_key = (artifact['id'], artifact['path'], artifact['sha256'])

    def registered_stamp(connection):
        row = connection.execute('SELECT size,mtime_ns FROM artifact_file_stamps '
                                 'WHERE artifact_id=? AND path=? AND sha256=?', artifact_key).fetchone()
        return tuple(row) if row else None

    if db is None:
        with store.db() as connection:
            expected = registered_stamp(connection)
    else:
        expected = registered_stamp(db)
    if expected != observed:
        identity = file_identity(path)
        verify_content(store, artifact, path, identity, cancelled)
        with store.db(write=True, cancelled=cancelled) as writer:
            if file_identity(path) != identity:
                raise WorkbenchError('artifact_changed', 409)
            observed = tuple(identity[2:4])
            saved = writer.execute('INSERT OR REPLACE INTO artifact_file_stamps '
                                   'SELECT id,path,sha256,?,? FROM artifacts '
                                   "WHERE id=? AND path=? AND sha256=? AND state='published'",
                                   (*observed, *artifact_key))
            if not saved.rowcount:
                raise WorkbenchError('artifact_changed', 409)
    return path, (*artifact_key, *observed)
