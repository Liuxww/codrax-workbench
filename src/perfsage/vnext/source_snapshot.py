"""Input freshness validation shared by admission, resume and tool staging."""
from pathlib import Path
from .importer import digest as file_digest

def _source_snapshot_error(source):
    """Verify that a mutable external path still matches its imported snapshot."""
    if source.get('status') not in ('observed','discovered'):return None
    if source.get('acquisition_ref'):return None  # Validated frozen plan; checked bytes at batch admission.
    if source.get('acquired_ref'):return None  # Published version download: reuse its transfer receipt.
    path=Path(source.get('path',''))
    if not path.is_file():return 'imported source is no longer available: '+str(path)
    if source.get('local_copy_identity'):
        from ..source_identity import validate_identity
        try:validate_identity(path,source['local_copy_identity'])
        except (ValueError,OSError):return 'task-owned Trace copy changed: '+str(path)
        return None
    if source.get('file_identity'):
        from ..source_identity import validate_identity
        try:
            if validate_identity(path,source['file_identity'])!=source.get('sha256'):
                return 'imported immutable source identity key mismatch'
        except (ValueError,OSError):return 'imported immutable source attributes changed: '+str(path)
        return None
    actual=file_digest(path)
    expected=source.get('sha256')
    if expected and actual!=expected:
        return 'imported source content changed: expected %s, got %s' % (expected,actual)
    return None

def _validated_source(source):
    error=_source_snapshot_error(source)
    if error is None:return source
    row=dict(source);row.update(status='failed',error=error,snapshot_validation='changed_or_missing')
    return row
