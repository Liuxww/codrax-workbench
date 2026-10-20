from types import SimpleNamespace
import pytest
from perfsage.workbench import operations
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.storage import Store


def test_budget_above_eight_gib_uses_actual_target_free_space(tmp_path,monkeypatch):
    required=9*1024**3;events=[]
    monkeypatch.setattr(operations.shutil,'disk_usage',lambda path:SimpleNamespace(free=20*1024**3))
    operations._check_disk_space(tmp_path,required,code='backup_disk_space_insufficient',progress=events.append,files=4000)
    assert events==[dict(phase='capacity',bytes=required,free_bytes=20*1024**3,files=4000)]


def test_insufficient_disk_explains_required_available_and_target(tmp_path,monkeypatch):
    monkeypatch.setattr(operations.shutil,'disk_usage',lambda path:SimpleNamespace(free=1024**3))
    with pytest.raises(WorkbenchError) as error:
        operations._check_disk_space(tmp_path,2*1024**3,code='backup_disk_space_insufficient',files=7)
    assert error.value.code=='backup_disk_space_insufficient'
    assert 'required 2.00 GiB, available 1.00 GiB, files 7' in str(error.value)
    assert str(tmp_path) in str(error.value)


def test_backup_low_disk_creates_no_partial_archive(tmp_path,monkeypatch):
    store=Store(tmp_path/'workspace').initialize();archive=tmp_path/'backup.zip'
    monkeypatch.setattr(operations.shutil,'disk_usage',lambda path:SimpleNamespace(free=0))
    with pytest.raises(WorkbenchError,match='backup_disk_space_insufficient'):operations.backup(store,archive)
    assert not archive.exists()


def test_restore_checks_expanded_size_and_cleans_staging(tmp_path,monkeypatch):
    store=Store(tmp_path/'workspace').initialize();archive=tmp_path/'backup.zip'
    operations.backup(store,archive)
    monkeypatch.setattr(operations.shutil,'disk_usage',lambda path:SimpleNamespace(free=0))
    with pytest.raises(WorkbenchError,match='restore_disk_space_insufficient'):operations.restore(archive,tmp_path/'restored')
    assert not (tmp_path/'restored').exists()
    assert not list(tmp_path.glob('perfsage-restore-*'))


def test_file_count_limit_is_reported_separately(tmp_path,monkeypatch):
    store=Store(tmp_path/'workspace').initialize()
    monkeypatch.setattr(operations,'MAX_BACKUP_FILES',0)
    with pytest.raises(WorkbenchError,match='files 1, limit 0') as error:
        operations.backup(store,tmp_path/'backup.zip')
    assert error.value.code=='backup_file_count_exceeded'
