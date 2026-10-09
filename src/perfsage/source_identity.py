"""Explicit immutable-file identities, distinct from content checksums."""
import hashlib
import json
from pathlib import Path

KIND='immutable_shared/1'


def fingerprint(info):
    return [info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns]


def immutable_identity(path,namespace,expected):
    payload=dict(kind=KIND,path=str(Path(path).resolve()),namespace=namespace,fingerprint=list(expected))
    payload['key']=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    return payload


def validate_identity(path,identity):
    if not isinstance(identity,dict) or identity.get('kind')!=KIND:
        raise ValueError('invalid immutable source identity')
    actual=immutable_identity(path,identity.get('namespace'),fingerprint(Path(path).stat()))
    if actual!=identity:raise ValueError('immutable source attributes changed')
    return identity['key']
