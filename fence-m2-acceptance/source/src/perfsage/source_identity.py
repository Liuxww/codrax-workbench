"""Explicit immutable-file identities, distinct from content checksums."""
import hashlib
import json
import os
from pathlib import Path

KIND='immutable_shared/1'
LOCAL_KIND='immutable_local/1'


def fingerprint(info):
    # Windows ctime historically means creation time. Python 3.12 exposes
    # birthtime explicitly; handle fstat may already expose change time as ctime.
    timestamp=getattr(info,'st_birthtime_ns',info.st_ctime_ns) if os.name=='nt' else info.st_ctime_ns
    return [info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,timestamp]


def immutable_identity(path,namespace,expected,*,kind=KIND):
    if kind not in (KIND,LOCAL_KIND):raise ValueError('invalid immutable source kind')
    return _identity(str(Path(path).resolve()),namespace,expected,kind=kind)


def _identity(resolved_path,namespace,expected,*,kind=KIND):
    payload=dict(kind=kind,path=resolved_path,namespace=namespace,fingerprint=list(expected))
    payload['key']=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return payload


def validate_identity(path,identity):
    return validate_identity_with_stat(path,identity)[0]


def validate_identity_with_stat(path,identity):
    """Validate once and return the same stat used by the identity check."""
    if not isinstance(identity,dict) or identity.get('kind') not in (KIND,LOCAL_KIND):
        raise ValueError('invalid immutable source identity')
    resolved=Path(path).resolve()
    info=resolved.stat()
    actual=_identity(str(resolved),identity.get('namespace'),fingerprint(info),kind=identity['kind'])
    if actual!=identity:raise ValueError('immutable source attributes changed')
    return identity['key'],info
