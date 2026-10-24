"""Installed-wheel HTTP/worker acceptance, using only synthetic traces.

Run with the installed venv Python, an absolute script path, and a new short
workspace. Never adds the checkout to sys.path or PYTHONPATH. No real server
or browser is opened. Credentials remain in memory.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
from urllib.parse import urlsplit
import platform
import re
import secrets
import sys
import time

# Exact root paths only. Nested names may be business facts or recovery identity.
EXCLUDED = {'run_id', 'run_dir', 'output_dir', 'workspace', 'created', 'updated',
            'created_at', 'updated_at', 'generated_at', 'generation_time',
            'elapsed_seconds', 'elapsed_ms', 'stage_metrics', 'trace_url',
            'report_path', 'analysis_path', 'output_path', 'artifact_base_url',
            'artifact', 'trace_cache', '_codrax_index', '_codrax_index_start',
            'analysis_fingerprint', '_workspace'}
ACCESS_EXCLUDED={'evidence_refs','local_trace','trace_url','baseline_trace_url','file_url',
                 'base_trace_url','source_path','trace_path','path','run_dir','workspace'}


def _viewer(value):
    if not isinstance(value,str) or any(c.isspace() or ord(c)<32 for c in value):return ''
    try:
        parsed=urlsplit(value)
        return value if parsed.scheme in ('http','https') and parsed.hostname else ''
    except ValueError:return ''


def _download_projection(value,label=False):
    """Model the download access contract; retain keys and supplied HTTP links."""
    if isinstance(value,list):return [_download_projection(x,label) for x in value]
    if isinstance(value,dict):
        result={}
        for key,item in value.items():
            if key=='evidence_refs':
                result[key]=[url for ref in item if (url:=_viewer(ref))] if isinstance(item,list) else []
            elif key in ('trace_url','baseline_trace_url','base_trace_url'):result[key]=_viewer(item)
            elif key in ACCESS_EXCLUDED:result[key]=''
            else:result[key]=_download_projection(item,
                key in ('name','title','resolved_title') or key.endswith(('_name','_names')))
        return result
    if not label and isinstance(value,str) and (value.startswith(('file:','/')) or re.match(r'^[A-Za-z]:[\\/]',value)):
        return value.replace('\\','/').rsplit('/',1)[-1]
    return value


def _typed(value):
    if isinstance(value,dict):return ('dict',tuple(sorted((k,_typed(v)) for k,v in value.items())))
    if isinstance(value,list):return ('list',tuple(_typed(v) for v in value))
    if isinstance(value,float):
        if not math.isfinite(value):raise ValueError('non-finite comparison number')
        return ('float',value.hex())
    return (type(value).__name__,value)


def download_business(value):
    """Typed business comparison after the separately declared access projection."""
    return _typed(_download_projection(value))


def semantic(value, identities=None, _path=()):
    """Typed comparison tree; exceptions are scoped to known result paths.

    Current-run history aliases and generated group IDs are the existing
    cross-entry equivalences. Unrelated nested fields are never removed.
    """
    if identities is None:
        identities = {'current_run': value.get('run_id') if isinstance(value, dict) else None,
                      'current_fingerprint': value.get('analysis_fingerprint') if isinstance(value, dict) else None}
        if isinstance(value,dict):
            for field in ('groups','formal_groups'):
                for row in value.get(field) or []:
                    for key in ('problem_id','problem_revision_id'):
                        item=row.get(key)
                        if isinstance(item,str) and item:
                            mapping=identities.setdefault(key,{})
                            mapping.setdefault(item,key+'-'+str(len(mapping)))
    if isinstance(value, list):
        return ('list',tuple(semantic(x,identities,_path+(i,)) for i,x in enumerate(value)))
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            path=_path+(key,)
            if not _path and key in EXCLUDED: continue
            if path==('deep_investigation_plan','history_dataset_id') and item and item == identities.get('current_run'):
                result[key] = ('current_run',)
                continue
            if path==('deep_investigation_plan','history_evidence_snapshot') and item and item == identities.get('current_fingerprint'):
                result[key] = ('current_analysis',)
                continue
            if (len(path)==3 and path[0] in ('groups','formal_groups') and isinstance(path[1],int)
                    and key in ('problem_id', 'problem_revision_id') and isinstance(item,str) and item):
                mapping = identities.setdefault(key, {})
                result[key] = ('generated_group_identity',mapping.setdefault(item,key+'-'+str(len(mapping))))
            else: result[key] = semantic(item, identities,path)
        return ('dict',tuple(sorted(result.items())))
    return _typed(value)


def fixture(kind='trace', frames=1):
    events = []
    def marker(tid, pid, name, stamp, tag, payload):
        events.append((stamp, '%s-%d ( %d) [000] .... %.6f: print: %s|%d|%s\n' %
                       (name, tid, pid, stamp, tag, pid, payload)))
    if kind == 'startup':
        for tid,pid,name,begin,end,label in [
            (20,20,'launcher',1,1.001,'publishMotionEvent(inputChannel=launcher, action=1)'),
            (30,30,'system_server',1.03,1.04,'startActivityInner'),
            (42,42,'app',1.10,1.25,'bindApplication'),
            (42,42,'app',1.11,1.24,'measure'),
            (42,42,'app',1.30,1.31,'activityResume'),
            (44,42,'RenderThread',1.39,1.4,'eglSwapBuffers'),
            (42,42,'app',1.45,1.50,'contentDone')]:
            marker(tid,pid,name,begin,'B',label);marker(tid,pid,name,end,'E','')
        marker(44,42,'RenderThread',1.4,'C','QueuedBuffer - com.example.app/Main#0|1')
        # A positive startup fixture needs measured RT scheduler coverage;
        # a swapBuffers slice alone cannot prove its execution state.
        events.extend([
            (1.389,'idle-0 ( 0) [001] .... 1.389000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=RenderThread next_pid=44 next_prio=120\n'),
            (1.401,'RenderThread-44 ( 42) [001] .... 1.401000: sched_switch: prev_comm=RenderThread prev_pid=44 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n'),
        ])
        finish = 1.51
    else:
        for number in range(frames):
            begin = 1 + number * .12
            marker(42,42,'app',begin,'B','Choreographer#doFrame '+str(number+1))
            marker(42,42,'app',begin+.001,'B','measure')
            marker(42,42,'app',begin+.08,'E','');marker(42,42,'app',begin+.09,'E','')
        finish = 1 + (frames-1)*.12 + .20
        if kind == 'fence-gap':
            marker(555,555,'surfaceflinger',1.091,'B','Waiting for PresentFence')
            marker(555,555,'surfaceflinger',1.18,'E','')
    events.extend([(.99,'other-20 ( 20) [000] .... 0.990000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=42\n'),
                   (finish,'app-42 ( 42) [000] .... %.6f: sched_switch: prev_pid=42 prev_state=S ==> next_pid=20\n'%finish)])
    return ''.join(line for _,line in sorted(events)).encode()


def write(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temp, path)


def verify(workspace, output, timeout=600, crash=True):
    import perfsage
    package = Path(perfsage.__file__).resolve()
    package.relative_to(Path(sys.prefix).resolve())  # fail closed on source imports
    checkout_src = Path(__file__).resolve().parents[1] / 'src'
    assert not any(Path(p).resolve() == checkout_src for p in os.environ.get('PYTHONPATH','').split(os.pathsep) if p)
    workspace, output = Path(workspace).resolve(), Path(output).resolve()
    assert not (workspace/'service.sqlite').exists(), 'new workspace required'
    workspace.mkdir(parents=True, exist_ok=True)
    os.chdir(workspace)
    report = dict(schema='workbench-installed/1', status='running', installed_package=str(package),
        executable=sys.executable, prefix=sys.prefix, cwd=str(Path.cwd()), platform=platform.platform(),
        comparison_exclusions=['/'+key for key in sorted(EXCLUDED)],
        identity_normalization=['/groups/*/problem_id','/groups/*/problem_revision_id',
            '/formal_groups/*/problem_id','/formal_groups/*/problem_revision_id',
            '/deep_investigation_plan/history_dataset_id (current run only)',
            '/deep_investigation_plan/history_evidence_snapshot (current analysis only)'],
        download_access_projection=sorted(ACCESS_EXCLUDED),download_absolute_paths='basename except labels',
        retained='frame/event times, durations_ms, roots/order, findings, coverage, influence and evidence',
        checks=[], crash={'requested':crash, 'lease_wait_limit_seconds':120})
    write(output, report)
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    from perfsage.workbench.storage import Store, identity, encode
    from perfsage.workbench.auth import Auth
    from perfsage.workbench.scheduler import Scheduler, TERMINAL
    from perfsage.workbench.contracts import API_PREFIX as API
    from perfsage.workbench.worker import execution_workspace
    from perfsage.workbench.result_artifact_names import INTERNAL_NAMES
    from perfsage.vnext import tasks, configuration
    from perfsage.vnext.result_store import read_result
    from perfsage import startup_report
    startup_source_assets=Path(startup_report.__file__).resolve().parents[2]/'static'
    assert not startup_source_assets.is_dir(), 'installed Startup must exercise prefix fallback'
    assert (Path(sys.prefix)/'static'/'report.css').is_file()
    report['startup_assets']=dict(source_candidate=str(startup_source_assets),
                                  fallback=str(Path(sys.prefix)/'static'))
    store = Store(workspace/'s').initialize(); auth = Auth(store)
    password = secrets.token_urlsafe(24)
    user = auth.create_user('installed-verifier', password, admin=True)
    project = auth.create_project(user,'安装态合成验收',user['id'])['id']
    config = json.loads(Path(configuration.__file__).with_name('default_config.json').read_text(encoding='utf-8'))
    config.update(workers=1,backend='python',history_runs=[])
    for key in ('llm','codrax','trace_conversion','io_conversion'): config[key]['enabled']=False
    config['jank_detection']['mode']='frame_duration'
    profile = identity('profile')
    with store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,project_id,name,config) VALUES(?,?,?,?)',(profile,project,'合成',encode(config)))
    scheduler = Scheduler(store, {'workers':1,'task_timeout_seconds':timeout})
    app = create_app(store.root,hosts=('testserver',),origins=('http://testserver',),scheduler=scheduler)
    def row(jid):
        with store.db() as db: return dict(db.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone())
    def poll(client,jid,limit=timeout):
        started=time.monotonic()
        while time.monotonic()-started < limit:
            scheduler.tick()
            response=client.get(API+'/jobs/'+jid);assert response.status_code==200
            job=row(jid)
            if job['status'] in TERMINAL or job['status']=='recovery_required':return job
            time.sleep(.1)
        raise TimeoutError('job polling limit')
    def admit(client,kind,frames=1,windows_count=1):
        response=client.post(API+'/projects/'+project+'/uploads',params={'name':kind+'.ftrace'},content=fixture(kind,frames))
        assert response.status_code==202, response.text
        upload=response.json();assert poll(client,upload['job']['id'])['status']=='completed'
        request=dict(request_key=secrets.token_hex(12),dataset_ids=[upload['id']],profile_id=profile,kind=kind)
        if kind!='trace':request['windows']=[dict(asset_id=upload['asset_id'],row=i+1,application_name='app',start_ms=1000,end_ms=1500 if kind=='startup' else 1185) for i in range(windows_count)]
        response=client.post(API+'/projects/'+project+'/jobs',json=request)
        assert response.status_code==202,response.text
        with store.db() as db:
            entry=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(upload['id'],)).fetchone()[0])['entries'][0]
        return response.json()['id'],request,entry
    def running(client,kind):
        jid,_,_=admit(client,kind,frames=50 if kind=='trace' else 1,windows_count=32)
        begin=time.monotonic()
        while time.monotonic()-begin<timeout:
            scheduler.tick();job=row(jid)
            if job['engine_run_id']:
                status=tasks.task_status(execution_workspace(store,job),job['engine_run_id'])
                if status.get('lease_active') and jid in scheduler.active:return jid,job
            assert job['status'] not in TERMINAL, 'worker completed before fault injection: '+kind
            time.sleep(.02)
        raise TimeoutError('no real running lease: '+kind)
    try:
        with TestClient(app,base_url='http://testserver',headers={'origin':'http://testserver'}) as client:
            login=client.post(API+'/login',json={'username':'installed-verifier','password':password});assert login.status_code==200
            client.headers['x-csrf-token']=login.json()['csrf'];password=None
            for asset in ('/','/web/app.js','/web/style.css'):
                response=client.get(asset);assert response.status_code==200 and len(response.content)>100
            report['checks'].append(dict(name='installed_static_assets',status='passed'))
            scheduler.start(background=False)
            for kind in ('trace','fence-gap','startup'):
                jid,request,entry=admit(client,kind);job=poll(client,jid);assert job['status']=='completed',job['error_code']
                actual_status=tasks.task_status(execution_workspace(store,job),job['engine_run_id'])
                direct_root=workspace/('d'+kind)
                # Compare the same admitted business input, including normalized
                # intensity/budget and dataset role, rather than a raw profile.
                admitted_request=json.loads(job['request'])
                from perfsage.analysis_intensity import apply_intensity
                admitted_config=apply_intensity(admitted_request['configuration'],
                                                admitted_request.get('analysis_intensity','medium'))
                allocation=json.loads(job['projection'] or '{}').get('allocated_workers')
                if allocation is not None:admitted_config['workers']=allocation
                if 'frame_platform' in admitted_request:admitted_config['frame_platform']=admitted_request['frame_platform']
                if kind=='trace':direct=tasks.submit_trace_task(direct_root,'direct',[entry['path']],configuration=admitted_config)
                else:
                    windows=[dict(w,trace=entry['path'],side=entry.get('side','target')) for w in request['windows']]
                    for w in windows:w.pop('asset_id')
                    direct=tasks.submit_window_task(direct_root,'direct',windows,kind=kind,configuration=admitted_config)
                direct=tasks.execute_task(direct_root,direct['run_id']);assert direct['status']=='completed'
                name='analysis.json' if kind=='trace' else 'result.json'
                actual=read_result(Path(actual_status['artifacts'][name]))
                expected=read_result(Path(direct['artifacts'][name]))
                assert semantic(actual)==semantic(expected),kind+' business comparison'
                artifacts=client.get(API+'/jobs/'+jid+'/artifacts');assert artifacts.status_code==200
                with store.db() as db: published=[dict(r) for r in db.execute('SELECT * FROM artifacts WHERE job_id=?',(jid,))]
                for artifact in published:
                    download=client.get(API+'/artifacts/'+artifact['id']+'/download')
                    if artifact['name'] in INTERNAL_NAMES:
                        assert download.status_code==404
                        continue
                    assert download.status_code==200
                    assert 'attachment' in download.headers['content-disposition']
                    if artifact['media_type']=='application/json':
                        original=read_result(Path(artifact['path']))
                        assert download_business(download.json())==download_business(original), 'download business projection'
                    else:assert hashlib.sha256(download.content).hexdigest()==artifact['sha256']
                    if artifact['name']=='report.html':
                        online=client.get(API+'/artifacts/'+artifact['id']+'/online',params={'load_id':secrets.token_urlsafe(24)})
                        assert online.status_code==200 and b'<html' in online.content.lower()
                        csp=online.headers['content-security-policy'];assert 'sandbox allow-scripts' in csp and 'allow-same-origin' not in csp
                        assert b'file://' not in online.content
                assert any(a['name']=='report.html' for a in published)
                report['checks'].append(dict(name=kind,status='passed',business_equal=True,download_count=len(published),online=True,
                    installed_startup_template_fallback=kind=='startup'))
                write(output,report)
            if crash:
                report['crash']['cases']=[];pending=[]
                for kind in ('trace','fence-gap','startup'):
                    jid,job=running(client,kind)
                    before={key:job[key] for key in ('request','engine_request_id','engine_run_id')}
                    scheduler.active[jid]['tree'].terminate()
                    lost=poll(client,jid,30);assert lost['status']=='recovery_required'
                    scheduler.stop();scheduler.start(background=False)
                    restarted=row(jid)
                    assert restarted['status']=='recovery_required' and all(restarted[k]==v for k,v in before.items())
                    case=dict(kind=kind,status='waiting',before_run_id=job['engine_run_id'],recovery_required=True,
                        scheduler_restart=True,real_lease_active=True,request_sha256=hashlib.sha256(job['request'].encode()).hexdigest(),
                        frozen_budget=json.loads(job['request'])['configuration'].get('budgets'))
                    report['crash']['cases'].append(case);pending.append((jid,job,before,case));write(output,report)
                # Explicitly resume all three. Read-only lease observation excludes
                # subsequent dispatch/spawn time and never alters engine metadata.
                for jid,job,before,case in pending:
                    response=client.post(API+'/jobs/'+jid+'/resume');assert response.status_code==202,response.text
                    case['wait_started']=time.monotonic()
                remaining=list(pending)
                while remaining:
                    for item in list(remaining):
                        jid,job,before,case=item
                        status=tasks.task_status(execution_workspace(store,row(jid)),before['engine_run_id'])
                        elapsed=time.monotonic()-case['wait_started']
                        assert elapsed<120, 'lease wait exceeded 120 seconds: '+case['kind']
                        if not status.get('lease_active'):
                            case['lease_wait_seconds']=elapsed;case.pop('wait_started');remaining.remove(item);write(output,report)
                    if remaining:time.sleep(.05)
                for jid,job,before,case in pending:
                    dispatch=time.monotonic();resumed=poll(client,jid)
                    assert resumed['status']=='completed',resumed['error_code']
                    assert all(resumed[key]==value for key,value in before.items()), 'resume changed frozen request or identity'
                    assert resumed['attempt']>job['attempt']
                    case.update(status='passed',after_run_id=resumed['engine_run_id'],request_unchanged=True,
                        budget_settings_unchanged=True,attempt=resumed['attempt'],dispatch_and_execution_seconds=time.monotonic()-dispatch)
                    write(output,report)
                report['crash']['status']='passed'
            else: report['crash']['status']='skipped_by_explicit_cli'
            report['cancellation']=[]
            for kind in ('trace','fence-gap','startup'):
                jid,job=running(client,kind)
                before={k:job[k] for k in ('request','engine_request_id','engine_run_id')}
                response=client.post(API+'/jobs/'+jid+'/cancel');assert response.status_code==202
                cancelled=poll(client,jid);assert cancelled['status']=='cancelled' and cancelled['cancel_requested']
                # Reap the previous owner before its explicit successor.
                reap_deadline=time.monotonic()+30
                while jid in scheduler.active:
                    assert time.monotonic()<reap_deadline, 'cancelled worker tree did not exit'
                    scheduler.tick();time.sleep(.05)
                response=client.post(API+'/jobs/'+jid+'/resume');assert response.status_code==202
                resumed=poll(client,jid);assert resumed['status']=='completed',resumed['error_code']
                assert all(resumed[k]==v for k,v in before.items())
                report['cancellation'].append(dict(kind=kind,status='passed',engine_run_id=resumed['engine_run_id'],
                    real_running_cancel=True,explicit_resume=True,request_and_budget_unchanged=True));write(output,report)
            report['partial_inputs']=[]
            for kind in ('trace','fence-gap','startup'):
                directory=workspace/('p'+kind);directory.mkdir()
                (directory/'good.ftrace').write_bytes(fixture(kind));(directory/'unsupported.bin').write_bytes(b'synthetic unsupported input')
                root_id=identity('root')
                with store.db(write=True) as db:db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',(root_id,project,str(directory),'合成部分失败'))
                response=client.post(API+'/projects/'+project+'/datasets',json={'sources':[{'root_id':root_id,'relative_path':'.'}]})
                assert response.status_code==202;accepted=response.json()
                prep=poll(client,accepted['job']['id']);assert prep['status']=='partial'
                with store.db() as db:manifest=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(accepted['id'],)).fetchone()[0])
                assert len(manifest['entries'])==1 and manifest['errors']
                request=dict(request_key=secrets.token_hex(12),dataset_ids=[accepted['id']],profile_id=profile,kind=kind)
                if kind!='trace':request['windows']=[dict(asset_id=manifest['entries'][0]['asset_id'],application_name='app',start_ms=1000,end_ms=1500 if kind=='startup' else 1185)]
                response=client.post(API+'/projects/'+project+'/jobs',json=request);assert response.status_code==202,response.text
                jid=response.json()['id'];completed=poll(client,jid);assert completed['status']=='partial'
                assert json.loads(completed['projection'])['input_error_count']>0
                assert tasks.task_status(execution_workspace(store,completed),completed['engine_run_id'])['status']=='completed'
                artifacts=client.get(API+'/jobs/'+jid+'/artifacts');assert artifacts.status_code==200
                report['partial_inputs'].append(dict(kind=kind,status='passed',preparation='partial',service='partial',
                    engine_accepted_subset='completed',excluded_inputs=len(manifest['errors'])));write(output,report)
            report['status']='passed'
    except BaseException as exc:
        report['status']='failed';report['failure_type']=type(exc).__name__;report['failure']=str(exc)
        raise
    finally:
        scheduler.stop();write(output,report)
    return report


def verify_budget(workspace,output,timeout=600):
    """Real installed HTTP profile budget; preserve deferred scope in artifacts."""
    import perfsage
    package=Path(perfsage.__file__).resolve();package.relative_to(Path(sys.prefix).resolve())
    workspace,output=Path(workspace).resolve(),Path(output).resolve()
    assert not (workspace/'service.sqlite').exists();workspace.mkdir(parents=True,exist_ok=True);os.chdir(workspace)
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    from perfsage.workbench.storage import Store,identity,encode
    from perfsage.workbench.auth import Auth
    from perfsage.workbench.scheduler import Scheduler,TERMINAL
    from perfsage.workbench.contracts import API_PREFIX as API
    from perfsage.workbench.worker import execution_workspace
    from perfsage.vnext import tasks,configuration
    store=Store(workspace).initialize();auth=Auth(store);password=secrets.token_urlsafe(24)
    user=auth.create_user('budget-verifier',password,admin=True)
    project=auth.create_project(user,'安装态预算合成验收',user['id'])['id']
    config=json.loads(Path(configuration.__file__).with_name('default_config.json').read_text(encoding='utf-8'))
    config.update(workers=1,backend='python',history_runs=[])
    for key in ('llm','codrax','trace_conversion','io_conversion'):config[key]['enabled']=False
    config['jank_detection']['mode']='external';config['budgets']['max_unlabelled_observations']=1
    profile=identity('profile')
    with store.db(write=True) as db:db.execute('INSERT INTO profiles(id,project_id,name,config) VALUES(?,?,?,?)',(profile,project,'受限合成预算',encode(config)))
    report=dict(schema='workbench-installed-budget/1',status='running',installed_package=str(package),cwd=str(workspace),
        frozen_budgets=config['budgets'],frames=20)
    write(output,report);scheduler=Scheduler(store,{'workers':1,'task_timeout_seconds':timeout})
    app=create_app(workspace,hosts=('testserver',),origins=('http://testserver',),scheduler=scheduler)
    def wait(client,jid):
        started=time.monotonic()
        while time.monotonic()-started<timeout:
            scheduler.tick();response=client.get(API+'/jobs/'+jid);assert response.status_code==200
            with store.db() as db:job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(jid,)).fetchone())
            if job['status'] in TERMINAL or job['status']=='recovery_required':return job
            time.sleep(.1)
        raise TimeoutError('budget job timeout')
    try:
        with TestClient(app,base_url='http://testserver',headers={'origin':'http://testserver'}) as client:
            login=client.post(API+'/login',json={'username':'budget-verifier','password':password});assert login.status_code==200
            client.headers['x-csrf-token']=login.json()['csrf'];password=None;scheduler.start(background=False)
            # External mode without labels exercises unlabelled materialization.
            # The last genuine frame is a robust duration outlier; both it and
            # a normal representative are planned, so budget=1 omits one.
            content=fixture(frames=20).replace(b'3.360000:',b'3.500000:').replace(b'3.370000:',b'3.510000:').replace(b'3.480000:',b'3.550000:')
            response=client.post(API+'/projects/'+project+'/uploads',params={'name':'budget.ftrace'},content=content)
            assert response.status_code==202;upload=response.json();assert wait(client,upload['job']['id'])['status']=='completed'
            response=client.post(API+'/projects/'+project+'/jobs',json=dict(request_key='budget-real',dataset_ids=[upload['id']],profile_id=profile,kind='trace',mode='external'))
            assert response.status_code==202;job=wait(client,response.json()['id'])
            assert job['status'] in ('completed','partial'),job['error_code']
            assert json.loads(job['request'])['configuration']['budgets']==config['budgets']
            status=tasks.task_status(execution_workspace(store,job),job['engine_run_id'])
            payload=json.loads(Path(status['artifacts']['analysis.json']).read_text(encoding='utf-8'))
            report.update(service_status=job['status'],engine_run_id=job['engine_run_id'],coverage=payload.get('coverage'),
                limitations=payload.get('limitations'),fragment_inventory=payload.get('fragment_inventory'),
                population_discovery=payload.get('population_discovery'),grouping_coverage=payload.get('grouping_coverage'))
            # Save actual output before asserting its budget semantics.
            write(output,report)
            inventory=payload.get('fragment_inventory',{})
            assert inventory.get('status')=='budget_exhausted', 'no actual exhausted fragment inventory'
            assert inventory.get('omitted_planned_fragments',0)>0, 'no retained deferred fragments'
            assert any('budget_exhausted' in reason for reason in payload.get('limitations',[]))
            downloaded=None
            with store.db() as db:artifact=dict(db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='analysis.json'",(job['id'],)).fetchone())
            response=client.get(API+'/artifacts/'+artifact['id']+'/download');assert response.status_code==200
            downloaded=response.json();assert downloaded['fragment_inventory']==inventory
            assert downloaded['coverage']==payload['coverage'] and downloaded['limitations']==payload['limitations']
            report.update(status='passed',download_preserves_budget_and_coverage=True,full_coverage_claim=False)
    except BaseException as exc:
        report.update(status='failed',failure_type=type(exc).__name__,failure=str(exc));raise
    finally:scheduler.stop();write(output,report)
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',required=True);parser.add_argument('--output',required=True)
    parser.add_argument('--timeout-seconds',type=float,default=600)
    parser.add_argument('--skip-crash',action='store_true')
    parser.add_argument('--budget-only',action='store_true')
    args=parser.parse_args()
    args.workspace=str(Path(args.workspace).resolve());args.output=str(Path(args.output).resolve())
    result=verify_budget(args.workspace,args.output,args.timeout_seconds) if args.budget_only else verify(args.workspace,args.output,args.timeout_seconds,not args.skip_crash)
    print(json.dumps({'status':result['status'],'report':str(Path(args.output).resolve())}))
