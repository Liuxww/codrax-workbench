"""Prepared bytes survive case/job completion and legacy release recovery."""
import hashlib
import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_workbench_inputs import environment
from test_version_release_contention import setup_release
from perfsage.workbench.contracts import LIMITS,WorkbenchError
from perfsage.workbench.storage import encode
from perfsage.workbench.version_transfer import acquire_item
from perfsage.workbench.version_release import _mark_pending,retain_pending_item
from perfsage.workbench.version_lifecycle import cleanup_finished,mark_unmarked


def acquisition(store,job,name,provider=None):
    body=('synthetic-'+name).encode()
    item=dict(id=name,name=name+'.sys',size=len(body),sha256=hashlib.sha256(body).hexdigest(),revision='r1',kind='trace')
    if provider is None:
        def unavailable(*args):raise AssertionError('verified prepared file must be reused')
        provider=SimpleNamespace(settings={},transfer=unavailable)
    group=dict(selection_id='selection',side='target',snapshot_id='snapshot',version_id='v1')
    return acquire_item(store,job,dict(id='version',creator='user'),dict(limits=LIMITS,sources=[]),provider,group,item,'context','trace',lambda:False)


def test_case_a_then_b_then_a_reuses_same_verified_assets(environment):
    store,job,keys,sources,lifecycle=setup_release(environment)
    before={name:Path(source['path']).stat().st_mtime_ns for name,source in sources.items()}
    for name in ('a','b','a'):
        result=acquisition(store,job,name)
        lifecycle.release([sources[name]])
        assert result['id']==name and result['available']==1
    with store.db(write=True) as db:
        frozen=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
        frozen.update(version_groups=[dict(selection_id='selection',items=[])],version_cleanup_policy='after_completed_analysis',version_cleanup=dict(awaiting_job=job['id']))
        db.execute("UPDATE datasets SET request=? WHERE id='version'",(encode(frozen),))
        db.execute("UPDATE jobs SET status='completed' WHERE id=?",(job['id'],))
    mark_unmarked(store);cleanup_finished(store)
    assert {name:Path(source['path']).stat().st_mtime_ns for name,source in sources.items()}==before
    assert acquisition(store,job,'a')['id']=='a'
    with store.db() as db:
        data=db.execute("SELECT manifest FROM datasets WHERE id='version'").fetchone()
        assert len(json.loads(data['manifest'])['entries'])==2
        assert db.execute('SELECT COUNT(*) FROM assets WHERE available=1').fetchone()[0]==2


def pending(store,job,keys,sources,name='a'):
    with store.db() as db:asset=db.execute('SELECT * FROM assets WHERE id=?',(name,)).fetchone()
    _mark_pending(store,'version',keys[name],job,asset,Path(sources[name]['path']))


def test_legacy_pending_intact_file_restores_after_hash_without_sql_writer(environment,monkeypatch):
    from perfsage.workbench import inputs
    store,job,keys,sources,lifecycle=setup_release(environment)
    pending(store,job,keys,sources)
    original_db=store.db;original_hash=inputs._hash;writers=[]
    @contextmanager
    def observed(write=False,**kwargs):
        with original_db(write,**kwargs) as db:
            writers.append(write)
            try:yield db
            finally:writers.pop()
    def checked(*args):
        assert not any(writers),'hashing held SQLite writer'
        return original_hash(*args)
    monkeypatch.setattr(store,'db',observed);monkeypatch.setattr(inputs,'_hash',checked)
    assert acquisition(store,job,'a')['id']=='a'
    with store.db() as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
        assert 'version_release_pending' not in request and len(request['version_completed'])==2
    assert Path(sources['a']['path']).exists()


def test_legacy_pending_missing_file_redownloads_only_that_object(environment):
    store,job,keys,sources,lifecycle=setup_release(environment)
    pending(store,job,keys,sources)
    Path(sources['a']['path']).unlink()
    calls=[]
    def transfer(message,sink,cancelled):calls.append(message);sink.write(b'synthetic-a')
    result=acquisition(store,job,'a',SimpleNamespace(settings={},transfer=transfer))
    assert len(calls)==1 and result['id']!='a'
    assert acquisition(store,job,'b')['id']=='b' and Path(sources['b']['path']).exists()


def test_corrupt_pending_is_not_blessed_or_deleted(environment):
    store,job,keys,sources,lifecycle=setup_release(environment)
    pending(store,job,keys,sources);path=Path(sources['a']['path']);path.write_bytes(b'bad')
    with pytest.raises(WorkbenchError,match='version_content_changed'):acquisition(store,job,'a')
    assert path.read_bytes()==b'bad'
    with store.db() as db:assert db.execute("SELECT available FROM assets WHERE id='a'").fetchone()[0]==0


@pytest.mark.parametrize('change',["cancel_requested=1","attempt=2"])
def test_pending_restore_respects_current_attempt_and_cancel(environment,change):
    store,job,keys,sources,lifecycle=setup_release(environment)
    pending(store,job,keys,sources)
    with store.db(write=True) as db:db.execute('UPDATE jobs SET '+change)
    with pytest.raises(WorkbenchError,match='cancelled'):retain_pending_item(store,'version',keys['a'],job,lambda:False)
    assert Path(sources['a']['path']).exists()
    with store.db() as db:assert db.execute("SELECT available FROM assets WHERE id='a'").fetchone()[0]==0


def test_old_partial_dataset_cleanup_never_resumes_automatic_unlink(environment):
    store,job,keys,sources,lifecycle=setup_release(environment)
    with store.db(write=True) as db:
        row=db.execute("SELECT request FROM datasets WHERE id='version'").fetchone();request=json.loads(row[0])
        request.update(version_groups=[dict(selection_id='selection',items=[])],version_cleanup_policy='after_completed_analysis',version_cleanup=dict(status='failed'))
        db.execute("UPDATE datasets SET status='cleanup_pending',request=? WHERE id='version'",(encode(request),))
        db.execute("UPDATE assets SET available=0")
        db.execute("UPDATE jobs SET status='completed'")
    mark_unmarked(store);cleanup_finished(store)
    assert all(Path(source['path']).exists() for source in sources.values())
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM assets WHERE available=1').fetchone()[0]==0


def test_pending_restore_cas_preserves_new_metadata(environment,monkeypatch):
    from perfsage.workbench import inputs
    store,job,keys,sources,lifecycle=setup_release(environment)
    pending(store,job,keys,sources)
    original=inputs._hash;changed=[]
    def concurrent(*args):
        value=original(*args)
        if not changed:
            changed.append(True)
            with store.db(write=True) as db:
                row=db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()
                request=json.loads(row[0]);request['unrelated_new_field']='preserved'
                db.execute("UPDATE datasets SET request=? WHERE id='version'",(encode(request),))
        return value
    monkeypatch.setattr(inputs,'_hash',concurrent)
    assert acquisition(store,job,'a')['id']=='a'
    with store.db() as db:
        row=db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()
        assert json.loads(row[0])['unrelated_new_field']=='preserved'


@pytest.mark.parametrize('change',["cancel_requested=1","attempt=2"])
def test_missing_pending_finalization_rechecks_attempt_and_cancel(environment,monkeypatch,change):
    from perfsage.workbench import version_release
    store,job,keys,sources,lifecycle=setup_release(environment)
    pending(store,job,keys,sources);Path(sources['a']['path']).unlink()
    original=version_release._finalize_pending
    def changed(*args):
        with store.db(write=True) as db:db.execute('UPDATE jobs SET '+change)
        return original(*args)
    monkeypatch.setattr(version_release,'_finalize_pending',changed)
    with pytest.raises(WorkbenchError,match='cancelled'):acquisition(store,job,'a')
    with store.db() as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
    assert request['version_completed'][keys['a']]=='a' and request['version_release_pending'][keys['a']]=='a'


def test_missing_pending_cannot_drop_newer_same_key_asset(environment,monkeypatch):
    from perfsage.workbench import version_release
    store,job,keys,sources,lifecycle=setup_release(environment)
    pending(store,job,keys,sources);Path(sources['a']['path']).unlink()
    original=version_release._finalize_pending
    def changed(*args):
        with store.db(write=True) as db:
            row=db.execute("SELECT request FROM datasets WHERE id='version'").fetchone();request=json.loads(row[0])
            request['version_completed'][keys['a']]='b'
            db.execute("UPDATE datasets SET request=? WHERE id='version'",(encode(request),))
        return original(*args)
    monkeypatch.setattr(version_release,'_finalize_pending',changed)
    with pytest.raises(WorkbenchError,match='input_changed'):acquisition(store,job,'a')
    with store.db() as db:
        request=json.loads(db.execute("SELECT request FROM datasets WHERE id='version'").fetchone()[0])
    assert request['version_completed'][keys['a']]=='b' and request['version_completed'][keys['b']]=='b'
    assert Path(sources['b']['path']).exists()


def test_case_completion_rejects_foreign_acquisition_reference(environment):
    store,job,keys,sources,lifecycle=setup_release(environment)
    with pytest.raises(KeyError):lifecycle.release([dict(acquired_ref='foreign-dataset-object')])
    assert lifecycle.completed==0 and all(Path(row['path']).exists() for row in sources.values())


def test_cleanup_prefilter_decodes_only_explicit_candidates_and_bool_true(environment,monkeypatch):
    from perfsage.workbench.version_lifecycle import _cleanup_candidates
    store,_=environment
    inventory=encode(dict(version_groups=[dict(selection_id='inventory')],padding='x'*4096))
    requests=[('retained-%03d'%i,inventory) for i in range(256)]
    for i in range(10):
        requests.append(('release-%02d'%i,encode(dict(version_groups=[dict(selection_id='inventory')],version_abandoned=True))))
    requests.extend([
        ('false',encode(dict(version_groups=[dict(selection_id='inventory')],version_abandoned=False))),
        ('string',encode(dict(version_groups=[dict(selection_id='inventory')],version_abandoned='true'))),
        ('not-version',encode(dict(version_abandoned=True))),
        ('released',encode(dict(version_groups=[dict(selection_id='inventory')],version_abandoned=True,version_cleanup=dict(status='released'))))])
    with store.db(write=True) as db:
        db.executemany("INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,'project','user','ready',?,0)",requests)
    original=json.loads;calls=[]
    def counted(value,*args,**kwargs):calls.append(value);return original(value,*args,**kwargs)
    monkeypatch.setattr(json,'loads',counted)
    with store.db() as db:result=_cleanup_candidates(db)
    assert result==['release-%02d'%i for i in range(8)]
    assert len(calls)==14 and all('padding' not in value for value in calls)
