"""Small, real service scenarios against isolated synthetic inputs."""
from contextlib import contextmanager
from copy import deepcopy
import base64
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import os
from pathlib import Path
from threading import Thread
import time
from unittest.mock import patch


SERVICE_SCENARIOS=('single_trace','multiple_traces','trace_comparison','marker_analysis','fence_window',
                   'startup_window','startup_discovery','version_target','version_comparison')


def baseline_trace(raw):
    return raw.replace(b'1.080000:',b'1.050000:').replace(b'1.090000:',b'1.060000:')


def verify_trace_result(analysis,targets,baselines):
    assert analysis['findings'] and analysis['metrics']
    assert analysis['coverage']['analyzed']==targets+baselines,analysis['coverage']
    assert analysis['target_source_count']==targets
    assert analysis['baseline_source_count']==baselines
    assert {source['side'] for source in analysis['sources']}==({'target','baseline'} if baselines else {'target'})
    metrics=[row for row in analysis['metrics'] if row['metric_definition_id']=='frame_duration']
    assert sorted((row['side'],row['duration_ns']) for row in metrics)==sorted(
        [('target',90000000)]*targets+[('baseline',60000000)]*baselines)


def startup_discovery_trace():
    # Same launch/draw identity shape as the existing native startup fixture.
    rows=[
        'launcher-2 (2) [002] .... 1.970000: print: B|2|publishMotionEvent(inputChannel=com.launcher/home, action=1)',
        'launcher-2 (2) [002] .... 1.971000: print: E',
        'system_server-1 (1) [002] .... 1.980000: print: B|1|startActivityInner',
        'system_server-1 (1) [002] .... 1.981000: print: E',
        'system_server-1 (1) [002] .... 1.985000: print: C|1|Start proc: com.example.app',
        'com.example.app-100 (100) [000] .... 1.990000: print: B|100|bindApplication',
        'com.example.app-100 (100) [000] .... 1.991000: print: E',
        'com.example.app-100 (100) [000] .... 2.000000: print: B|100|activityStart',
        'com.example.app-100 (100) [000] .... 2.001000: print: E',
        'com.example.app-100 (100) [000] .... 2.010000: print: B|100|activityResume',
        'com.example.app-100 (100) [000] .... 2.011000: print: E',
        'com.example.app-100 (100) [000] .... 2.020000: print: B|100|Choreographer#doFrame 91',
        'RenderThread-101 (100) [001] .... 2.025000: print: B|101|DrawFrames 91',
        'com.example.app-100 (100) [000] .... 2.030000: print: E',
        'com.example.app-100 (100) [000] .... 2.035000: print: C|100|QueuedBuffer - com.example.app/surface',
        'RenderThread-101 (100) [001] .... 2.040000: print: E',
    ]
    for cpu,tid in ((0,100),(1,101)):
        rows.extend(['other-20 (20) [%03d] .... 1.900000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=%d'%(cpu,tid),
            '%s-%d (100) [%03d] .... 2.100000: sched_switch: prev_pid=%d prev_state=S ==> next_pid=20'%
            ('com.example.app' if tid==100 else 'RenderThread',tid,cpu,tid)])
    rows.sort(key=lambda line:float(line.split(' .... ')[1].split(':')[0]))
    return ('\n'.join(rows)+'\n').encode()


def window_trace(kind):
    events=[]
    def marker(tid,pid,name,stamp,tag,payload):
        if tid==42:name='com.example.app'
        events.append((stamp,'%s-%d ( %d) [000] .... %.6f: print: %s|%d|%s\n' %
                       (name,tid,pid,stamp,tag,pid,payload)))
    if kind=='startup':
        for tid,pid,name,stamp,tag,payload in (
            (20,20,'launcher',1.0,'B','publishMotionEvent(inputChannel=launcher, action=1)'),
            (20,20,'launcher',1.001,'E',''),(30,30,'system_server',1.03,'B','startActivityInner'),
            (30,30,'system_server',1.04,'E',''),(30,30,'system_server',1.09,'C','Start proc: com.example.app'),
            (42,42,'app',1.10,'B','bindApplication'),
            (42,42,'app',1.11,'B','measure'),(42,42,'app',1.24,'E',''),(42,42,'app',1.25,'E',''),
            (42,42,'app',1.26,'B','activityStart'),(42,42,'app',1.27,'E',''),
            (42,42,'app',1.30,'B','activityResume'),(42,42,'app',1.31,'E',''),
            (42,42,'app',1.35,'B','Choreographer#doFrame 91'),
            (44,42,'RenderThread',1.36,'B','DrawFrames 91'),(42,42,'app',1.38,'E',''),
            (44,42,'RenderThread',1.39,'B','eglSwapBuffers'),(44,42,'RenderThread',1.40,'E',''),
            (44,42,'RenderThread',1.405,'E',''),
            (555,555,'surfaceflinger',1.401,'C','Present Fence Layer - com.example.app/Main#0|1'),
            (42,42,'app',1.45,'B','contentDone'),(42,42,'app',1.50,'E','')):
            marker(tid,pid,name,stamp,tag,payload)
        end=1.51
    else:
        marker(42,42,'app',1.0,'B','Choreographer#doFrame 1')
        marker(42,42,'app',1.001,'B','measure')
        marker(42,42,'app',1.08,'E','');marker(42,42,'app',1.09,'E','')
        marker(555,555,'surfaceflinger',1.091,'B','Waiting for PresentFence')
        marker(555,555,'surfaceflinger',1.18,'E','');end=1.20
    events.extend([(.99,'other-20 ( 20) [000] .... 0.990000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=42\n'),
        (end,'com.example.app-42 ( 42) [000] .... %.6f: sched_switch: prev_pid=42 prev_state=S ==> next_pid=20\n'%end)])
    if kind=='startup':
        events.extend([(.99,'other-21 ( 21) [001] .... 0.990000: sched_switch: prev_pid=21 prev_state=R ==> next_pid=44\n'),
            (end,'RenderThread-44 ( 42) [001] .... %.6f: sched_switch: prev_pid=44 prev_state=S ==> next_pid=21\n'%end)])
    return ''.join(line for _,line in sorted(events)).encode()


@contextmanager
def version_provider(raw):
    """Real HTTP catalog/download transport, bound only to loopback."""
    calls=[];schema='perfsage-version-source/1'
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            message=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            action=message['action'];calls.append(message)
            payload=baseline_trace(raw) if message.get('version_id')=='baseline' else raw
            receipt=None
            if action in ('products','versions'):
                items=([dict(id='p',name='Probe',revision='1')] if action=='products' else
                       [dict(id=side,name=side,revision='1') for side in ('target','baseline')])
                value=dict(schema=schema,action=action,status='found',snapshot_id=action,items=items,next_cursor=None)
                if action=='versions':value['product_id']=message['product_id']
            elif action=='lookup':
                value=dict(schema=schema,status='found',snapshot_id='files-'+message['version_id'],
                    version_id=message['version_id'],next_cursor=None,items=[dict(id=case,name=case+'.ftrace',
                    trace_path='capture/'+case+'_01/hitrace/sample.ftrace',revision='1',kind='trace',
                    size=len(payload),sha256=hashlib.sha256(payload).hexdigest()) for case in ('music','scroll')])
            elif action=='download':
                receipt=dict(schema=schema,candidate_id=message['candidate_id'],revision=message['revision'],
                    offset=0,size=len(payload),sha256=hashlib.sha256(payload).hexdigest())
            else:
                self.send_error(400);return
            data=payload if receipt else json.dumps(value).encode()
            self.send_response(200)
            if receipt:self.send_header('X-Codrax-Receipt',base64.b64encode(json.dumps(receipt).encode()).decode())
            self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    url='http://127.0.0.1:'+str(server.server_port)
    try:
        # This provider is synthetic and loopback-only. A deployment shell's
        # corporate proxy must not redirect its acceptance traffic off-host.
        with patch.dict(os.environ,{'NO_PROXY':'127.0.0.1,localhost','no_proxy':'127.0.0.1,localhost'}):
            yield dict(id='acceptance',revision='1',metadata_url=url+'/catalog',download_url=url+'/download',
                       timeout_seconds=10,download_seconds=10),calls
    finally:
        server.shutdown();server.server_close();thread.join()


class ServiceProbe:
    def __init__(self,app,client,config):
        self.app,self.client,self.store=app,client,app.state.store
        actor=app.state.auth.create_user('acceptance','acceptance-password-1234')
        self.actor=actor['id']
        self.project=app.state.auth.create_project(actor,'acceptance',self.actor)['id']
        response=client.post('/api/workbench/v1/login',json=dict(username='acceptance',password='acceptance-password-1234'),
                             headers={'Origin':'http://testserver'})
        assert response.status_code==200,response.text
        self.headers={'Origin':'http://testserver','X-CSRF-Token':response.json()['csrf']}
        self.base='/api/workbench/v1/projects/'+self.project
        with self.store.db(write=True) as db:
            db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('probe','acceptance',json.dumps(config)))
            marker=deepcopy(config)
            marker['jank_detection'].update(mode='trace_marker',marker=dict(name='measure',match='exact',rule='duration',threshold_ms=33.3))
            db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('marker','acceptance marker',json.dumps(marker)))

    def post(self,path,value,status=202):
        response=self.client.post(self.base+path,json=value,headers=self.headers)
        if response.status_code!=status:raise ValueError('POST '+path+': '+str(response.status_code)+' '+response.text)
        return response.json()

    def execute(self,identity):
        from perfsage.workbench import worker
        with self.store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='running',attempt=1 WHERE id=? AND status='queued'",(identity,))
            db.execute('INSERT INTO attempts(id,job_id,number,status,started) VALUES(?,?,?,?,?)',
                       ('attempt-'+identity,identity,1,'running',time.time()))
        worker.execute_job(self.store,identity,1)
        with self.store.db() as db:saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone())
        if saved['status']!='completed':
            raise ValueError('job '+identity+' status='+saved['status']+' error='+str(saved['error_code'])+
                             ' projection='+str(saved['projection']))
        return saved

    def upload(self,name,raw):
        response=self.client.post(self.base+'/uploads',params={'name':name},content=raw,headers=self.headers)
        assert response.status_code==202,response.text
        data=response.json()
        self.execute(data['job']['id'])
        return data

    def analyze(self,name,datasets,kind='trace',**options):
        from perfsage.workbench import worker
        from perfsage.vnext import tasks
        from perfsage.workbench.artifacts import artifact_response
        request=dict(request_key=name,dataset_ids=[data['id'] for data in datasets],profile_id='probe',kind=kind)
        request.update(options)
        ack=self.post('/jobs',request);saved=self.execute(ack['id'])
        with self.store.db() as db:
            job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(ack['id'],)).fetchone())
            artifact=dict(db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='report.html'",(ack['id'],)).fetchone())
        response=artifact_response(self.store,artifact,'online')
        assert response.status_code==200 and b'<html' in response.body.lower()
        result=tasks.task_status(worker.execution_workspace(self.store,job),saved['engine_run_id'])
        payload=Path(result['artifacts']['analysis.json' if kind=='trace' else 'result.json'])
        return json.loads(payload.read_text(encoding='utf8')),dict(job_id=ack['id'],run_id=saved['engine_run_id'],
            report=artifact['path'],result=str(payload))

    def version(self,name,side):
        products=self.post('/version/products',{},200)
        versions=self.post('/version/versions',dict(parent_query_id=products['query_id'],selected_id='p'),200)
        files=self.post('/version/files',dict(parent_query_id=versions['query_id'],selected_id=side),200)
        group=dict(selection_id=name,side=side,product_id='p',version_id=side,query_id=files['query_id'])
        return self.post('/version-import',dict(request_key=name,groups=[group]))


def probe_service_scenarios(scratch,config,raw,run):
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    with version_provider(raw) as (provider,calls):
        app=create_app(scratch,hosts=('testserver',),origins=('http://testserver',),version_source=provider)
        with TestClient(app) as client:
            service=ServiceProbe(app,client,config)
            inputs={}
            def trace_case(name,count,paired=False):
                if not inputs:
                    for key in ('target','second','baseline'):
                        inputs[key]=service.upload(key+'.ftrace',baseline_trace(raw) if key=='baseline' else raw)
                selected=[inputs['target']]+([inputs['baseline' if paired else 'second']] if count==2 else [])
                roles={data['id']:('baseline' if paired and index else 'target') for index,data in enumerate(selected)}
                analysis,evidence=service.analyze(name,selected,dataset_roles=roles)
                verify_trace_result(analysis,1 if paired else count,1 if paired else 0)
                return dict(evidence,analyzed=count,sides=sorted(set(roles.values())))
            run('single_trace',lambda:trace_case('single',1))
            run('multiple_traces',lambda:trace_case('multiple',2))
            run('trace_comparison',lambda:trace_case('comparison',2,True))
            def marker_case():
                analysis,evidence=service.analyze('marker',[inputs['target']],profile_id='marker',mode='trace_marker')
                assert analysis['findings']
                markers=[row for row in analysis['metrics'] if row['metric_definition_id']=='trace_marker']
                assert len(markers)==1 and markers[0]['duration_ns']==79000000
                return evidence
            run('marker_analysis',marker_case)
            def window_case(kind,automatic=False):
                data=service.upload(kind+('-auto' if automatic else '')+'.ftrace',
                                    startup_discovery_trace() if automatic else window_trace(kind))
                options={} if automatic else dict(windows=[dict(asset_id=data['asset_id'],application_name='com.example.app',
                    start_ms=1000,end_ms=1500 if kind=='startup' else 1185)])
                result,evidence=service.analyze(kind+('-auto' if automatic else ''),[data],kind,**options)
                if kind=='startup':
                    assert result['startups'],result
                    if automatic:
                        assert result['startups'][0]['first_frame_endpoint']['draw']['frame_identity']==91
                    else:
                        assert result['startups'][0]['durations_ms']['complete']==500
                        assert result['startups'][0]['complete_basis']=='external_Excel_interval_end'
                else:
                    assert result['windows'] and result['windows'][0]['conclusion']
                    assert result['windows'][0]['frame_count']>0
                return evidence
            run('fence_window',lambda:window_case('fence-gap'))
            run('startup_window',lambda:window_case('startup'))
            run('startup_discovery',lambda:window_case('startup',True))
            def version_case(paired):
                name='version-pair' if paired else 'version-single'
                before=sum(row['action']=='download' for row in calls)
                target=service.version(name+'-target','target');selected=[target]
                if paired:selected.append(service.version(name+'-baseline','baseline'))
                roles={data['id']:('target' if index==0 else 'baseline') for index,data in enumerate(selected)}
                analysis,evidence=service.analyze(name,selected,dataset_roles=roles,
                    test_case_names=['music','scroll'])
                count=4 if paired else 2
                verify_trace_result(analysis,2,2 if paired else 0)
                assert {source['test_case_name'] for source in analysis['sources']}=={'music','scroll'}
                if paired:
                    contracts=analysis['case_comparison_contracts']
                    assert len(contracts)==2
                    matches=[match for contract in contracts for match in contract['frame_matches']]
                    assert len(matches)==2
                    for match in matches:
                        markers=match['pair_difference']['main']['markers']
                        assert any(row['name']=='measure' and abs(row['delta_ms']-30)<1e-6 for row in markers)
                assert sum(row['action']=='download' for row in calls)-before==count
                return dict(evidence,analyzed=count,cases=['music','scroll'],sides=sorted(set(roles.values())))
            run('version_target',lambda:version_case(False))
            run('version_comparison',lambda:version_case(True))
