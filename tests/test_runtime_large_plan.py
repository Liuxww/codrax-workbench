"""Large dependency graphs are metadata; process envelopes remain small."""
from contextlib import contextmanager
from dataclasses import asdict
import pytest
from perfsage.runtime.contracts import ObjectRef,WorkUnit,encode,content_digest,ResourceDemand
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.repository import DurableTaskRepository


@pytest.fixture
def repository(tmp_path):
    return DurableTaskRepository(SQLiteDatabase(tmp_path/'large.sqlite')).initialize()


def synthetic_plan(repository,count):
    ref=ObjectRef('reference','0'*64,'request/1','project')
    task=repository.create_idempotent('large',ref)
    units=tuple(WorkUnit(task.task_id,1,str(index),'plan/1','trace-analysis',(ref,),semantic_ordinal=index) for index in range(count))
    # Synthetic registered parents; no raw bytes or analysis output involved.
    with repository.database.transaction(write=True) as db:
        db.executemany('INSERT INTO runtime_unit(unit_id,task_id,descriptor,descriptor_digest,status) VALUES(?,?,?,?,?)',
            [(unit.unit_id,task.task_id,encode(asdict(unit)),content_digest(asdict(unit)),'ready') for unit in units])
        for unit in units:repository._schedule(db,unit)
    return task,units,ref


def test_large_summary_dependencies_register_without_inflating_execution_body(repository):
    task,parents,ref=synthetic_plan(repository,2000)
    final=WorkUnit(task.task_id,1,'summary','plan/1','result-assembly',(ref,),
        dependencies=tuple(unit.unit_id for unit in parents),semantic_ordinal=2000)
    assert len(encode(asdict(final)).encode())>65536
    assert repository.register_unit(final)==repository.register_unit(final)
    repository.seal_plan(task.task_id,1,tuple(unit.unit_id for unit in parents+(final,)))
    assert repository.load_unit(final.unit_id)==final
    assert len(repository.ready_units(task.task_id,16))==16
    repository.register_node('node',ResourceDemand())
    assert repository.claim(final.unit_id,'owner','node',ResourceDemand()) is None
    with repository.database.transaction() as db:
        assert db.execute('SELECT COUNT(*) AS n FROM runtime_dependency WHERE unit_id=?',(final.unit_id,)).fetchone()['n']==2000


def test_result_population_reads_task_and_ordered_commits_in_one_statement(repository,monkeypatch):
    task,units,ref=synthetic_plan(repository,100)
    with repository.database.transaction(write=True) as db:
        db.executemany('INSERT INTO runtime_commit VALUES(?,?,?,?)',[
            ('commit'+str(index),unit.unit_id,content_digest([asdict(ref)]),encode([asdict(ref)]))
            for index,unit in enumerate(units) if index%2==0])
    original=repository.database.transaction;statements=[]
    class Reader:
        def __init__(self,db):self.db=db
        def execute(self,sql,parameters=()):statements.append(sql);return self.db.execute(sql,parameters)
    @contextmanager
    def observed(write=False):
        assert not write
        with original() as db:yield Reader(db)
    monkeypatch.setattr(repository.database,'transaction',observed)
    snapshot,values=repository.result_snapshot(task.task_id)
    assert snapshot==task and len(statements)==1
    assert [unit for unit,commit in values]==list(units)
    assert [commit is not None for unit,commit in values]==[index%2==0 for index in range(100)]


def test_result_snapshot_distinguishes_empty_and_unknown_task(repository):
    task,units,_=synthetic_plan(repository,0)
    assert repository.result_snapshot(task.task_id)==(task,())
    with pytest.raises(KeyError):repository.result_snapshot('missing')


@pytest.mark.parametrize('stage,dependencies,semantic,error',[
    ('trace-analysis',tuple('unit-'+('%064x'%index) for index in range(1000)),'case','64 KiB'),
    ('result-assembly',(),'x'*66000,'64 KiB'),
    ('result-assembly',('x'*(8*1024*1024),),'case','8 MiB')],ids=('non-assembly','large-body','large-metadata'))
def test_large_graph_does_not_relax_other_payload_limits(repository,stage,dependencies,semantic,error):
    task,_,ref=synthetic_plan(repository,0)
    unit=WorkUnit(task.task_id,1,semantic,'plan/1',stage,(ref,),dependencies=dependencies)
    with pytest.raises(ValueError,match=error):repository.register_unit(unit)
    assert repository.list_units(task.task_id)==[]
