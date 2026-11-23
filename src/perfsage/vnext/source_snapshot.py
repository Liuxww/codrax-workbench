"""Input availability checks shared by admission, resume and tool staging."""
from pathlib import Path

def _source_location_error(path,identity):
    if not path.is_file():return 'imported source is no longer available: '+str(path)
    if identity.get('path') and path.resolve()!=Path(identity['path']):
        return 'imported source path is outside its registered location: '+str(path)
    return None

def _source_snapshot_error(source):
    """Check availability without rereading content or comparing file attributes."""
    if source.get('status') not in ('observed','discovered'):return None
    if source.get('acquisition_ref'):return None  # Validated frozen plan; checked bytes at batch admission.
    if source.get('acquired_ref'):return None  # Published version download: reuse its transfer receipt.
    path=Path(source.get('path',''))
    identity=source.get('local_copy_identity') or source.get('file_identity') or {}
    error=_source_location_error(path,identity)
    if error:return error
    try:
        with path.open('rb'):pass
    except OSError as exc:return 'imported source is not readable: %s: %s'%(path,exc)
    return None


def _validated_source(source):
    error=_source_snapshot_error(source)
    if error is None:return source
    row=dict(source);row.update(status='failed',error=error,snapshot_validation='changed_or_missing')
    return row
