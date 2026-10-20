"""Installed HTTP input combinations with real engines; synthetic data only."""
import argparse
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import secrets
import sys
import time
from verify_workbench_installed import fixture,semantic,write


def xlsx(rows):
    from openpyxl import Workbook
    workbook=Workbook();sheet=workbook.active
    sheet.append(['trace_path','start_ms','end_ms','application_name','test_case_name','operation_name'])
    for row in rows:sheet.append([row.get(key) for key in ('trace','start_ms','end_ms','application_name','test_case_name','operation_name')])
    stream=BytesIO();workbook.save(stream);return stream.getvalue()


def verify(workspace,output,timeout=600):
    import perfsage
    package=Path(perfsage.__file__).resolve();package.relative_to(Path(sys.prefix).resolve())
    workspace,output=Path(workspace).resolve(),Path(output).resolve()
    assert not (workspace/'s'/'service.sqlite').exists();workspace.mkdir(parents=True,exist_ok=True);os.chdir(workspace)
    from fastapi.testclient import TestClient
    from perfsage.workbench.storage import Store,identity,encode
    from perfsage.workbench.auth import Auth
    from perfsage.workbench.app import create_app
    from perfsage.workbench.scheduler import Scheduler,TERMINAL
    from perfsage.workbench.worker import execution_workspace
    from perfsage.workbench.contracts import API_PREFIX as API
    from perfsage.vnext import tasks,configuration
    from perfsage.vnext.window_inputs import read_windows,validate_window_rows
    store=Store(workspace/'s').initialize();auth=Auth(store);password=secrets.token_urlsafe(24)
    user=auth.create_user('input-verifier',password,admin=True);project=auth.create_project(user,'安装态合成输入',user['id'])['id']
    config=json.loads(Path(configuration.__file__).with_name('default_config.json').read_text(encoding='utf-8'))
    config.update(workers=1,backend='python',history_runs=[])
    for key in ('llm','codrax','trace_conversion','io_conversion'):config[key]['enabled']=False
    config['jank_detection']['mode']='external';profile=identity('profile')
    root=workspace/'r';root.mkdir();root_id=identity('root')
    with store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,project_id,name,config) VALUES(?,?,?,?)',(profile,project,'合成外部输入',encode(config)))
        db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',(root_id,project,str(root),'合成授权根'))
    scheduler=Scheduler(store,{'workers':1,'task_timeout_seconds':timeout})
    app=create_app(store.root,hosts=('testserver',),origins=('http://testserver',),scheduler=scheduler)
    report=dict(schema='workbench-installed-inputs/1',status='running',installed_package=str(package),cwd=str(workspace),
                timestamp_unit='ms',checks=[],comparison='same installed public tasks facade; exclusions in installed verifier')
    write(output,report)
    def wait(client,jid):
        start=time.monotonic()
        while time.monotonic()-start<timeout:
            scheduler.tick();response=client.get(API+'/jobs/'+jid);assert response.status_code==200
            with store.db() as db:job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone())
            if job['status'] in TERMINAL or job['status']=='recovery_required':return job
            time.sleep(.1)
        raise TimeoutError('input combination job timeout')
    def dataset(client,sources):
        response=client.post(API+'/projects/'+project+'/datasets',json={'sources':sources});assert response.status_code==202,response.text
        accepted=response.json();job=wait(client,accepted['job']['id']);assert job['status']=='completed',job['error_code']
        return accepted['id']
    def upload(client,name,data,kind='windows',success=True):
        response=client.post(API+'/projects/'+project+'/uploads',params={'name':name,'kind':kind},content=data)
        assert response.status_code==202,response.text
        accepted=response.json();job=wait(client,accepted['job']['id'])
        assert job['status']==('completed' if success else 'failed'),job['error_code']
        return accepted['id']
    def submit(client,datasets,kind,**extra):
        response=client.post(API+'/projects/'+project+'/jobs',json=dict(request_key=secrets.token_hex(12),dataset_ids=datasets,profile_id=profile,kind=kind,**extra))
        assert response.status_code==202,response.text
        return wait(client,response.json()['id'])
    def payload(status,kind):return json.loads(Path(status['artifacts']['analysis.json' if kind=='trace' else 'result.json']).read_text(encoding='utf-8'))
    try:
        with TestClient(app,base_url='http://testserver',headers={'origin':'http://testserver'}) as client:
            login=client.post(API+'/login',json={'username':'input-verifier','password':password});assert login.status_code==200
            client.headers['x-csrf-token']=login.json()['csrf'];password=None;scheduler.start(background=False)
            names=['target-a.ftrace','target-b.ftrace','baseline.ftrace']
            for index,name in enumerate(names):
                content=fixture().replace(b'|measure',('|measure_variant_'+str(index)).encode())
                if index==2:content=content.replace(b'1.080000:',b'1.050000:').replace(b'1.090000:',b'1.060000:')
                (root/name).write_bytes(content)
            assert len({hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names})==3
            traces=dataset(client,[dict(root_id=root_id,relative_path=name,side='baseline' if index==2 else 'target') for index,name in enumerate(names)])
            records=[dict(record_id='metric-'+str(index),metric_kind='jank',metric_definition_id='external-jank',definition_revision='1',
                side='baseline' if index==2 else 'target',count=0 if index==2 else index+1,sample_id='synthetic-sample',
                locations=[dict(trace_id=name,thread_id=42,unit='ms',start=1000,end=1060 if index==2 else 1090)]) for index,name in enumerate(names)]
            metrics=upload(client,'metrics.json',json.dumps({'records':records}).encode(),kind='metrics')
            job=submit(client,[traces,metrics],'trace',mode='external');assert job['status']=='completed',job['error_code']
            actual_status=tasks.task_status(execution_workspace(store,job),job['engine_run_id'])
            with store.db() as db:metric_path=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(metrics,)).fetchone()[0])['entries'][0]['path']
            direct_root=workspace/'dt';direct=tasks.submit_trace_task(direct_root,'direct',[str(root/name) for name in names[:2]],baseline=[str(root/names[2])],metrics=metric_path,configuration=config)
            direct=tasks.execute_task(direct_root,direct['run_id']);assert direct['status']=='completed'
            actual=payload(actual_status,'trace');assert semantic(actual)==semantic(payload(direct,'trace'))
            assert len(actual['sources'])==3 and len(actual['metrics'])==3
            assert actual['coverage']['matched_metrics']==3 and actual['coverage']['unresolved_metrics']==0
            assert {s['side'] for s in actual['sources']}=={'target','baseline'}
            report['checks'].append(dict(name='distinct_target_baseline_metrics',status='passed',sources=3,metrics=3,matched_metrics=3,business_equal=True));write(output,report)
            for kind in ('fence-gap','startup'):
                name=kind+'.ftrace';(root/name).write_bytes(fixture(kind))
                trace_dataset=dataset(client,[dict(root_id=root_id,relative_path=name)])
                rows=[dict(trace=str(root/name),start_ms=1000,end_ms=1500 if kind=='startup' else 1185,
                    application_name='app',test_case_name='合成用例',operation_name='合成操作')]
                for extension in ('json','xlsx'):
                    data=json.dumps({'windows':rows}).encode() if extension=='json' else xlsx(rows)
                    windows=upload(client,kind+'.'+extension,data)
                    job=submit(client,[trace_dataset,windows],kind);assert job['status']=='completed',job['error_code']
                    actual_status=tasks.task_status(execution_workspace(store,job),job['engine_run_id'])
                    with store.db() as db:window_path=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(windows,)).fetchone()[0])['entries'][0]['path']
                    direct_rows=validate_window_rows(rows) if extension=='json' else read_windows(window_path)
                    for row in direct_rows:row['trace_url']=''
                    direct_root=workspace/('d'+kind+extension)
                    direct=tasks.submit_window_task(direct_root,'direct',direct_rows,kind=kind,configuration=config)
                    direct=tasks.execute_task(direct_root,direct['run_id']);assert direct['status']=='completed'
                    assert semantic(payload(actual_status,kind))==semantic(payload(direct,kind))
                    report['checks'].append(dict(name=kind+'_'+extension,status='passed',actual_engine_run=job['engine_run_id'],business_equal=True,
                        route='HTTP upload -> background prepare -> worker -> public facade'));write(output,report)
                for failure,bad in [('missing_application',dict(rows[0])),('reversed_interval',dict(rows[0],end_ms=999))]:
                    if failure=='missing_application':bad.pop('application_name')
                    for extension in ('json','xlsx'):
                        data=json.dumps({'windows':[bad]}).encode() if extension=='json' else xlsx([bad])
                        upload(client,'invalid-'+kind+'-'+failure+'.'+extension,data,success=False)
                        report['checks'].append(dict(name=kind+'_'+extension+'_'+failure,status='passed',preparation_rejected=True))
                unregistered=dict(rows[0],trace=str(workspace/'outside.ftrace'))
                windows=upload(client,'unregistered-'+kind+'.json',json.dumps([unregistered]).encode())
                job=submit(client,[trace_dataset,windows],kind)
                assert job['status']=='failed' and not job['engine_run_id']
                report['checks'].append(dict(name=kind+'_unregistered_reference',status='passed',analysis_rejected_before_facade=True));write(output,report)
            report['status']='passed'
    except BaseException as exc:
        report.update(status='failed',failure_type=type(exc).__name__,failure=str(exc));raise
    finally:scheduler.stop();write(output,report)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--workspace',required=True);parser.add_argument('--output',required=True)
    parser.add_argument('--timeout-seconds',type=float,default=600);args=parser.parse_args()
    args.workspace=str(Path(args.workspace).resolve());args.output=str(Path(args.output).resolve())
    result=verify(args.workspace,args.output,args.timeout_seconds)
    print(json.dumps({'status':result['status'],'report':args.output}))
