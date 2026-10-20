"""File fingerprints keep the same meaning for paths and opened handles."""
from types import SimpleNamespace
import os
from perfsage import source_identity
from perfsage.workbench.inputs import _hash


def test_windows_creation_time_survives_python_ctime_transition(monkeypatch):
    monkeypatch.setattr(source_identity,'os',SimpleNamespace(name='nt'))
    path=SimpleNamespace(st_dev=1,st_ino=2,st_size=3,st_mtime_ns=4,st_ctime_ns=5,st_birthtime_ns=5)
    handle=SimpleNamespace(**dict(vars(path),st_ctime_ns=9))
    assert source_identity.fingerprint(path)==source_identity.fingerprint(handle)==[1,2,3,4,5]


def test_posix_keeps_change_time_not_birth_time(monkeypatch):
    monkeypatch.setattr(source_identity,'os',SimpleNamespace(name='posix'))
    info=SimpleNamespace(st_dev=1,st_ino=2,st_size=3,st_mtime_ns=4,st_ctime_ns=9,st_birthtime_ns=5)
    assert source_identity.fingerprint(info)==[1,2,3,4,9]


def test_renamed_file_hash_agrees_with_opened_handle(tmp_path):
    import hashlib
    file=tmp_path/'temporary.part';file.write_bytes(b'payload')
    target=tmp_path/'published.ftrace';file.rename(target)
    expected=source_identity.fingerprint(target.stat())
    with target.open('rb') as stream:assert source_identity.fingerprint(os.fstat(stream.fileno()))==expected
    assert _hash(target,expected,lambda:False)==hashlib.sha256(b'payload').hexdigest()
