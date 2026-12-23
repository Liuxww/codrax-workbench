"""Synthetic CIFS metadata regressions; no claim of real mount throughput."""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier, Lock

import pytest

from perfsage.workbench import inputs, prepared_metadata, worker
from perfsage.vnext import case_working_set, window_tasks, run_admission


class Store:
    def __init__(self, manifest):
        self.connection=sqlite3.connect(':memory:')
        self.connection.row_factory=sqlite3.Row
        self.connection.execute('CREATE TABLE datasets(id,project_id,status,manifest,request)')
        self.connection.execute('INSERT INTO datasets VALUES(?,?,?,?,?)',
                                ('data','project','ready',json.dumps(manifest),'{}'))

    @contextmanager
    def db(self):
        yield self.connection


def forbid_remote_metadata(monkeypatch, remote):
    for name in ('resolve','stat','lstat'):
        original=getattr(Path,name)
        def checked(path,*args,_original=original,**kwargs):
            if path==remote or remote in path.parents:
                raise AssertionError('repeated remote metadata: '+str(path))
            return _original(path,*args,**kwargs)
        monkeypatch.setattr(Path,name,checked)


def test_prepared_catalog_projects_many_scopes_without_remote_io(tmp_path,monkeypatch):
    remote=tmp_path/'remote'
    coverage=[dict(side='target',data_directory=str(remote/'case'),test_case_name='case') for _ in range(2000)]
    metadata=dict(scopes=[],coverage=coverage,status={'scope_catalog':{'sources':[
        dict(side='target',data_directory=str(remote/'case'),status='succeeded')]}})
    store=Store(dict(entries=[dict(kind='trace',path=str(remote/'a.sys'),sha256='a'*64)],prepared_metadata=metadata))
    forbid_remote_metadata(monkeypatch,remote)
    try:
        result=prepared_metadata.for_analysis(store,dict(dataset_ids=['data']))
        assert len(result['coverage'])==2000
        assert {row['status'] for row in result['coverage']}=={'succeeded'}
    finally:store.connection.close()


def test_scope_paths_resolved_once_per_pass_and_refreshed_next_run(tmp_path,monkeypatch):
    from perfsage.vnext import local_tools, case_batches
    directory=tmp_path/'remote'
    directory.mkdir()
    sources=[dict(source_id=str(i),side='target',data_directory=str(directory),
                  prepared_source_id=str(i),business_identity_required=True,
                  path=str(directory/f'case_{i}'/'hitrace'/'a.sys')) for i in range(32)]
    scopes=[dict(side='target',test_case_name='case',test_case_execution_id=str(i),
                 operation_name='tap',data_directory=str(directory),start_us=1,end_us=2)
            for i in range(len(sources))]
    coverage=[dict(side='target',data_directory=str(directory))]
    original=Path.resolve
    visits=[]
    def observed(path,*args,**kwargs):
        if path==directory:visits.append(path)
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'resolve',observed)
    for run in ('first','second'):
        visits.clear()
        facts=local_tools.collect(tmp_path/run,sources,'frame_duration',tmp_path/'tools',
                                  prepared=dict(scopes=scopes,coverage=coverage))
        index,_=local_tools._index_scope_records({s['source_id']:s for s in sources},facts['scopes'])
        assert [rows[0]['test_case_execution_id'] for rows in index.values()]==list(index)
        assert visits==[directory]
        case_batches.source_batches(sources,scopes)
        assert visits==[directory,directory]


def test_copied_stepinfo_timeline_reuses_registered_bytes(tmp_path,monkeypatch):
    import hashlib
    from perfsage.vnext import local_tools
    shared=tmp_path/'case_stepinfo.txt'
    data=json.dumps([dict(test_case_name='case',execution_id=i,operation_name='tap',
                          start_us=t,end_us=t+100,time_domain='unix')
                     for i in ('1','2') for t in (1700000000000000,1700000000000500)]).encode()
    shared.write_bytes(data)
    sources=[dict(source_id=i,side='target',path=str(tmp_path/f'case_{i}'/'hitrace'/'a.sys'),
                  operation_files=[str(shared)]) for i in ('1','2')]
    original=Path.open
    opens=[]
    def observed(path,*args,**kwargs):
        if path==shared:opens.append(path)
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',observed)
    facts=local_tools.collect(tmp_path/'run',sources,'frame_duration',tmp_path/'tools',
                              stepinfo_digests={str(shared):hashlib.sha256(data).hexdigest()})
    assert opens==[shared]
    assert not facts['scopes']
    assert facts['status']['scope_catalog']['filtered_records']==4


def test_registered_trace_submission_reuses_paths_and_auxiliary_digest(tmp_path,monkeypatch):
    remote=tmp_path/'remote';trace=str(remote/'hitrace/a.sys');aux=str(remote/'case_stepinfo.txt')
    identity={'key':'a'*64,'fingerprint':[11,1,123,0,0]}
    config={'source_contexts':{trace:dict(file_identity=identity,operation_files=[aux,aux])}}
    known={trace:'a'*64,aux:'b'*64}
    captured={}
    monkeypatch.setattr(window_tasks,'_engine_revision',lambda:'test')
    monkeypatch.setattr(window_tasks,'_submit',lambda workspace,key,request,storage,*,run_id:captured.update(request) or request)
    # One parallel file-type observation remains for callers outside workbench.
    monkeypatch.setattr(Path,'is_file',lambda path:str(path)==trace)
    forbid_remote_metadata(monkeypatch,remote)
    window_tasks.submit_trace_task(str(tmp_path/'workspace'),'id',[trace],configuration=config,registered_digests=known)
    assert captured['sources']==known
    assert captured['inputs']==[trace]


def test_registered_create_run_does_not_rescan_file_roots(tmp_path,monkeypatch):
    remote=tmp_path/'remote';trace=str(remote/'case_1/hitrace/a.sys')
    identity={'key':'a'*64,'fingerprint':[11,1,123,0,0]}
    config=run_admission._configuration()
    config.update(backend='python',workers=2,source_contexts={trace:dict(file_identity=identity)})
    monkeypatch.setattr(run_admission,'collect_local_tools',lambda *a,**k:dict(
        scopes=[],jank=[],status={'scope_catalog':{'status':'succeeded'}}))
    forbid_remote_metadata(monkeypatch,remote)
    run=run_admission.create_run([trace],tmp_path/'workspace',analysis_config=config)
    source=json.loads((run/'import.json').read_text())['sources'][0]
    assert source['size_bytes']==123 and source['path']==trace
    assert source['data_directory']==str(remote/'case_1')


def test_task_availability_overlaps_registered_opens_without_resolve(tmp_path,monkeypatch):
    remote=tmp_path/'remote';remote.mkdir()
    paths=[remote/f'{i}.sys' for i in range(8)]
    for path in paths:path.write_bytes(b'trace')
    original=Path.open;barrier=Barrier(4);lock=Lock();started=0
    def opened(path,*args,**kwargs):
        nonlocal started
        if remote in path.parents:
            with lock:started+=1;first=started<=4
            if first:barrier.wait(timeout=3)
        return original(path,*args,**kwargs)
    monkeypatch.setattr(Path,'open',opened)
    forbid_remote_metadata(monkeypatch,remote)
    known={str(path):'a'*64 for path in paths}
    window_tasks._verify_task_inputs(dict(inputs=list(known),configuration={'workers':4},sources=known))
    assert started==8


def test_frozen_checks_use_allocated_workers_and_preserve_roles_order(tmp_path,monkeypatch):
    entries=[dict(asset_id=str(i),path=str(tmp_path/f'{i}.sys'),kind='trace',side='target') for i in range(12)]
    store=Store(dict(complete=True,entries=entries))
    barrier=Barrier(4);lock=Lock();active=peak=0
    def verify(store,project,entry,cancelled):
        nonlocal active,peak
        with lock:active+=1;peak=max(peak,active)
        try:
            barrier.wait(timeout=3)
            return Path(entry['path'])
        finally:
            with lock:active-=1
    monkeypatch.setattr(inputs,'validate_manifest_entry',verify)
    monkeypatch.setattr(worker,'cancellation_requested',lambda *a:False)
    try:
        result=worker.frozen_inputs(store,dict(project_id='project',id='job',attempt=1,
            projection=json.dumps({'allocated_workers':4})),dict(dataset_ids=['data'],dataset_roles={'data':'baseline'}))
        assert peak==4
        assert [row['path'] for row in result]==[row['path'] for row in entries]
        assert {row['side'] for row in result}=={'baseline'}
    finally:store.connection.close()


@pytest.mark.parametrize('size',[0,123,None])
def test_copy_weight_reuses_discovery_size_including_zero(tmp_path,monkeypatch,size):
    source=dict(path=str(tmp_path/'remote/a.sys'),file_identity={'fingerprint':[11,1,123,0,0]})
    if size is not None:source['size_bytes']=size
    forbid_remote_metadata(monkeypatch,tmp_path/'remote')
    def forbidden(*a,**k):raise AssertionError('weight must reuse discovery size')
    monkeypatch.setattr(Path,'stat',forbidden)
    owner=object.__new__(case_working_set.WorkingSetPrefetch);owner.capacity=1000
    assert owner._weight({'batch':{'sources':[source]}})==(123 if size is None else size)


def test_alias_validation_does_not_need_resolve(tmp_path,monkeypatch):
    root=tmp_path/'mount';root.mkdir();(root/'trace.sys').write_bytes(b'x')
    def forbidden(*args,**kwargs):raise AssertionError('ancestor resolve duplicates lstat')
    monkeypatch.setattr(Path,'resolve',forbidden)
    assert inputs.resolve_relative(root,'trace.sys')==root/'trace.sys'
    with pytest.raises(inputs.WorkbenchError,match='invalid_relative_path'):
        inputs.resolve_relative(root,'../escape')
    original=inputs._linked
    monkeypatch.setattr(inputs,'_linked',lambda path:path==root/'trace.sys' or original(path))
    with pytest.raises(inputs.WorkbenchError,match='path_alias_forbidden'):
        inputs.resolve_relative(root,'trace.sys')


def test_resume_membership_does_not_materialize_source_alias_product(monkeypatch):
    versions=[[('a','old'),('a','new')],[('b','old'),('b','new')]]
    original=window_tasks.stable_id;calls=[]
    def observed(namespace,value):
        calls.append(value)
        return original(namespace,value)
    expected=original('window-engine',[['a','old'],['b','old']])
    monkeypatch.setattr(window_tasks,'stable_id',observed)
    assert expected in window_tasks._reviewed_engine_revisions(versions,[{'a':'new','b':'new'}])
    assert len(calls)==1
    assert 'unknown' not in window_tasks._reviewed_engine_revisions(versions,[{'a':'new','b':'new'}])
    assert len(calls)==3
