from io import BytesIO
from threading import Event,Thread
import pytest
from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.repository import DurableTaskRepository
from perfsage.runtime.source_lifetime import ManagedSources,key


def setup(tmp_path):
    objects=LocalArtifactStore(tmp_path/'objects')
    repository=DurableTaskRepository(SQLiteDatabase(tmp_path/'state.sqlite')).initialize()
    return objects,repository,ManagedSources(repository,objects)


def test_preparation_pin_blocks_collection_and_legacy_alias_is_separate(tmp_path):
    objects,repository,lifecycle=setup(tmp_path)
    ref=lifecycle.create(BytesIO(b'trace'),access_domain='project',owner='prepare:first')
    alias=objects.put(BytesIO(b'trace'),schema_version='result/1',access_domain='project')
    assert lifecycle.collect()==0
    with repository.database.transaction(write=True) as db:db.execute("UPDATE runtime_input_owner SET state='released'")
    assert lifecycle.collect()==1 and lifecycle.collect()==0
    assert not objects.local_read_path(ref,access_domain='project').exists()
    assert objects.local_read_path(alias,access_domain='project').read_bytes()==b'trace'


def test_delete_is_outside_sql_writer_and_failure_retries(tmp_path,monkeypatch):
    objects,repository,lifecycle=setup(tmp_path)
    ref=lifecycle.create(BytesIO(b'trace'),access_domain='project',owner='prepare:first')
    with repository.database.transaction(write=True) as db:db.execute("UPDATE runtime_input_owner SET state='released'")
    original=objects.delete_managed_input;attempts=[]
    def remove(ref):
        with repository.database.transaction(write=True) as db:db.execute("UPDATE runtime_task SET revision=revision")
        attempts.append(1)
        if len(attempts)==1:raise OSError('temporary failure')
        return original(ref)
    monkeypatch.setattr(objects,'delete_managed_input',remove)
    with pytest.raises(OSError):lifecycle.collect()
    assert objects.local_read_path(ref,access_domain='project').exists()
    assert lifecycle.collect()==1


def test_reuse_pins_existing_bytes_without_uploading_and_rejects_collected_ref(tmp_path):
    objects,repository,lifecycle=setup(tmp_path)
    ref=lifecycle.create(BytesIO(b'trace'),access_domain='project',owner='prepare:first')
    assert lifecycle.reuse(ref,access_domain='project',owner='prepare:second')==ref
    with repository.database.transaction(write=True) as db:
        db.execute("UPDATE runtime_input_owner SET state='released' WHERE owner_id='prepare:first'")
    assert lifecycle.collect()==0
    with repository.database.transaction(write=True) as db:
        db.execute("UPDATE runtime_input_owner SET state='released' WHERE owner_id='prepare:second'")
    assert lifecycle.collect()==1
    from perfsage.runtime.repository import Conflict
    with pytest.raises(Conflict,match='reacquire'):lifecycle.reuse(ref,access_domain='project',owner='prepare:third')


def test_late_gc_snapshot_cannot_delete_reuploaded_pinned_input(tmp_path):
    objects,repository,old=setup(tmp_path);fresh=ManagedSources(repository,objects)
    ref=old.create(BytesIO(b'trace'),access_domain='project',owner='prepare:first')
    with repository.database.transaction(write=True) as db:db.execute("UPDATE runtime_input_owner SET state='released'")
    entered=Event();resume=Event();original=old._guard
    from contextlib import contextmanager
    @contextmanager
    def delayed(ref):
        entered.set();assert resume.wait(10)
        with original(ref):yield
    old._guard=delayed
    outcome=[]
    thread=Thread(target=lambda:outcome.append(old.collect()));thread.start();assert entered.wait(10)
    assert fresh.collect()==1
    fresh.create(BytesIO(b'trace'),access_domain='project',owner='prepare:second')
    resume.set();thread.join(10)
    assert outcome==[0] and objects.local_read_path(ref,access_domain='project').read_bytes()==b'trace'
