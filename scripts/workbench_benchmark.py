"""Independent synthetic admission and engine measurements; no live server.

Run with a short, new workspace. Thresholds are written before generating data.
Tree RSS is sampled; observed Windows processes additionally report OS peak
working sets. Unobserved short-lived processes remain an explicit limitation.
"""
import argparse
import importlib.metadata
import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import sys
import time


def synthetic_trace(frames,variant=0):
    """Vary actual frame work/content; files are not copies or padded fixtures."""
    lines=[]
    for number in range(frames):
        begin=1+number*.12;duration=.055+((number+variant)%4)*.005
        lines.extend([
            'other-20 ( 20) [000] .... %.6f: sched_switch: prev_pid=20 prev_state=R ==> next_pid=42\n'%(begin-.001),
            'com.bench.app-42 ( 42) [000] .... %.6f: print: B|42|Choreographer#doFrame %d\n'%(begin,number+1),
            'com.bench.app-42 ( 42) [000] .... %.6f: print: B|42|measure_variant_%d\n'%(begin+.001,variant),
            'com.bench.app-42 ( 42) [000] .... %.6f: print: E|42\n'%(begin+duration),
            'com.bench.app-42 ( 42) [000] .... %.6f: print: E|42\n'%(begin+duration+.001),
            'com.bench.app-42 ( 42) [000] .... %.6f: sched_switch: prev_pid=42 prev_state=S ==> next_pid=20\n'%(begin+duration+.002),
        ])
    return ''.join(lines).encode('utf-8')


def percentile(values,percent=95):
    if not values:return None
    ordered=sorted(values);return ordered[min(len(ordered)-1,int((len(ordered)-1)*percent/100))]


def _write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_suffix(path.suffix+'.tmp')
    temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    os.replace(temporary,path)


def _environment():
    packages={}
    for name in ('perfsage','fastapi','uvicorn','psutil','numpy','pandas','argon2-cffi'):
        try:packages[name]=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:packages[name]='unavailable'
    memory=None
    try:
        import psutil
        memory=psutil.virtual_memory().total
    except (ImportError,AttributeError):pass
    return dict(python=sys.version,executable=sys.executable,platform=platform.platform(),cpu_count=os.cpu_count(),
                processor=platform.processor(),architecture=platform.machine(),physical_memory_bytes=memory,
                packages=packages,rss_semantics='sampled concurrent worker-tree RSS; short-lived peaks may be missed',
                sample_loop='50ms idle delay plus measured HTTP and scheduler work; no exclusive machine reservation')


def run_benchmark(workspace,output,*,directory_files=1000,sizes=(10,100,1000),trace_files=2,
                  admission_seconds=2,response_seconds=2,timeout_seconds=600,source=False):
    if directory_files<1 or trace_files<1 or not sizes or any(size<1 for size in sizes):raise ValueError('positive workload sizes required')
    workspace=Path(workspace).resolve();output=Path(output).resolve()
    if (workspace/'service.sqlite').exists():raise ValueError('benchmark requires a new workspace; existing metadata is preserved')
    # Register expectations before fixture generation or optimization.
    report=dict(schema='workbench-load/3',environment=_environment(),workspace=str(workspace),source_tree=source,
        thresholds=dict(directory_admission_seconds=admission_seconds,foreground_p95_seconds=response_seconds,
                        task_timeout_seconds=timeout_seconds,all_selected_traces_must_complete=True,
                        results_only_retention_required=True),
        workload=dict(directory_files=directory_files,frame_sizes=list(sizes),distinct_traces_per_size=trace_files),
        measurements=[],status='registered')
    _write(output,report)
    original_pythonpath=os.environ.get('PYTHONPATH')
    if source:
        src=str(Path(__file__).resolve().parents[1]/'src')
        sys.path.insert(0,src);os.environ['PYTHONPATH']=src+(os.pathsep+original_pythonpath if original_pythonpath else '')
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    from perfsage.workbench.auth import Auth
    from perfsage.workbench.storage import Store,identity,encode
    from perfsage.workbench.scheduler import Scheduler,TERMINAL
    from perfsage.workbench.contracts import API_PREFIX
    from perfsage.workbench.worker import execution_workspace
    store=Store(workspace).initialize();auth=Auth(store)
    # Ephemeral synthetic credentials stay in memory and the ignored service DB.
    password=secrets.token_urlsafe(24);user=auth.create_user('benchmark',password,admin=True)
    project=auth.create_project(user,'独立合成负载',user['id'])['id']
    import perfsage.vnext.configuration as configuration
    config=json.loads(Path(configuration.__file__).with_name('default_config.json').read_text(encoding='utf-8'))
    config.update(workers=1,backend='python',history_runs=[])
    for key in ('llm','codrax','trace_conversion','io_conversion'):config[key]['enabled']=False
    config['jank_detection']['mode']='frame_duration'
    report['configuration_sha256']=hashlib.sha256(encode(config).encode()).hexdigest()
    report['configuration_summary']=dict(workers=config['workers'],backend=config['backend'],llm_enabled=False,codrax_enabled=False)
    _write(output,report)
    profile=identity('profile')
    with store.db(write=True) as db:db.execute('INSERT INTO profiles(id,project_id,name,config) VALUES(?,?,?,?)',(profile,project,'合成基准',encode(config)))
    scheduler=Scheduler(store,{'workers':1,'task_timeout_seconds':timeout_seconds})
    app=create_app(workspace,hosts=('testserver',),origins=('http://testserver',),scheduler=scheduler)
    responses=[];process_peaks={}
    def sample_process_peaks(job_id):
        import psutil
        tree=scheduler.active.get(job_id,{}).get('tree')
        if not tree:return
        from perfsage.workbench.processes import process_alive
        if not process_alive(tree.pid,tree.identity):return
        try:observed=[psutil.Process(tree.pid)]+psutil.Process(tree.pid).children(recursive=True)
        except psutil.NoSuchProcess:return
        records=process_peaks.setdefault(job_id,{})
        for process in observed:
            try:
                started=process.create_time();memory=process.memory_info()
                key=(process.pid,started)
                row=records.setdefault(key,dict(pid=process.pid,start_identity=started,sampled_peak_rss_bytes=0,
                    os_peak_working_set_bytes=None,semantics='observed process only; short-lived unobserved children may be missed'))
                row['sampled_peak_rss_bytes']=max(row['sampled_peak_rss_bytes'],memory.rss)
                peak=getattr(memory,'peak_wset',None)
                if peak is not None:row['os_peak_working_set_bytes']=max(row['os_peak_working_set_bytes'] or 0,peak)
            except (psutil.NoSuchProcess,psutil.AccessDenied):pass
    def peaks(job_id):return list(process_peaks.get(job_id,{}).values())
    def wait_job(client,job_id):
        begin=time.monotonic()
        while time.monotonic()-begin<timeout_seconds:
            sample_process_peaks(job_id)
            scheduler.tick()
            sample_process_peaks(job_id)
            before=time.monotonic();state=client.get(API_PREFIX+'/jobs/'+job_id)
            responses.append(time.monotonic()-before)
            if state.status_code!=200:raise RuntimeError('status_http_'+str(state.status_code))
            with store.db() as db:row=dict(db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone())
            if row['status'] in TERMINAL or row['status']=='recovery_required':
                scheduler.tick() # reap the registered tree if it has exited
                if row['kind']=='analysis' and row['status']=='completed':
                    # Terminal publication precedes process exit and background
                    # retention. Measure that boundary, not the collector timer.
                    from perfsage.workbench.result_cleanup import cleanup_completed
                    from perfsage.workbench.processes import process_alive
                    while row['pid'] and process_alive(row['pid'],row['start_identity']):
                        if time.monotonic()-begin>=timeout_seconds:
                            raise TimeoutError('completed worker did not exit')
                        scheduler.tick()
                        time.sleep(.05)
                    cleanup_completed(store)
                return row,time.monotonic()-begin
            time.sleep(.05)
        raise TimeoutError('synthetic task exceeded registered timeout')
    def admit(client,root):
        root_id=identity('root')
        with store.db(write=True) as db:db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',(root_id,project,str(root),'合成目录'))
        before=time.monotonic()
        response=client.post(API_PREFIX+'/projects/'+project+'/datasets',json={'sources':[{'root_id':root_id,'relative_path':'.'}]})
        admission=time.monotonic()-before
        if response.status_code!=202:raise RuntimeError('admission_http_'+str(response.status_code))
        result=response.json()
        with store.db() as db:
            row=db.execute('SELECT manifest FROM datasets WHERE id=?',(result['id'],)).fetchone()
            assets=db.execute('SELECT COUNT(*) FROM assets WHERE dataset_id=?',(result['id'],)).fetchone()[0]
        deferred=row['manifest'] is None and assets==0
        job,elapsed=wait_job(client,result['job']['id'])
        with store.db() as db:manifest=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(result['id'],)).fetchone()[0])
        return result['id'],dict(http_admission_seconds=admission,preparation_seconds=elapsed,
            preparation_status=job['status'],enumeration_deferred=deferred,accepted_files=len(manifest['entries']),
            errors=len(manifest.get('errors',[])),resources=json.loads(job['projection'] or '{}').get('resources',{}),
            process_peaks=peaks(job['id']))
    try:
        with TestClient(app,base_url='http://testserver',headers={'origin':'http://testserver'}) as client:
            login=client.post(API_PREFIX+'/login',json={'username':'benchmark','password':password})
            if login.status_code!=200:raise RuntimeError('synthetic login failed')
            client.headers['x-csrf-token']=login.json()['csrf'];password=None
            scheduler.start(background=False)
            directory=workspace/'d';directory.mkdir()
            for number in range(directory_files):(directory/('%04d.ftrace'%number)).write_bytes(synthetic_trace(1,number%7))
            _,measurement=admit(client,directory)
            measurement.update(kind='directory_admission',scope='input enumeration and hashing only; no analysis throughput')
            report['measurements'].append(measurement);_write(output,report)
            for size in sizes:
                traces=workspace/('t'+str(size));traces.mkdir()
                for variant in range(trace_files):(traces/('capture-%d.ftrace'%variant)).write_bytes(synthetic_trace(size,variant))
                dataset,preparation=admit(client,traces)
                report['measurements'].append(dict(preparation,kind='trace_preparation',frames_per_trace=size))
                previous_job=None
                for cache in ('cold','repeat'):
                    response=client.post(API_PREFIX+'/projects/'+project+'/jobs',json=dict(request_key='load-%d-%s'%(size,cache),
                        dataset_ids=[dataset],profile_id=profile,kind='trace',mode='frame_duration'))
                    if response.status_code!=202:raise RuntimeError('analysis_admission_http_'+str(response.status_code))
                    job,elapsed=wait_job(client,response.json()['id'])
                    reused=job['id']==previous_job
                    previous_job=job['id']
                    payload={};manifest={};retention={};retained_work=[]
                    if job['engine_run_id']:
                        execution=execution_workspace(store,job)/'e'/job['engine_run_id']
                        if (execution/'analysis.json').exists():payload=json.loads((execution/'analysis.json').read_text(encoding='utf-8'))
                        if (execution/'import.json').exists():manifest=json.loads((execution/'import.json').read_text(encoding='utf-8'))
                        from perfsage.result_retention import WORK_DIRECTORIES,WORK_FILES
                        if (execution/'result-retention.json').is_file():
                            retention=json.loads((execution/'result-retention.json').read_text(encoding='utf-8'))
                        retained_work=[name for name in WORK_DIRECTORIES+WORK_FILES if (execution/name).exists()]
                    projection=json.loads(job['projection'] or '{}')
                    cache_hits=sum(bool(item.get('cache_hit')) for item in payload.get('stage_metrics',[]) if item.get('stage')=='parse')
                    parsed=len(payload.get('sources',[]));observed=len(payload.get('metrics',[]))
                    measurement=dict(kind='result_reuse' if reused else 'trace_analysis',cache=cache,
                        reused_completed_result=reused,frames_per_trace=size,trace_count=trace_files,
                        input_bytes=sum(path.stat().st_size for path in traces.iterdir()),elapsed_seconds=elapsed,
                        frames_per_second=None if reused else size*trace_files/elapsed,
                        bytes_per_second=None if reused else sum(path.stat().st_size for path in traces.iterdir())/elapsed,
                        status=job['status'],error_code=job['error_code'],parsed_sources=parsed,observed_metrics=observed,
                        cache_hits=cache_hits,resources={} if reused else projection.get('resources',{}),
                        stages={} if reused else projection.get('stage_resources',{}),
                        retention=retention,retained_work=retained_work,
                        coverage=payload.get('coverage',{}),grouping_coverage=payload.get('grouping_coverage',{}),
                        process_peaks=[] if reused else peaks(job['id']))
                    report['measurements'].append(measurement);_write(output,report)
            report['foreground_p95_seconds']=percentile(responses)
            report['foreground_sample_count']=len(responses)
            analysis=[row for row in report['measurements'] if row['kind'] in ('trace_analysis','result_reuse')]
            report['checks']=dict(directory_deferred=report['measurements'][0]['enumeration_deferred'],
                directory_count=report['measurements'][0]['accepted_files']==directory_files,
                admission=report['measurements'][0]['http_admission_seconds']<=admission_seconds,
                foreground=report['foreground_p95_seconds']<=response_seconds,
                repeated_result_reuse=all(row['reused_completed_result'] for row in analysis if row['cache']=='repeat'),
                selected_sources=all(row['status']=='completed' and row['parsed_sources']==trace_files and row['observed_metrics']==size*trace_files
                                     for row in analysis for size in [row['frames_per_trace']]),
                results_only=all(row['retention'].get('status')=='completed' and not row['retained_work']
                                 for row in analysis))
            report['status']='passed' if all(report['checks'].values()) else 'failed'
    except Exception as exc:
        report['status']='failed';report['failure_type']=type(exc).__name__
        raise
    finally:
        scheduler.stop();_write(output,report)
        if source:
            if original_pythonpath is None:os.environ.pop('PYTHONPATH',None)
            else:os.environ['PYTHONPATH']=original_pythonpath
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--workspace',default='outputs/wl')
    parser.add_argument('--output',default='outputs/workbench-load/benchmark.json')
    parser.add_argument('--directory-files',type=int,default=1000)
    parser.add_argument('--sizes',default='10,100,1000')
    parser.add_argument('--trace-files',type=int,default=2)
    parser.add_argument('--admission-seconds',type=float,default=2)
    parser.add_argument('--response-seconds',type=float,default=2)
    parser.add_argument('--timeout-seconds',type=float,default=600)
    parser.add_argument('--source',action='store_true',help='explicit source-tree execution for development, including worker children')
    args=parser.parse_args(argv)
    result=run_benchmark(args.workspace,args.output,directory_files=args.directory_files,
        sizes=tuple(int(value) for value in args.sizes.split(',')),trace_files=args.trace_files,
        admission_seconds=args.admission_seconds,response_seconds=args.response_seconds,timeout_seconds=args.timeout_seconds,source=args.source)
    print(json.dumps({'status':result['status'],'output':str(Path(args.output).resolve()),'checks':result.get('checks',{})},ensure_ascii=False))
    return 0 if result['status']=='passed' else 1


if __name__=='__main__':raise SystemExit(main())
