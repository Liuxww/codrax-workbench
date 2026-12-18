"""Two successive paired-version runs through real acquisition and SQLite."""
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_workbench_inputs import environment,TRACE
from perfsage.workbench.storage import encode
from perfsage.workbench.contracts import LIMITS
from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
from perfsage.vnext.case_scheduler import prepared_batches
from perfsage.vnext.configuration import load_configuration


@pytest.mark.parametrize('constrained',[False,True])
@pytest.mark.parametrize('known',[True,False])
def test_two_paired_version_runs_release_all_sqlite_and_input_ownership(environment,monkeypatch,known,constrained):
    store,_=environment
    # One paired unit at a time. Both known and estimated inputs must keep
    # progressing without charging the two sides separately.
    if constrained:monkeypatch.setenv('CODRAX_TRACE_RESIDENT_BYTES', str(2*len(TRACE)))
    limits=dict(LIMITS,max_project_bytes=8*1024**3)
    config=load_configuration();config['workers']=4
    request=dict(dataset_ids=['target','baseline'],configuration=config)
    projection=encode(dict(allocated_workers=4,input_limits=limits))
    with store.db(write=True) as db:
        db.execute("INSERT INTO settings VALUES('version-provider','{}')")
        for side in ('target','baseline'):
            items=[dict(id=str(i),name='trace.ftrace',revision='r',kind='trace',
                        size=len(TRACE) if known else 0,sha256=None,
                        file_path=f'capture/music_{i:02}/hitrace/trace.ftrace',path_prefix='capture/')
                   for i in range(16)]
            group=dict(selection_id=side,side=side,snapshot_id=side,version_id=side,
                       version_revision='r',items=items)
            frozen=dict(limits=limits,version_groups=[group],version_provider=['provider','r'])
            db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,0)',
                       (side,'project','user','ready',encode(frozen)))
        db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,attempt,projection,created,updated) '
                   'VALUES(?,?,?,?,?,?,?,?,?,?,0,0)',
                   ('job','project','user','analysis','key','digest',encode(request),'running',1,projection))
    provider=SimpleNamespace(settings=dict(id='provider',revision='r'))
    monkeypatch.setattr('perfsage.workbench.version_source_lifecycle.create_provider',lambda *a:provider)
    monkeypatch.setattr('perfsage.workbench.version_transfer.transfer_into',
                        lambda provider,group,item,sink,cancelled:sink.write(TRACE))
    original_db=store.db;active=[False]
    @contextmanager
    def readonly_during_analysis(write=False,**kwargs):
        assert not (active[0] and write), 'version unit lifecycle opened a SQL writer'
        with original_db(write,**kwargs) as db:yield db
    monkeypatch.setattr(store,'db',readonly_during_analysis)
    for attempt in (1,2):
        with store.db(write=True) as db:
            db.execute("UPDATE jobs SET attempt=? WHERE id='job'",(attempt,))
        job=dict(id='job',project_id='project',attempt=attempt,projection=projection)
        active[0]=True
        owner=VersionSourceLifecycle(store,job,request,lambda:False,lambda *a,**k:None)
        try:
            pairs={}
            for source in owner.sources:
                pairs.setdefault(source['test_case_execution_id'],[]).append(source)
            jobs=[dict(batch=dict(sources=pair)) for pair in pairs.values()]
            assert len(jobs)==16 and all(len(job['batch']['sources'])==2 for job in jobs)
            with owner.prefetch(jobs,4,lambda:None,lambda job:True) as prefetch:
                def prepare(job,slots):
                    return owner.acquire(job['batch']['sources'],lambda:None)
                with prepared_batches(jobs,4,prepare,owner.release,lambda:None,
                        byte_capacity=owner.residency_limit,max_job_slots=2,
                        ready=prefetch.ready,retire=prefetch.release) as completed:
                    paths=[]
                    for _,sources in completed:
                        assert all(source['status']=='observed' for source in sources)
                        paths.extend(Path(source['path']) for source in sources)
                        if constrained:
                            assert sum(path.stat().st_size for path in paths if path.exists()) == 2*len(TRACE)
                            assert len(prefetch.futures) == 1
            assert len(paths)==32 and not any(path.exists() for path in paths)
        finally:
            owner.close();active[0]=False
        with store.db(write=True) as db:
            assert db.execute('SELECT COUNT(*) FROM input_capacity_reservations').fetchone()[0]==0
            assert db.execute('SELECT reserved_bytes FROM input_capacity_projects').fetchone()[0]==0
