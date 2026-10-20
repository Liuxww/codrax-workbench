import json
from pathlib import Path

import pytest

from perfsage.workbench import worker
from perfsage.workbench.contracts import public_job
from test_workbench_execution import service,prepared_request,create_job


@pytest.mark.parametrize('kind,application,status',[
    ('trace','com.missing.app','application_not_observed'),
    ('startup','com.example.app','no_startup_observed'),
])
def test_application_check_reaches_published_overview_and_dialogue(service,kind,application,status):
    request,_=prepared_request(service,'trace')
    request.update(kind=kind,application_name=application,frame_platform='aosp')
    job=create_job(service,'requested-'+kind,request)
    worker.execute_job(service,job['id'],1)
    with service.db() as db:
        saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone())
        report=db.execute("SELECT path FROM artifacts WHERE job_id=? AND name='report.html'",(job['id'],)).fetchone()
    assert saved['status'] in ('completed','partial'),json.loads(saved['projection'])
    assert report
    html=Path(report['path']).read_text('utf8')
    assert 'data-application-check' in html and '已检查' in html and '保留默认分析结果' in html
    checks=public_job(saved)['progress']['application_checks']
    assert checks[0]['status']==status
    assert checks[0]['requested_application']==application


@pytest.mark.parametrize('window_label',['com.missing.app','自动识别'])
def test_missing_application_preserves_a_real_published_startup(service,window_label):
    request,_=prepared_request(service,'startup')
    request.update(application_name='com.missing.app',frame_platform='aosp')
    request['windows'][0]['application_name']=window_label
    job=create_job(service,'requested-startup-fallback',request)
    worker.execute_job(service,job['id'],1)
    with service.db() as db:
        saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone())
        report=db.execute("SELECT path FROM artifacts WHERE job_id=? AND name='report.html'",(job['id'],)).fetchone()
    assert saved['status'] in ('completed','partial'),json.loads(saved['projection'])
    assert report
    html=Path(report['path']).read_text('utf8')
    assert 'com.example.app' in html
    assert '保留默认分析结果' in html
    check=public_job(saved)['progress']['application_checks'][0]
    assert check['selection']=='default_analysis'
    assert check['status']=='application_not_observed'
