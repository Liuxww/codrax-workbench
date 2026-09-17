import pytest
import perfsage.report_recovery as module


def denied():
    error=PermissionError('simulated Windows sharing denial')
    error.winerror=5
    return error


def test_temporary_windows_denial_retries_atomic_replace(tmp_path,monkeypatch):
    path=tmp_path/'stage.json'; path.write_text('old')
    original=module.os.replace; attempts=[]
    def replace(source,target):
        attempts.append(1)
        assert path.read_text()=='old'
        if len(attempts)<3: raise denied()
        original(source,target)
    monkeypatch.setattr(module.os,'replace',replace)
    monkeypatch.setattr(module.time,'sleep',lambda _:None)
    module.atomic_text(path,'new')
    assert path.read_text()=='new' and len(attempts)==3
    assert not list(tmp_path.glob('*.tmp'))


def test_persistent_denial_preserves_previous_checkpoint(tmp_path,monkeypatch):
    path=tmp_path/'stage.json'; path.write_text('old')
    attempts=[]
    def replace(*_): attempts.append(1); raise denied()
    monkeypatch.setattr(module.os,'replace',replace)
    monkeypatch.setattr(module.time,'sleep',lambda _:None)
    with pytest.raises(PermissionError): module.atomic_text(path,'new')
    assert len(attempts)==6 and path.read_text()=='old'
    assert not list(tmp_path.glob('*.tmp'))


def test_non_windows_permission_failure_is_not_retried(tmp_path,monkeypatch):
    def replace(*_): raise PermissionError('access denied')
    monkeypatch.setattr(module.os,'replace',replace)
    def sleep(_): pytest.fail('not a transient Windows error')
    monkeypatch.setattr(module.time,'sleep',sleep)
    with pytest.raises(PermissionError): module.atomic_text(tmp_path/'stage.json','new')
