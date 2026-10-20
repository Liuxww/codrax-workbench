"""Task names use registered metadata, without accessing shared files or providers."""
import json
import pytest
from test_workbench_inputs import environment
from perfsage.workbench.job_names import display_name
from perfsage.workbench.storage import encode


def dataset(db, identity, request, project='project'):
    db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,0)',
               (identity,project,'user','ready',encode(request)))


@pytest.mark.parametrize('path,expected',[
    ('batch/music-scroll/','music-scroll'),
    (r'batch\music-scroll','music-scroll'),
    ('.','approved'),
])
def test_shared_directory_leaf_before_trace_names(environment,path,expected):
    store,_=environment
    with store.db(write=True) as db:
        dataset(db,'shared',{'sources':[{'root_id':'root','relative_path':path}]})
        job=dict(kind='analysis',project_id='project',request={'dataset_ids':['shared']})
        assert display_name(db,job,['opaque.sys'])==expected
        assert display_name(db,dict(job,kind='prepare',dataset_id='shared'))==expected


def test_version_roles_legacy_fallback_and_frozen_name(environment):
    store,_=environment
    with store.db(write=True) as db:
        dataset(db,'target',{'version_groups':[{'version_id':'opaque-id','version_name':'V2026.10','side':'baseline'}]})
        dataset(db,'baseline',{'version_groups':[{'version_id':'V2026.09','side':'target'}]})
        job=dict(kind='analysis',project_id='project',request={'dataset_ids':['target','baseline'],
                 'dataset_roles':{'target':'target','baseline':'baseline'}})
        name=display_name(db,job)
        assert name=='目标：V2026.10；基线：V2026.09'
        db.execute('UPDATE datasets SET request=?',('{}',))
        assert display_name(db,dict(job,projection=encode({'display_name':name})))==name
        assert display_name(db,dict(job,project_id='other'),['fallback.sys'])=='fallback.sys'


def test_excel_and_original_upload_names(environment):
    store,_=environment
    with store.db(write=True) as db:
        dataset(db,'excel',{})
        for name,kind in [('000.sys','trace'),('滑动对比.xlsx','windows')]:
            db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side,kind) VALUES(?,?,?,?,?,0,?,?)',
                       (name,'excel','project',name,'unread-file','target',kind))
        job=dict(kind='analysis',project_id='project',request=json.dumps({'dataset_ids':['excel']}))
        assert display_name(db,job)=='滑动对比.xlsx'
        assert display_name(db,dict(job,request='invalid'),['/upload/sample.ftrace'])=='sample.ftrace'
