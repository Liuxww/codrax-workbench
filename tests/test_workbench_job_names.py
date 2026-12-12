"""Task names use registered metadata, without accessing shared files or providers."""
import json
import pytest
from test_workbench_inputs import environment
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
