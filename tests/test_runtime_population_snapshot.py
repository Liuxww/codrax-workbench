"""Population commit fencing; this does not claim distributed delegation."""
from dataclasses import asdict
import pytest
from perfsage.runtime.contracts import ObjectRef,content_digest,encode
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.repository import DurableTaskRepository,Conflict
from test_runtime_large_plan import synthetic_plan


@pytest.fixture
def repository(tmp_path):
    return DurableTaskRepository(SQLiteDatabase(tmp_path/'population.sqlite')).initialize()


def prepared(repository):
    task,units,raw=synthetic_plan(repository,2)
    repository.seal_plan(task.task_id,1,tuple(unit.unit_id for unit in units))
    commits=[(unit.unit_id,'commit%d'%index,content_digest([asdict(raw)])) for index,unit in enumerate(units)]
    with repository.database.transaction(write=True) as db:
        db.executemany('INSERT INTO runtime_commit VALUES(?,?,?,?)',
            [(commit,unit,digest,encode([asdict(raw)])) for unit,commit,digest in commits])
    ref=ObjectRef('population','1'*64,'codrax-population-snapshot/1','project')
    return task,commits,ref


def test_population_is_immutable_and_replays_same_commits(repository):
    task,commits,ref=prepared(repository)
    assert repository.save_population_snapshot(task.task_id,1,commits,ref)==ref
    assert repository.population_snapshot(task.task_id,1)==(task,ref)
    assert repository.save_population_snapshot(task.task_id,1,commits,ref)==ref
    different=ObjectRef('other','2'*64,ref.schema_version,ref.access_domain)
    with pytest.raises(Conflict,match='frozen'):repository.save_population_snapshot(task.task_id,1,commits,different)


def test_population_requires_all_commits_correct_revision_and_domain(repository):
    task,commits,ref=prepared(repository)
    for proof in (commits[:1],list(reversed(commits))):
        with pytest.raises(Conflict,match='every committed'):repository.save_population_snapshot(task.task_id,1,proof,ref)
    with pytest.raises(Conflict):repository.save_population_snapshot(task.task_id,2,commits,ref)
    foreign=ObjectRef(ref.object_id,ref.checksum,ref.schema_version,'foreign')
    with pytest.raises(PermissionError):repository.save_population_snapshot(task.task_id,1,commits,foreign)
    repository.request_cancel(task.task_id,task.revision)
    with pytest.raises(Conflict):repository.save_population_snapshot(task.task_id,1,commits,ref)
    with pytest.raises(Conflict):repository.population_snapshot(task.task_id,1)


def test_cancellation_during_object_write_blocks_snapshot_publication(repository,monkeypatch):
    task,commits,ref=prepared(repository)
    from perfsage.runtime.population_snapshot import PopulationSnapshots
    import perfsage.runtime.population_snapshot as module
    class Results:
        def __init__(self,*args):pass
        def populations(self,*args):return [dict(status='complete',population=dict(target_jank=2))]
    monkeypatch.setattr(module,'CommittedCaseResults',Results)
    class Objects:
        def put(self,*args,**kwargs):
            # A fresh writer must be possible during object IO.
            repository.request_cancel(task.task_id,task.revision)
            return ref
    with pytest.raises(Conflict):PopulationSnapshots(repository,Objects()).freeze(task.task_id,1)
    with repository.database.transaction() as db:
        assert db.execute('SELECT COUNT(*) AS n FROM runtime_population').fetchone()['n']==0
