"""Shared Excel intake and mixed comparison contracts, with synthetic inputs."""
from io import BytesIO
import json
import pytest
from openpyxl import load_workbook
from fastapi.testclient import TestClient

from perfsage.workbench.app import create_app
from perfsage.workbench.inputs import prepare_dataset, _discover
from perfsage.workbench.contracts import WorkbenchError, LIMITS
from perfsage.workbench.trace_selection import parse, template_bytes
from test_workbench_inputs import TRACE


def excel(values):
    book=load_workbook(BytesIO(template_bytes()))
    for value in values:book['Trace清单'].append([value])
    stream=BytesIO();book.save(stream);book.close()
    return stream.getvalue()


def test_cross_platform_paths_deduplicate_by_exact_leaf():
    result=parse(excel([r'D:\old\a.sys','/mnt/old/a.sys',r'\\host\share/a.sys',
                        ' a.sys ',None,'',r'D:\mixed/path\b.sys','A.sys']), 'list.xlsx')
    assert result['selection']['filenames']==['a.sys','b.sys','A.sys']
    assert (result['row_count'],result['unique_count'],result['duplicate_count'])==(6,3,3)


@pytest.mark.parametrize('values', [[],[123],['=A1'],['/mnt/data/']])
def test_invalid_excel_is_not_silently_full_intake(values):
    with pytest.raises(WorkbenchError):parse(excel(values),'list.xlsx')


@pytest.fixture
def shared(tmp_path):
    mount=tmp_path/'mount'
    for case,name in [('music_01','one.sys'),('camera_01','two.sys')]:
        folder=mount/case/'hitrace';folder.mkdir(parents=True)
        (folder/name).write_bytes(TRACE)
    app=create_app(tmp_path/'workspace',hosts=('testserver',),origins=('http://testserver',),
                   shared_directories=[dict(id='lab',label='Lab',path=str(mount))])
    app.state.auth.create_user('tester','synthetic-password-1234')
    client=TestClient(app)
    session=client.post('/api/workbench/v1/login',headers={'Origin':'http://testserver'},
                        json=dict(username='tester',password='synthetic-password-1234')).json()
    headers={'Origin':'http://testserver','X-CSRF-Token':session['csrf']}
    root=client.get('/api/workbench/v1/roots').json()['items'][0]
    base='/api/workbench/v1/projects/'+root['project_id']
    return app,client,headers,root,base,mount


def admit(shared,names=None):
    app,client,headers,root,base,_=shared
    value=dict(sources=[dict(root_id=root['id'],relative_path='.',kind='trace')])
    if names is not None:
        parsed=client.post(base+'/trace-selection/parse?name=list.xlsx',headers=headers,content=excel(names))
        assert parsed.status_code==200,parsed.text
        value['trace_selection']=parsed.json()['selection']
    reply=client.post(base+'/datasets',headers=headers,json=value)
    assert reply.status_code==202,reply.text
    return reply.json()


def test_independent_datasets_filtered_retry_and_unfiltered(shared):
    app,client,headers,root,base,mount=shared
    assert client.get('/api/workbench/v1/templates/trace-selection.xlsx').status_code==200
    full=admit(shared);filtered=admit(shared,['/old/one.sys',r'C:\old\one.sys','missing.sys'])
    assert full['id']!=filtered['id'] and full['job']['id']!=filtered['job']['id']
    full_manifest=prepare_dataset(app.state.store,full['id'],workers=2)
    selected=prepare_dataset(app.state.store,filtered['id'],workers=2)
    assert {entry['name'] for entry in full_manifest['entries']}=={'one.sys','two.sys'}
    assert [entry['name'] for entry in selected['entries']]==['one.sys']
    assert not selected['errors']
    for key,value in dict(unique_count=2,matched_count=1,missing_names=['missing.sys'],skipped_traces=1).items():
        assert selected['trace_selection'][key]==value
    (mount/'music_01'/'hitrace'/'missing.sys').write_bytes(TRACE)
    assert prepare_dataset(app.state.store,filtered['id'],workers=2)==selected
    rows={row['id']:row for row in client.get('/api/workbench/v1/datasets').json()['items']}
    assert rows[full['id']]['test_cases']==['camera','music']
    assert rows[filtered['id']]['test_cases']==['music']
    assert '全量' in rows[full['id']]['name'] and 'Excel筛选' in rows[filtered['id']]['name']
    exported=client.get('/api/workbench/v1/datasets/'+filtered['id']+'/trace-selection')
    assert exported.status_code==200 and exported.json()['summary']['missing_names']==['missing.sys']
    assert str(mount) not in exported.text


def test_auxiliary_discovery_unchanged_and_no_match_fails(shared):
    app,client,headers,root,base,mount=shared
    (mount/'music_stepinfo.txt').write_text('synthetic')
    inode=mount/'inode';inode.mkdir();(inode/'map.txt').write_text('synthetic')
    sources=[dict(root_id=root['id'],relative_path='.',kind='trace')]
    dataset=dict(id='synthetic',project_id=root['project_id'])
    all_inputs=_discover(app.state.store,dataset,dict(sources=sources),lambda:False,dict(LIMITS),workers=2)
    some_inputs=_discover(app.state.store,dataset,dict(sources=sources,trace_selection=dict(filenames=['one.sys'])),lambda:False,dict(LIMITS),workers=2)
    auxiliaries=lambda manifest:{entry['path'] for entry in manifest['candidates'] if entry['kind']!='trace'}
    assert len(auxiliaries(all_inputs))==2 and auxiliaries(all_inputs)==auxiliaries(some_inputs)
    data=admit(shared,['absent.sys'])
    with pytest.raises(WorkbenchError) as caught:prepare_dataset(app.state.store,data['id'],workers=2)
    assert caught.value.code=='no_matching_traces'
    with app.state.store.db() as db:
        row=db.execute('SELECT status,manifest FROM datasets WHERE id=?',(data['id'],)).fetchone()
    assert row['status']=='failed'
    assert json.loads(row['manifest'])['trace_selection']['missing_names']==['absent.sys']


def test_mixed_comparison_common_cases_and_empty_intersection(shared):
    from perfsage.vnext.configuration import load_configuration
    app,client,headers,root,base,_=shared
    full=admit(shared);music=admit(shared,['one.sys']);camera=admit(shared,['two.sys'])
    full2=admit(shared);music2=admit(shared,['one.sys'])
    for data in (full,music,camera,full2,music2):prepare_dataset(app.state.store,data['id'],workers=1)
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('selection-profile','selection',json.dumps(load_configuration())))
    def submit(target,baseline,cases,key):
        value=dict(request_key=key,kind='trace',dataset_ids=[target['id'],baseline['id']],
                   dataset_roles={target['id']:'target',baseline['id']:'baseline'},profile_id='selection-profile')
        if cases:value['test_case_names']=cases
        return client.post(base+'/jobs',headers=headers,json=value)
    for index,(target,baseline) in enumerate(((music,full),(full,music),(music,music2),(full,full2))):
        result=submit(target,baseline,['music'],'mixed-'+str(index))
        assert result.status_code==202,result.text
        from perfsage.workbench.worker import frozen_inputs
        with app.state.store.db() as db:
            job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(result.json()['id'],)).fetchone())
        entries=frozen_inputs(app.state.store,job,json.loads(job['request']))
        assert {entry['name'] for entry in entries}=={'one.sys'}
        assert {entry['side'] for entry in entries}=={'target','baseline'}
    result=submit(music,full,['camera'],'wrong-case')
    assert result.status_code==409,result.text
    result=submit(music,camera,None,'empty-intersection')
    assert result.status_code==400 and result.json()['error_code']=='no_common_test_cases',result.text


def test_bulk_whitelist_skips_trace_stat_and_honors_cancel(tmp_path,monkeypatch):
    from perfsage.workbench import input_scan
    folder=tmp_path/'hitrace';folder.mkdir()
    for index in range(260):(folder/f'{index}.sys').write_bytes(b'synthetic')
    original=input_scan.os.scandir
    class Entry:
        def __init__(self,entry):self.entry=entry
        def __getattr__(self,name):return getattr(self.entry,name)
        def stat(self,*args,**kwargs):
            assert self.entry.name=='0.sys','unselected Trace reached stat'
            return self.entry.stat(*args,**kwargs)
    class Directory:
        def __enter__(self):self.entries=original(folder);return self
        def __exit__(self,*args):self.entries.close()
        def __iter__(self):return (Entry(entry) for entry in self.entries)
    monkeypatch.setattr(input_scan.os,'scandir',lambda _:Directory())
    diagnostics={}
    rows=input_scan.scan_input(folder,2,lambda:False,lambda *args:None,filter_trace_entries=True,
        shared_trace_directory=True,trace_names={'0.sys'},diagnostics=diagnostics)
    assert [path.name for path,_ in rows]==['0.sys']
    assert diagnostics['skipped_traces']==259
    with pytest.raises(WorkbenchError) as caught:
        input_scan.scan_input(folder,2,lambda:True,lambda *args:None,filter_trace_entries=True,
            shared_trace_directory=True,trace_names={'0.sys'})
    assert caught.value.code=='cancelled'


def test_comparison_unions_each_side_before_intersection(shared):
    from perfsage.vnext.configuration import load_configuration
    from perfsage.workbench.worker import frozen_inputs
    from perfsage.workbench.worker_capacity import analysis_trace_count
    app,client,headers,root,base,mount=shared
    for case,name in (('music_02','base-one.sys'),('camera_02','base-two.sys')):
        folder=mount/case/'hitrace';folder.mkdir(parents=True)
        (folder/name).write_bytes(TRACE)
    groups=[admit(shared,[name]) for name in ('one.sys','two.sys','base-one.sys','base-two.sys')]
    for data in groups:prepare_dataset(app.state.store,data['id'],workers=1)
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('union-profile','union',json.dumps(load_configuration())))
    ids=[data['id'] for data in groups]
    payload=dict(request_key='side-unions',kind='trace',dataset_ids=ids,
        dataset_roles={key:'target' if i<2 else 'baseline' for i,key in enumerate(ids)},
        profile_id='union-profile',test_case_names=['music','camera'])
    reply=client.post(base+'/jobs',headers=headers,json=payload)
    assert reply.status_code==202,reply.text
    with app.state.store.db() as db:
        job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(reply.json()['id'],)).fetchone())
    request=json.loads(job['request'])
    entries=frozen_inputs(app.state.store,job,request)
    assert sorted((entry['side'],entry['name']) for entry in entries)==[
        ('baseline','base-one.sys'),('baseline','base-two.sys'),('target','one.sys'),('target','two.sys')]
    assert analysis_trace_count(app.state.store,request)==4
    # One selected case may be absent from an entire dataset, which contributes no Trace.
    subset=dict(request,test_case_names=['music'])
    assert sorted((entry['side'],entry['name']) for entry in frozen_inputs(app.state.store,job,subset))==[
        ('baseline','base-one.sys'),('target','one.sys')]
    assert analysis_trace_count(app.state.store,subset)==2
    from perfsage.workbench.analysis_reuse import analysis_identity
    with app.state.store.db() as db:
        assert analysis_identity(db,root['project_id'],request,'test',verify_files=False)!=analysis_identity(
            db,root['project_id'],subset,'test',verify_files=False)
    # camera remains in the target union but disappears from the baseline union.
    payload.update(request_key='target-only',dataset_ids=ids[:3],
        dataset_roles={key:payload['dataset_roles'][key] for key in ids[:3]})
    rejected=client.post(base+'/jobs',headers=headers,json=payload)
    assert rejected.status_code==409 and rejected.json()['error_code']=='test_case_unavailable'


@pytest.mark.parametrize('groups,expected',[
    ([],[]),([('target',['A']),('target',['B'])],['A','B']),
    ([('target',['A']),('target',['B','target-only']),('baseline',['A']),('baseline',['B','base-only'])],['A','B']),
    ([('target',['A']),('baseline',[])],[]),
    ([('target',['A']),('baseline',['B'])],[]),
    ([('target',[]),('target',['A']),('baseline',['A'])],['A']),
])
def test_common_cases_side_unions(groups,expected):
    from perfsage.workbench.case_selection import common_cases
    assert common_cases(groups)==expected
