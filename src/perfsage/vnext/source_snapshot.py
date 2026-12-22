"""Input availability checks shared by admission, resume and tool staging."""
import errno
import logging
import os
from pathlib import Path
import sys

def _source_location_error(path,identity):
    try:
        if not path.is_file():return 'imported source is no longer available: '+str(path)
        if identity.get('path') and path.resolve()!=Path(identity['path']):
            return 'imported source path is outside its registered location: '+str(path)
    except OSError as exc:
        if exc.errno!=errno.EMFILE:raise
        if sys.platform=='linux':
            import resource
            try:opened=len(os.listdir('/proc/self/fd'))-1
            except OSError:opened='unavailable'
            logging.getLogger('perfsage.vnext').error(
                'stage=source_location pid=%d open_fds=%s soft_limit=%d path=%s error=%s',
                os.getpid(),opened,resource.getrlimit(resource.RLIMIT_NOFILE)[0],path,exc)
        return 'imported source location check failed: %s: %s'%(path,exc)
    return None

def _source_snapshot_error(source, *, probe_readable=True):
    """Check availability without rereading content or comparing file attributes."""
    if source.get('status') not in ('observed','discovered'):return None
    if source.get('acquisition_ref'):return None  # Validated frozen plan; checked bytes at batch admission.
    if source.get('acquired_ref'):return None  # Published version download: reuse its transfer receipt.
    path=Path(source.get('path',''))
    identity=source.get('local_copy_identity') or source.get('file_identity') or {}
    error=_source_location_error(path,identity)
    if error or not probe_readable:return error
    try:
        with path.open('rb'):pass
    except OSError as exc:return 'imported source is not readable: %s: %s'%(path,exc)
    return None
