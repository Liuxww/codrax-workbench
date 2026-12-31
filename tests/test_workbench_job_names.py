"""Task names use registered metadata, without accessing shared files or providers."""
import json
import pytest
from test_workbench_inputs import environment, admit, TRACE
from perfsage.workbench.inputs import prepare_dataset
from perfsage.workbench.job_names import artifact_name, display_name, report_version_names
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


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_shared_version_report_uses_prepared_phone_version_per_selection(environment,platform,monkeypatch):
    from perfsage.vnext.configuration import load_configuration
    from perfsage.workbench import worker
    store,root=environment
    sources=[]
    for folder,side,version in [('batch105','target','OS 6.0.105'),('batch100','baseline','')]:
        sources.append(dict(root_id='root',relative_path=folder,side=side))
        capture=root/folder/'music_01'
        (capture/'hitrace').mkdir(parents=True)
        (capture/'hitrace'/'a.sys').write_bytes(TRACE)
        (capture/'inode.txt').write_text('{}')
        (capture/'phone.info').write_text(f'ID: private\n SWVersion ： {version}  \n',encoding='utf-8-sig')
        (root/folder/'phone.info').write_text('SWVersion: unrelated')
    identity=admit(store,sources)
    manifest=prepare_dataset(store,identity,workers=2)
    assert not manifest['errors'] and len(manifest['entries'])==4
    assert 'private' not in encode(manifest)
    (root/'batch105'/'music_01'/'phone.info').write_text('SWVersion: changed')
    request=dict(dataset_ids=[identity],frame_platform=platform,test_case_names=['music'],configuration=load_configuration())
    with store.db(write=True) as db:
        db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,attempt,created,updated) "
                   "VALUES('job','project','user','analysis','phone','digest',?,'running',1,0,0)",(encode(request),))
        job=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
        assert artifact_name(db,job,'report.html')=='OS 6.0.105vsbatch100.html'
        assert display_name(db,job)=='目标：batch105；基线：batch100'
        assert report_version_names(db,'project',dict(request,kind='startup'))['target']=='batch105'
        assert report_version_names(db,'project',dict(dataset_ids=[identity]))['target']=='batch105'
    monkeypatch.setattr(worker.tasks,'submit_trace_task',lambda *args,**kwargs:kwargs['configuration'])
    config=worker.submit_analysis(store,job,request)
    assert config['report_summary_scope']=='version' and config['frame_platform']==platform
    assert config['report_version_names']==dict(target='OS 6.0.105',baseline='batch100')


def test_new_shared_version_separates_completed_reports_without_changing_raw_analysis(environment):
    from perfsage.workbench.analysis_reuse import analysis_identity
    store,root=environment
    folder=root/'music_01'/'hitrace'
    folder.mkdir(parents=True)
    (folder/'a.sys').write_bytes(TRACE)
    (root/'inode.txt').write_text('{}')
    keys=[]
    for version in ('105','106'):
        (root/'phone.info').write_text('SWVersion: '+version)
        with store.db(write=True) as db:
            dataset(db,version,dict(sources=[dict(root_id='root',relative_path='.')]))
        prepare_dataset(store,version,workers=1)
        request=dict(dataset_ids=[version])
        with store.db() as db:
            keys.append((analysis_identity(db,'project',request,'engine'),
                         analysis_identity(db,'project',dict(request,test_case_names=['music']),'engine')))
    assert all(keys[0]+keys[1])
    assert keys[0][0]==keys[1][0] and keys[0][1]!=keys[1][1]


@pytest.mark.parametrize('values,expected',[
    ([b'SWVersion: 1.2.3',b'SWVersion: 1.2.3'],'1.2.3'),
    ([b'SWVersion: 1.2.3',b'SWVersion: 2.0'],'approved'),
    ([b'OtherSWVersion: 42',b'SWVersion: \xff'],'approved'),
])
def test_shared_version_root_selection_and_role_override(environment,values,expected):
    store,root=environment
    for index,value in enumerate(values):
        capture=root/f'music_{index}'
        (capture/'hitrace').mkdir(parents=True)
        (capture/'hitrace'/'a.sys').write_bytes(TRACE)
        (capture/'inode.txt').write_text('{}')
        (capture/'phone.info').write_bytes(value)
    identity=admit(store,[dict(root_id='root',relative_path='.')])
    prepare_dataset(store,identity,workers=2)
    request=dict(dataset_ids=[identity],dataset_roles={identity:'baseline'},test_case_name='music')
    with store.db() as db:
        assert report_version_names(db,'project',request)==dict(baseline=expected)


def test_report_filename_requires_complete_version_labels(environment):
    store,_=environment
    with store.db(write=True) as db:
        dataset(db,'both',{'version_selection':[dict(side='baseline',version_id='100'),
                                                 dict(side='target',version_id='105')]})
        dataset(db,'shared',{'sources':[dict(root_id='root',relative_path='batch/106')]})
        job=dict(project_id='project',request=dict(kind='trace',dataset_ids=['both']))
        assert artifact_name(db,job,'report.html')=='105vs100.html'
        assert artifact_name(db,job,'result.json')=='result.json'
        job['request'].update(dataset_ids=['shared'])
        assert artifact_name(db,job,'report.html')=='codrax-report.html'
        job['request'].update(test_case_names=['music'])
        assert artifact_name(db,job,'report.html')=='106.html'
        for path in ('batch/target','batch/100版本_001.ftrace'):
            db.execute("UPDATE datasets SET request=? WHERE id='shared'",
                       (encode(dict(sources=[dict(root_id='root',relative_path=path)])),))
            assert artifact_name(db,job,'report.html')=='codrax-report.html'
        job['request'].update(dataset_ids=['both','missing'],dataset_roles={'missing':'baseline'})
        assert artifact_name(db,job,'report.html')=='codrax-report.html'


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


@pytest.mark.parametrize('path,expected',[
    ('batch/V2026.09/','V2026.09'),
    (r'batch\V2026.09','V2026.09'),
    ('.','approved'),
])
def test_overview_selected_names_and_roles(environment,path,expected):
    from perfsage.vnext.legacy_report_adapter import _assemble_report
    from perfsage.vnext.report_models import ReportTotals,GroupCases,FrameCauseSummary,ReportAccounting
    from jinja2 import Environment,FileSystemLoader,select_autoescape
    from pathlib import Path
    store,_=environment
    request=dict(dataset_ids=['version','shared','version'],
                 dataset_roles={'version':'target','shared':'baseline'})
    with store.db(write=True) as db:
        dataset(db,'version',{'version_groups':[{'version_name':'V2026.10 <release>',
            'version_id':'opaque','side':'baseline'}]})
        dataset(db,'shared',{'sources':[{'root_id':'root','relative_path':path,'side':'target'}]})
        names=report_version_names(db,'project',request)
        assert names=={'target':'V2026.10 <release>','baseline':expected}
        assert report_version_names(db,'other',request)=={}
    data=_assemble_report(result={'report_version_names':names},
        profile={'has_baseline':True},comparison_summary={},totals=ReportTotals(3,2,3,0),
        frames=[],group_cases=GroupCases([],{}),roots=FrameCauseSummary([],[]),
        accounting=ReportAccounting([]))
    comparison=data['overview']['version_comparison']
    assert comparison['target_version_name']==names['target']
    assert comparison['baseline_version_name']==expected
    assert comparison['target_frame_count']==3
    assert comparison['baseline_frame_count']==2
    env=Environment(loader=FileSystemLoader(Path(__file__).resolve().parents[1]/'templates'),
                    autoescape=select_autoescape())
    html=env.get_template('pages/overview.html').render(report_data=data,layout=data['report_layout'])
    assert '<div class="metric-footnote">V2026.10 &lt;release&gt;</div>' in html
    assert f'<div class="metric-footnote">{expected}</div>' in html
