"""Independent synthetic admission and engine measurements; no live server.

Run with a short, new workspace. Thresholds are written before generating data.
The native baseline uses a fixed explicit library and real production execution,
checkpoint, reduction and publication boundaries. Internal native stages without
instrumentation remain unknown. USS observations use the shared process sampler;
sampled peaks cannot prove that short-lived children or between-sample peaks were seen.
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
import subprocess
import statistics
import math
import re
from contextlib import contextmanager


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


def _write_progress(path,value):
    """Publish progress; retry only its proven Windows rename boundary.

    A denial remains a failure after six attempts. Creation/write errors and
    other outputs retain _write's original behavior; no analysis is retried.
    """
    path=Path(path);temporary=path.with_suffix(path.suffix+'.tmp')
    for attempt in range(6):
        try:
            _write(path,value)
            return
        except PermissionError as exc:
            if (os.name!='nt' or path.name!='progress.json' or getattr(exc,'winerror',None) not in (5,32)
                    or exc.filename!=str(temporary) or exc.filename2!=str(path) or attempt==5):
                raise
            delay=.005*(2**attempt)
            import logging
            logging.getLogger('perfsage.benchmark').warning(
                'stage=benchmark_progress event=replace_retry attempt=%d winerror=%s delay_seconds=%.3f path=%s',
                attempt+1,exc.winerror,delay,path)
            time.sleep(delay)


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
                packages=packages,rss_semantics='diagnostic RSS only; shared pages may be counted repeatedly',
                uss_semantics='shared process_resources.sample_tree private bytes; completeness per observation',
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
    config.update(workers=1,backend='cpp',history_runs=[])
    for key in ('llm','codrax','trace_conversion','io_conversion'):config[key]['enabled']=False
    config['jank_detection']['mode']='frame_duration'
    report['configuration_sha256']=hashlib.sha256(encode(config).encode()).hexdigest()
    report['configuration_summary']=dict(workers=config['workers'],backend=config['backend'],llm_enabled=False,codrax_enabled=False)
    _write(output,report)
    profile=identity('profile')
    with store.db(write=True) as db:db.execute('INSERT INTO profiles(id,project_id,name,config) VALUES(?,?,?,?)',(profile,project,'合成基准',encode(config)))
    scheduler=Scheduler(store,{'workers':1,'task_timeout_seconds':timeout_seconds})
    app=create_app(workspace,hosts=('testserver',),origins=('http://testserver',),scheduler=scheduler)
    responses=[];process_peaks={};uss_samples={}
    def sample_process_peaks(job_id):
        import psutil
        tree=scheduler.active.get(job_id,{}).get('tree')
        if not tree:return
        from perfsage.workbench.processes import process_alive
        if not process_alive(tree.pid,tree.identity):return
        from perfsage.process_resources import sample_tree
        uss_samples.setdefault(job_id,[]).append(sample_tree(tree.pid,include_cpu=False))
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
            process_peaks=peaks(job['id']),uss_observation=summarize_uss(uss_samples.get(job['id'],[])))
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
                    cache_hits=sum(bool(item.get('cache_hit')) for item in payload.get('stage_metrics',[]) if item.get('stage')=='native_unit')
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
                        process_peaks=[] if reused else peaks(job['id']),
                        uss_observation=summarize_uss([] if reused else uss_samples.get(job['id'],[])),
                        cache_hit_semantics='completed native-unit checkpoints; never a parse timing')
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


def _sha(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


def summarize_uss(samples):
    """An unreadable or absent observation must not become zero private memory."""
    measured=[row for row in samples if row.get('process_count',0)>0]
    readable=[row for row in measured if row.get('process_count',0)>row.get('unmeasured_processes',0)]
    complete=[row for row in readable if row.get('memory_sample_complete') is True]
    return dict(metric='uss',sample_count=len(samples),observed_samples=len(measured),
        readable_samples=len(readable),complete_samples=len(complete),
        sampled_peak_uss_bytes=max((row['uss_bytes'] for row in readable),default=None),
        sampled_peak_complete_uss_bytes=max((row['uss_bytes'] for row in complete),default=None),
        all_observed_samples_complete=(all(row.get('memory_sample_complete') is True for row in measured)
                                       if measured else None),
        max_unmeasured_processes=max((row.get('unmeasured_processes',0) for row in measured),default=None),
        limitation='sampled worker subtree only; unseen short-lived children and between-sample peaks are not proven')


def distribution(values):
    return dict(samples=list(values),count=len(values),minimum=min(values) if values else None,
        median=statistics.median(values) if values else None,maximum=max(values) if values else None,
        p95=sorted(values)[math.ceil(len(values)*.95)-1] if values else None,
        percentile_method='nearest_rank')


def _candidate_binding(library):
    library=Path(library).resolve()
    if not library.is_file():raise ValueError('explicit native library is missing')
    sidecar=library.with_suffix(library.suffix+'.build.json')
    build=json.loads(sidecar.read_text(encoding='utf-8'))
    actual=_sha(library)
    if build.get('artifact_sha256')!=actual:raise ValueError('native artifact does not match build sidecar')
    sources=build.get('sources')
    if not isinstance(sources,dict) or not sources:raise ValueError('native build source identities missing')
    changed=[name for name,sha in sources.items() if not Path(name).is_file() or _sha(name)!=sha]
    if changed:raise ValueError('native build sources changed: '+', '.join(changed[:3]))
    return dict(library=str(library),artifact_sha256=actual,build_sidecar=str(sidecar),
        build_sidecar_sha256=_sha(sidecar),source_count=len(sources),source_sha256=sources)


def _bytes_at_boundary(root):
    total=0;missing=0
    for path in Path(root).rglob('*'):
        try:
            if path.is_file():total+=path.stat().st_size
        except FileNotFoundError:missing+=1
    return dict(bytes=total,vanished_files=missing,
        semantics='phase-boundary logical file bytes, hard links counted per path; not physical allocation or exact temporary-disk peak')


def _differences(left,right,path=''):
    """Full structural audit; never drop arbitrary large result subtrees."""
    if type(left) is not type(right):return [dict(path=path,before=left,after=right)]
    if isinstance(left,dict):
        result=[]
        for name in sorted(set(left)|set(right)):
            if name not in left or name not in right:
                result.append(dict(path=path+'/'+name,before=left.get(name),after=right.get(name),
                                   missing_before=name not in left,missing_after=name not in right))
            else:result.extend(_differences(left[name],right[name],path+'/'+name))
        return result
    if isinstance(left,list):
        if len(left)!=len(right):return [dict(path=path+'/length',before=len(left),after=len(right))]
        return [row for i,(a,b) in enumerate(zip(left,right)) for row in _differences(a,b,path+'/'+str(i))]
    return [] if left==right else [dict(path=path,before=left,after=right)]


def classify_native_differences(phase,rows):
    """Keep every leaf; only proven recovery provenance has a narrow exception."""
    patterns=(
        r'/findings/\d+/(?:aosp_frame_context_components/\d+/finding/)*(?:result/)?source_status/diagnostics/recovery_status',
        r'/fragment_inventory/sources/\d+/source_diagnostics/recovery_status',
        r'/frame_inventory/source_fact_inventory/\d+/source_diagnostics/recovery_status',
        r'/unit_business_contributions/\d+/value/sources/\d+/source_diagnostics/recovery_status',
    )
    classified=[]
    for row in rows:
        metadata=(phase=='fact_restore' and row.get('before')=='saved' and row.get('after')=='reused'
            and not row.get('missing_before') and not row.get('missing_after')
            and any(re.fullmatch(pattern,row['path']) for pattern in patterns))
        classified.append(dict(row,classification='cache_metadata_change' if metadata else 'business_or_unclassified_change'))
    return classified


def _owned_regular_file(value, owned_root):
    """No filesystem read is authorized by a native-result path alone."""
    if not isinstance(value,str) or not value or '\0' in value:
        raise ValueError('asset_path_invalid')
    root=Path(owned_root).absolute()
    if (root.resolve(strict=True)!=root or not root.is_dir() or root.is_symlink()
            or getattr(root,'is_junction',lambda:False)()):
        raise ValueError('benchmark_root_not_canonical')
    path=Path(value)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('asset_path_not_canonical')
    path.relative_to(root)
    for item in (path,*path.parents):
        if item.is_symlink() or getattr(item,'is_junction',lambda:False)():
            raise ValueError('asset_path_link')
        if item==root:break
    if root.resolve(strict=True)!=root or path.resolve(strict=True)!=path or not path.is_file():
        raise ValueError('asset_path_not_owned_regular_file')
    return path


def _read_registered_audit_unit(row, registered, owned_root, implementation):
    from perfsage.vnext.native_checkpoints import _load_outcome
    asset=row.get('asset_ref')
    if (not isinstance(asset,dict) or set(asset)!={'schema','path','sha256','unit_identity'}
            or asset.get('schema')!='native-analysis-unit-reference/1'
            or not isinstance(registered,dict) or registered.get('schema')!='native-analysis-unit-reference/1'):
        raise ValueError('asset_reference_schema_unknown')
    if any(asset.get(key)!=registered.get(key) for key in asset):
        raise ValueError('asset_not_in_saved_reference_registry')
    if any(not isinstance(asset.get(key),str) or len(asset[key].encode('utf-8'))>256
           for key in ('unit_identity','path','sha256')):
        raise ValueError('asset_ref_identity_string_limit')
    unit=registered.get('unit_identity')
    if (not isinstance(unit,str) or not unit or row.get('unit_ref')!=unit or row.get('status')!='available'
            or row.get('section')!='/analysis/comparison_contract/frame_matching'
            or set(row)!={'unit_ref','status','section','asset_ref'}):
        raise ValueError('asset_section_or_unit_binding_invalid')
    if (registered.get('implementation')!=implementation
            or type(registered.get('bytes')) is not int or registered['bytes']<=0
            or registered.get('reusable') is not True
            or not isinstance(registered.get('source_identities'),list) or not registered['source_identities']
            or any(not isinstance(registered.get(key),str) or not registered[key]
                   for key in ('run_id','analysis_fingerprint','analysis_unit_identity','request_identity'))
            or not re.fullmatch(r'[a-f0-9]{64}',registered['request_identity'])
            or not isinstance(registered.get('sha256'),str)
            or not re.fullmatch(r'[a-f0-9]{64}',registered['sha256'])):
        raise ValueError('asset_frozen_identity_invalid')
    for source in registered['source_identities']:
        if (not isinstance(source,dict) or not isinstance(source.get('source_id'),str) or not source['source_id']
                or source.get('side') not in ('target','baseline') or not isinstance(source.get('sha256'),str)
                or not re.fullmatch(r'[a-f0-9]{64}',source['sha256'])):
            raise ValueError('asset_source_identity_not_recorded')
    path=_owned_regular_file(asset['path'],owned_root)
    reference_path=_owned_regular_file(str(path.with_suffix('.reference.json')),owned_root)
    if path.name!=unit+'.json':raise ValueError('asset_filename_unit_mismatch')
    def snapshot(file):
        value=file.stat()
        return (value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns,value.st_ctime_ns)
    before=(snapshot(path),snapshot(reference_path))
    if json.loads(reference_path.read_text(encoding='utf-8'))!=registered:
        raise ValueError('saved_reference_changed')
    # Reuse the real immutable checkpoint reader: complete original bytes,
    # declared length/SHA, result/receipt/source identity and schema checks.
    outcome=_load_outcome(registered)
    if before!=(snapshot(path),snapshot(reference_path)):
        raise ValueError('asset_changed_while_reading')
    _owned_regular_file(asset['path'],owned_root)
    _owned_regular_file(str(reference_path),owned_root)
    receipt=outcome.get('receipt',{})
    analysis=outcome.get('analysis',{})
    if (receipt.get('schema')!='native-analysis-unit-receipt/1'
            or receipt.get('unit_identity')!=unit
            or receipt.get('analysis_fingerprint')!=registered['analysis_fingerprint']
            or analysis.get('analysis_fingerprint')!=registered['analysis_fingerprint']
            or analysis.get('run_id')!=registered['run_id']):
        raise ValueError('asset_outcome_identity_invalid')
    matching=analysis.get('comparison_contract',{}).get('frame_matching')
    if (not isinstance(matching,dict) or matching.get('schema')!='perfsage-vnext-frame-matching/1'
            or not isinstance(matching.get('matching_audit'),dict)
            or matching['matching_audit'].get('revision')!='frame-matching-audit/1'
            or matching['matching_audit'].get('unit_ref')!=unit):
        raise ValueError('asset_section_not_recorded')
    return outcome


def _measurement_relocation_context(before,after,registered_references,implementation):
    """Borrow global M03 metadata only; never retain parsed unit outcomes."""
    documents=[value.get('comparison_contract',{}).get('comparison_measurements') for value in (before,after)]
    if documents==[None,None]:
        return dict(active=False,checked_units=0,expected_units=len(registered_references[0]))
    fields={'schema','status','scope','population','population_aggregation','unit_refs','pair_comparisons',
            'eligible_units','unavailable_units','omitted_units','not_recorded_units','completeness',
            'reservation','causal_claim'}
    counts=('eligible_frames','observed_frames','partial_frames','unmeasured_frames','normal_frames',
            'anomaly_frames','detection_unknown_frames','available_sources','unavailable_sources','coverage_status')
    allowed=[];normalized=[];reservations=[];pair_indices=[]
    for document,references in zip(documents,registered_references):
        if (not isinstance(document,dict) or set(document)!=fields
                or document.get('schema')!='comparison-measurements/1'
                or document.get('scope')!='unit_asset_references'
                or document.get('status') not in ('observed','partial')
                or document.get('causal_claim') is not False):
            raise ValueError('measurement_global_schema_unknown')
        refs=document.get('unit_refs');pairs=document.get('pair_comparisons');complete=document.get('completeness')
        if (not isinstance(refs,list) or len(refs)!=len(references) or not isinstance(pairs,list)
                or type(document.get('eligible_units')) is not int or document['eligible_units']!=len(refs)
                or any(type(document.get(key)) is not int or document[key]!=0
                       for key in ('unavailable_units','omitted_units','not_recorded_units'))
                or not isinstance(complete,dict) or complete.get('unit_refs_complete') is not True
                or type(complete.get('eligible_pair_comparisons')) is not int
                or complete['eligible_pair_comparisons']!=len(pairs)
                or type(complete.get('omitted_pair_comparisons')) is not int or complete['omitted_pair_comparisons']!=0):
            raise ValueError('measurement_reference_population_incomplete')
        reservation=document.get('reservation')
        if (not isinstance(reservation,dict) or set(reservation)!={'derived_bytes','string_bytes','live_document_copies'}
                or type(reservation['live_document_copies']) is not int or reservation['live_document_copies']!=4
                or type(reservation['derived_bytes']) is not int or not 0<=reservation['derived_bytes']<=512*1024
                or type(reservation['string_bytes']) is not int or not 0<=reservation['string_bytes']<=64*1024):
            raise ValueError('measurement_reservation_outside_cap')
        if len(refs)>1024 or len(pairs)>512*1024:
            raise ValueError('measurement_reference_index_capacity_exceeded')
        clean_refs=[];by_unit={reference['unit_identity']:[] for reference in references}
        for index,(row,reference) in enumerate(zip(refs,references)):
            asset=row.get('asset_ref') if isinstance(row,dict) else None
            if (not isinstance(row,dict) or set(row)!={'unit_ref','status','unit_summary','asset_ref','section'}
                    or row.get('unit_ref')!=reference['unit_identity'] or row.get('status')!='available'
                    or row.get('section')!='/analysis/comparison_contract/comparison_measurements'
                    or not isinstance(asset,dict) or set(asset)!={'schema','path','sha256','unit_identity'}
                    or any(asset.get(key)!=reference.get(key) for key in asset)):
                raise ValueError('measurement_asset_reference_binding_invalid')
            clean=dict(row);clean['asset_ref']={key:value for key,value in asset.items() if key not in ('path','sha256')}
            clean_refs.append(clean)
            prefix='/comparison_contract/comparison_measurements/unit_refs/%d/asset_ref/'%index
            allowed.extend((prefix+'path',prefix+'sha256'))
        for pair in pairs:
            if (not isinstance(pair,dict) or pair.get('unit_ref') not in by_unit
                    or pair.get('target_reference_status') not in ('unique','ambiguous_across_units')):
                raise ValueError('measurement_global_pair_reference_invalid')
            # Bounded lists borrow input-global objects, never unit body clones.
            by_unit[pair['unit_ref']].append(pair)
        clean={key:value for key,value in document.items() if key not in ('reservation','unit_refs')}
        clean['unit_refs']=clean_refs;normalized.append(clean)
        reservations.append((reservation['derived_bytes'],reservation['string_bytes']))
        pair_indices.append(by_unit)
    if normalized[0]!=normalized[1]:
        raise ValueError('measurement_content_or_coverage_changed')
    return dict(active=True,documents=documents,pair_indices=pair_indices,reservations=reservations,
                counts=counts,implementation=implementation,allowed_paths=allowed,
                expected_units=len(registered_references[0]),checked_units=0)


def _validate_measurement_relocation_unit(context,index,before_outcome,after_outcome,before_reference,after_reference):
    """Validate the currently loaded pair; no borrowed unit view escapes."""
    if not context['active']:return
    from collections import Counter
    if index!=context['checked_units']:raise ValueError('measurement_validation_order_changed')
    for phase,(outcome,reference) in enumerate(((before_outcome,before_reference),(after_outcome,after_reference))):
        unit=reference['unit_identity'];row=context['documents'][phase]['unit_refs'][index]
        measurement=outcome['analysis'].get('comparison_contract',{}).get('comparison_measurements')
        binding=measurement.get('binding') if isinstance(measurement,dict) else None
        if (not isinstance(measurement,dict) or measurement.get('schema')!='comparison-measurements/1'
                or measurement.get('causal_claim') is not False or not isinstance(binding,dict)
                or set(binding)!={'unit_identity','analysis_fingerprint','configuration_ref','implementation_revision','measurement_revision'}
                or binding.get('unit_identity')!=unit
                or binding.get('analysis_fingerprint')!=reference['analysis_fingerprint']
                or binding.get('measurement_revision')!='comparison-measurements/1'
                or binding.get('implementation_revision')!=context['implementation']['artifact_sha256']
                or not isinstance(binding.get('configuration_ref'),str)
                or not re.fullmatch(r'[a-f0-9]{64}',binding['configuration_ref'])):
            raise ValueError('measurement_unit_section_or_identity_invalid')
        population=measurement.get('population')
        if not isinstance(population,dict) or any(not isinstance(population.get(side),dict) for side in ('target','baseline')):
            raise ValueError('measurement_unit_population_missing')
        expected_summary=dict(status=measurement.get('status'),
            target={key:population['target'].get(key) for key in context['counts']},
            baseline={key:population['baseline'].get(key) for key in context['counts']},
            unavailable_sources=population.get('unavailable_sources'))
        if row['unit_summary']!=expected_summary:
            raise ValueError('measurement_summary_not_from_verified_unit')
        unit_pairs=measurement.get('pair_comparisons')
        if not isinstance(unit_pairs,list):raise ValueError('measurement_unit_pair_inventory_missing')
        expected_pairs=[]
        for pair in unit_pairs:
            if not isinstance(pair,dict) or pair.get('schema')!='work-measurement-comparison/1':
                raise ValueError('measurement_unit_pair_schema_unknown')
            expected_pairs.append(json.dumps(pair,sort_keys=True,ensure_ascii=False,allow_nan=False))
        actual_pairs=[json.dumps({key:value for key,value in pair.items() if key not in ('unit_ref','target_reference_status')},
            sort_keys=True,ensure_ascii=False,allow_nan=False) for pair in context['pair_indices'][phase][unit]]
        if Counter(actual_pairs)!=Counter(expected_pairs):
            raise ValueError('measurement_global_pairs_not_from_verified_units')
    context['checked_units']+=1


def _measurement_relocation_finish(context,path_delta):
    if not context['active']:
        return dict(reservations=[(0,0),(0,0)],allowed_paths=[],status='not_recorded_legacy')
    if context['checked_units']!=context['expected_units']:
        raise ValueError('measurement_unit_validation_incomplete')
    reservations=context['reservations']
    derived_delta=reservations[1][0]-reservations[0][0]
    string_delta=reservations[1][1]-reservations[0][1]
    # Fixed locator delta only; no allocator/base reserve or business arithmetic.
    if string_delta!=8*path_delta or derived_delta!=32*path_delta:
        raise ValueError('measurement_reservation_delta_not_bound_to_verified_path_bytes')
    allowed=context['allowed_paths']+['/comparison_contract/comparison_measurements/reservation/'+key
        for key in ('derived_bytes','string_bytes')]
    return dict(status='verified',reservations=reservations,allowed_paths=allowed,
                derived_reservation_delta=derived_delta,string_reservation_delta=string_delta)


def _audit_relocation_proof(before,after,*,owned_root,registered_references,implementation):
    """Validate saved unit semantics before classifying physical ref/cost leaves.

    This checks published fixed accounting relationships, not C++ allocation or
    root-cause policy. No reported reservation can authorize work or memory.
    """
    allowed=[];verified=[]
    try:
        if (not isinstance(implementation,dict) or set(implementation)!={'abi','artifact_sha256'}
                or type(implementation.get('abi')) is not int or implementation['abi']!=1
                or not isinstance(implementation.get('artifact_sha256'),str)
                or not re.fullmatch(r'[a-f0-9]{64}',implementation['artifact_sha256'])):
            raise ValueError('candidate_implementation_missing')
        documents=[]
        for result in (before,after):
            contract=result.get('comparison_contract') if isinstance(result,dict) else None
            matching=contract.get('frame_matching') if isinstance(contract,dict) else None
            if not isinstance(matching,dict) or matching.get('schema')!='perfsage-vnext-frame-matching/1':
                raise ValueError('global_matching_schema_unknown')
            audit=matching.get('matching_audit')
            if (not isinstance(audit,dict) or audit.get('revision')!='frame-matching-audit/1'
                    or audit.get('scope')!='unit_asset_references'
                    or audit.get('full_unit_audits_inline') is not False
                    or not isinstance(audit.get('unit_refs'),list) or not audit['unit_refs']):
                raise ValueError('global_audit_not_unit_references')
            if (audit.get('truncated') is not False or type(audit.get('eligible_units')) is not int
                    or audit['eligible_units']!=len(audit['unit_refs'])
                    or any(type(audit.get(key)) is not int or audit[key]!=0
                           for key in ('not_recorded_units','unavailable_units','omitted_units'))):
                raise ValueError('global_audit_reference_population_incomplete')
            documents.append(audit)
        left,right=documents
        costs={'reserved_derived_bytes','reserved_string_bytes'}
        if ({key:value for key,value in left.items() if key not in costs|{'unit_refs'}}!=
                {key:value for key,value in right.items() if key not in costs|{'unit_refs'}}):
            raise ValueError('global_audit_status_or_count_changed')
        if (not isinstance(registered_references,(tuple,list)) or len(registered_references)!=2
                or any(not isinstance(rows,list) for rows in registered_references)):
            raise ValueError('saved_reference_registry_missing')
        if not len(left['unit_refs'])==len(right['unit_refs'])==len(registered_references[0])==len(registered_references[1]):
            raise ValueError('saved_reference_count_changed')
        if any(not isinstance(row,dict) for rows in (left['unit_refs'],right['unit_refs'],*registered_references) for row in rows):
            raise ValueError('saved_reference_row_invalid')
        old_ids=[row.get('unit_ref') for row in left['unit_refs']]
        new_ids=[row.get('unit_ref') for row in right['unit_refs']]
        if (old_ids!=new_ids or len(set(old_ids))!=len(old_ids)
                or any([row.get('unit_identity') for row in registered_references[i]]!=old_ids for i in (0,1))):
            raise ValueError('saved_reference_order_or_unit_changed')
        measurement_context=_measurement_relocation_context(before,after,registered_references,implementation)
        path_delta=0
        for index,(a,b,registered_a,registered_b) in enumerate(zip(left['unit_refs'],right['unit_refs'],
                registered_references[0],registered_references[1])):
            oa=_read_registered_audit_unit(a,registered_a,owned_root,implementation)
            ob=_read_registered_audit_unit(b,registered_b,owned_root,implementation)
            physical={'path','sha256','bytes'}
            if ({key:value for key,value in registered_a.items() if key not in physical}!=
                    {key:value for key,value in registered_b.items() if key not in physical}):
                raise ValueError('saved_reference_frozen_identity_changed')
            analysis_diffs=_differences(oa['analysis'],ob['analysis'])
            if any(row['classification']!='cache_metadata_change'
                   for row in classify_native_differences('fact_restore',analysis_diffs)):
                raise ValueError('unit_analysis_changed_beyond_cache_provenance')
            if ({key:value for key,value in oa.items() if key not in ('analysis','diagnostics')}!=
                    {key:value for key,value in ob.items() if key not in ('analysis','diagnostics')}):
                raise ValueError('unit_outcome_receipt_or_continuation_changed')
            for diff in _differences(oa.get('diagnostics'),ob.get('diagnostics')):
                elapsed=(diff['path']=='/elapsed_ms' and
                    all(type(diff[key]) in (int,float) and math.isfinite(diff[key]) and diff[key]>=0 for key in ('before','after')))
                recovery=(re.fullmatch(r'/source_diagnostics/\d+/diagnostics/recovery_status',diff['path'])
                    and diff['before']=='saved' and diff['after']=='reused')
                if not elapsed and not recovery:raise ValueError('unit_diagnostic_identity_or_coverage_changed')
            _validate_measurement_relocation_unit(measurement_context,index,oa,ob,registered_a,registered_b)
            path_delta+=len(b['asset_ref']['path'].encode('utf-8'))-len(a['asset_ref']['path'].encode('utf-8'))
            prefix='/comparison_contract/frame_matching/matching_audit/unit_refs/%d/asset_ref/'%index
            allowed.extend((prefix+'path',prefix+'sha256'))
            verified.append(dict(unit_identity=old_ids[index],before_sha256=registered_a['sha256'],
                after_sha256=registered_b['sha256'],before_bytes=registered_a['bytes'],after_bytes=registered_b['bytes'],
                request_identity=registered_a['request_identity'],analysis_fingerprint=registered_a['analysis_fingerprint'],
                analysis_cache_leaf_count=len(analysis_diffs)))
            del oa,ob
        measurement=_measurement_relocation_finish(measurement_context,path_delta)
        allowed.extend(measurement['allowed_paths'])
        work=[]
        shared={'shared_prepaid_derived_bytes','shared_prepaid_string_bytes',
                'shared_total_reserved_bytes','shared_total_string_reserved_bytes'}
        for phase,(result,audit) in enumerate(zip((before,after),documents)):
            measurement_bytes,measurement_strings=measurement['reservations'][phase]
            value=result.get('work_evidence_summary')
            if (not isinstance(value,dict) or value.get('schema')!='work-evidence-summary/1'
                    or value.get('storage')!='immutable_unit_receipts'):
                raise ValueError('shared_work_summary_schema_unknown')
            for key,limit in (('reserved_derived_bytes',512*1024),('reserved_string_bytes',64*1024)):
                if type(audit.get(key)) is not int or not 0<=audit[key]<=limit:
                    raise ValueError('matching_audit_reservation_outside_cap')
            for key in shared|{'own_projection_reserved_bytes','own_string_reserved_bytes','projection_reserved_bytes'}:
                if type(value.get(key)) is not int or value[key]<0:raise ValueError('shared_budget_value_invalid')
            if (value['shared_prepaid_derived_bytes']!=audit['reserved_derived_bytes']+measurement_bytes
                    or value['shared_prepaid_string_bytes']!=audit['reserved_string_bytes']+measurement_strings
                    or value['projection_reserved_bytes']!=value['own_projection_reserved_bytes']
                    or value['shared_total_reserved_bytes']!=value['shared_prepaid_derived_bytes']+value['own_projection_reserved_bytes']
                    or value['shared_total_string_reserved_bytes']!=value['shared_prepaid_string_bytes']+value['own_string_reserved_bytes']
                    or value['shared_total_reserved_bytes']>8*1024*1024
                    or value['shared_total_string_reserved_bytes']>256*1024):
                raise ValueError('shared_budget_binding_invalid')
            work.append(value)
        if ({key:value for key,value in work[0].items() if key not in shared}!=
                {key:value for key,value in work[1].items() if key not in shared}):
            raise ValueError('work_own_cost_or_coverage_changed')
        string_delta=right['reserved_string_bytes']-left['reserved_string_bytes']
        derived_delta=right['reserved_derived_bytes']-left['reserved_derived_bytes']
        # frame-matching-audit/1 prepays four copied strings. For an unchanged
        # set of refs, variable derived reserve changes by eight string bytes.
        # No allocator/node constants, work admission or policy are recomputed.
        if string_delta!=4*path_delta or derived_delta!=8*string_delta:
            raise ValueError('reservation_delta_not_bound_to_verified_path_bytes')
        allowed.extend('/comparison_contract/frame_matching/matching_audit/'+key for key in costs)
        allowed.extend('/work_evidence_summary/'+key for key in shared)
        return dict(status='verified',allowed_paths=allowed,units=verified,path_utf8_delta=path_delta,
            derived_reservation_delta=derived_delta,string_reservation_delta=string_delta,measurement_validation=measurement)
    except (OSError,ValueError,TypeError,KeyError) as exc:
        return dict(status='not_established',reason=str(exc),error_type=type(exc).__name__,
                    allowed_paths=[],units=[])


def _classify_native_result_pair(phase,before,after,*,owned_root=None,registered_references=None,implementation=None):
    differences=_differences(before,after)
    classified=classify_native_differences(phase,differences)
    proof=dict(status='not_required',allowed_paths=[],units=[])
    if phase=='fact_restore' and any(row['classification']!='cache_metadata_change' for row in classified):
        if owned_root is None:
            proof=dict(status='not_established',reason='benchmark_owned_root_missing',allowed_paths=[],units=[])
        else:
            proof=_audit_relocation_proof(before,after,owned_root=owned_root,
                registered_references=registered_references,implementation=implementation)
        if proof['status']=='verified':
            allowed=set(proof['allowed_paths'])
            for row in classified:
                if row['path'] in allowed and not row.get('missing_before') and not row.get('missing_after'):
                    row['classification']='asset_relocation_metadata'
    return dict(differences=differences,classified=classified,asset_validation=proof,
        business_equal=all(row['classification'] in ('cache_metadata_change','asset_relocation_metadata') for row in classified))


# Benchmark-owned evidence limits, never native work/budget authorization.
_REQUEST_DOCUMENT_BYTES=8*1024*1024
_REQUEST_ARCHIVE_BYTES=64*1024*1024
_REQUEST_ARCHIVE_CALLS=1024
_REQUEST_NODES=65536
_REQUEST_DEPTH=64
_REQUEST_CONTAINER_ITEMS=4096
_REQUEST_STRING_CHARS=65536


def _request_chunks(request):
    """Bound structure before JSON encoding; retain only the current depth path."""
    active=set();nodes=0
    def visit(value,depth):
        nonlocal nodes
        nodes+=1
        if nodes>_REQUEST_NODES or depth>_REQUEST_DEPTH:
            raise ValueError('request evidence structural capacity exceeded')
        kind=type(value)
        if kind is str:
            if len(value)>_REQUEST_STRING_CHARS:raise ValueError('request evidence string capacity exceeded')
        elif kind is int:
            if value.bit_length()>4096:raise ValueError('request evidence integer capacity exceeded')
        elif kind is float:
            if not math.isfinite(value):raise ValueError('request evidence nonfinite number')
        elif value is None or kind is bool:pass
        elif kind in (dict,list):
            if len(value)>_REQUEST_CONTAINER_ITEMS:raise ValueError('request evidence container capacity exceeded')
            if id(value) in active:raise ValueError('request evidence cyclic input')
            active.add(id(value))
            try:
                if kind is dict:
                    for key,item in value.items():
                        if type(key) is not str:raise ValueError('request evidence key must be a string')
                        visit(key,depth+1);visit(item,depth+1)
                else:
                    for item in value:visit(item,depth+1)
            finally:active.remove(id(value))
        else:raise ValueError('request evidence unsupported JSON value')
    visit(request,0)
    for chunk in json.JSONEncoder(ensure_ascii=False,allow_nan=False,separators=(',',':')).iterencode(request):
        for offset in range(0,len(chunk),4096):yield chunk[offset:offset+4096]


def _request_digest(request,limit=_REQUEST_DOCUMENT_BYTES):
    digest=hashlib.sha256();size=0
    for chunk in _request_chunks(request):
        encoded=chunk.encode('utf-8');size+=len(encoded)
        if size>limit:raise ValueError('request evidence byte capacity exceeded')
        digest.update(encoded)
    return digest.hexdigest(),size


def _capture_native_request(state,archive,label,request,call):
    """Observe an actual argument; ordinary evidence failures never authorize it."""
    started=time.perf_counter();ordinal=state.get('request_capture_count',0)
    state['request_capture_count']=ordinal+1
    identity=state.get('implementation')
    frozen_identity=({key:identity[key] for key in ('abi','artifact_sha256')}
        if type(identity) is dict and type(identity.get('abi')) is int and identity['abi']==1
        and type(identity.get('artifact_sha256')) is str
        and re.fullmatch(r'[a-f0-9]{64}',identity['artifact_sha256']) else None)
    evidence=dict(schema='benchmark-native-call-input/1',stage=label,ordinal=ordinal,
        boundary='actual native_unit Python call argument, not captured CABI encoded buffer',
        status='not_recorded',implementation=frozen_identity,
        callable=dict(module=getattr(call,'__module__',None),qualname=getattr(call,'__qualname__',None)),
        callee_status='not_observed',request_unchanged_after_call=None,known_native_wrapper=False)
    try:
        if label not in ('native_execute','global_reduce'):raise ValueError('request evidence stage unknown')
        from perfsage import native_unit
        source=Path(getattr(getattr(call,'__code__',None),'co_filename','')).resolve()
        expected='execute' if label=='native_execute' else 'reduce'
        evidence['known_native_wrapper']=(getattr(call,'__module__',None)=='perfsage.native_unit'
            and getattr(call,'__qualname__',None)==expected and source==Path(native_unit.__file__).resolve()
            and getattr(call,'__globals__',None) is vars(native_unit))
        invoke=getattr(native_unit,'_invoke',None)
        invoke_code=getattr(invoke,'__code__',None)
        invoke_known=(getattr(invoke,'__module__',None)=='perfsage.native_unit'
            and getattr(invoke,'__qualname__',None)=='_invoke' and invoke_code is not None
            and Path(invoke_code.co_filename).resolve()==Path(native_unit.__file__).resolve()
            and getattr(invoke,'__globals__',None) is vars(native_unit))
        evidence['invoke_callable']=dict(module=getattr(invoke,'__module__',None),
            qualname=getattr(invoke,'__qualname__',None),known_source=invoke_known)
        evidence['known_native_wrapper']=evidence['known_native_wrapper'] and invoke_known
        if evidence['known_native_wrapper']:
            import marshal
            evidence['callable'].update(source_path=str(source),source_sha256=_sha(source),
                code_sha256=hashlib.sha256(marshal.dumps(call.__code__)).hexdigest())
            evidence['invoke_callable'].update(source_path=str(source),source_sha256=evidence['callable']['source_sha256'],
                code_sha256=hashlib.sha256(marshal.dumps(invoke_code)).hexdigest())
        if ordinal>=_REQUEST_ARCHIVE_CALLS:raise ValueError('request evidence call capacity exceeded')
        remaining=_REQUEST_ARCHIVE_BYTES-state.get('request_archive_bytes',0)
        if remaining<=0:raise ValueError('request evidence archive capacity exceeded')
        # Preflight the complete encoded length/SHA before opening any file.
        digest,size=_request_digest(request,min(_REQUEST_DOCUMENT_BYTES,remaining))
        # Reserve even failed/partial writes against the evidence disk cap.
        state['request_archive_bytes']=state.get('request_archive_bytes',0)+size
        archive.mkdir(parents=True,exist_ok=True)
        path=archive/('request-%s-%04d.json'%(label,ordinal))
        temporary=path.with_suffix('.json.tmp')
        written=0;actual=hashlib.sha256()
        with temporary.open('xb') as stream:
            for chunk in _request_chunks(request):
                encoded=chunk.encode('utf-8');written+=len(encoded)
                if written>size:raise ValueError('request changed during evidence write')
                stream.write(encoded);actual.update(encoded)
        if written!=size or actual.hexdigest()!=digest:raise ValueError('request changed during evidence write')
        if path.exists():raise ValueError('request evidence destination already exists')
        os.replace(temporary,path)
        evidence.update(status='captured',path=str(path),sha256=digest,bytes=size)
    except (OSError,ValueError,TypeError,UnicodeError) as exc:
        evidence.update(status='not_recorded',error_type=type(exc).__name__,reason=str(exc))
    finally:evidence['before_call_seconds']=time.perf_counter()-started
    return evidence


def _finish_native_request(evidence,request,failure):
    started=time.perf_counter()
    evidence['callee_status']='raised' if failure is not None else 'returned'
    evidence['callee_error_type']=failure
    if evidence['status']=='captured':
        try:
            digest,size=_request_digest(request)
            evidence['request_unchanged_after_call']=(digest==evidence['sha256'] and size==evidence['bytes'])
            evidence['after_call_sha256']=digest
        except (OSError,ValueError,TypeError,UnicodeError) as exc:
            evidence.update(request_unchanged_after_call=False,after_call_error_type=type(exc).__name__)
    evidence['after_call_seconds']=time.perf_counter()-started


@contextmanager
def _measure_boundaries(state,archive):
    """Observe original functions unchanged in this isolated benchmark process."""
    from perfsage import native_unit
    from perfsage.vnext import native_execution,run_publication
    patches=[(native_execution,'prepare_sources','source_preparation'),
             (native_unit,'execute','native_execute'),(native_unit,'reduce','global_reduce'),
             (native_execution,'_save_outcome','checkpoint_save'),
             (native_execution,'_saved','checkpoint_lookup'),
             (run_publication,'persist_analysis','publication_save_and_report')]
    original=[]
    def wrapped(call,label):
        def measured(*args,**kwargs):
            capture=(_capture_native_request(state,archive,label,args[0],call)
                if label in ('native_execute','global_reduce') else None)
            start=time.perf_counter();value=None;failure=None
            try:
                value=call(*args,**kwargs)
                return value
            except BaseException as exc:
                failure=type(exc).__name__;raise
            finally:
                elapsed=time.perf_counter()-start
                number=len(state['calls'])
                row=dict(stage=label,elapsed_seconds=elapsed,error_type=failure)
                diagnostic_start=time.perf_counter()
                if capture is not None:
                    _finish_native_request(capture,args[0],failure)
                    row['request_capture']=capture
                if label=='checkpoint_save' and isinstance(value,dict):
                    state.setdefault('registered_references',[]).append(value)
                if label=='native_execute' and value is not None:
                    raw=archive/('execute-%03d.json'%number);_write(raw,value)
                    row.update(result_path=str(raw),result_sha256=_sha(raw),
                        native_elapsed_ms=value.get('diagnostics',{}).get('elapsed_ms'),
                        source_diagnostics=value.get('diagnostics',{}).get('source_diagnostics',[]))
                    # These are small request/asset descriptors, not parsed Trace facts.
                    state['executions'].append((args[0],value.get('continuation',{}).get('assets',[])))
                if label=='global_reduce' and value is not None:
                    raw=archive/('reduce-%03d.json'%number);_write(raw,value)
                    row.update(result_path=str(raw),result_sha256=_sha(raw));state['reduced']=value
                    state['reduction_request']=args[0]
                    state['reduced_path']=raw
                if capture is not None:capture['return_sha256']=row.get('result_sha256')
                row['diagnostic_archive_seconds']=time.perf_counter()-diagnostic_start
                state['calls'].append(row)
        return measured
    try:
        for module,name,label in patches:
            original.append((module,name,getattr(module,name)))
            setattr(module,name,wrapped(getattr(module,name),label))
        yield
    finally:
        for module,name,value in reversed(original):setattr(module,name,value)


def _run_native_trial(spec_path):
    """Child entry: real production functions, no Python analytical substitute."""
    spec=json.loads(Path(spec_path).read_text(encoding='utf-8'))
    root=Path(spec['root']);root.mkdir(parents=True,exist_ok=True)
    result=dict(schema='workbench-native-trial/1',phases=[],status='running')
    result_path=root/'trial.json'
    module_before={}
    try:
        from perfsage import native_unit
        from perfsage.vnext import engine,native_execution
        from contextlib import nullcontext
        from perfsage.vnext.run_store import read_json
        actual=native_unit.implementation_identity()
        if actual['artifact_sha256']!=spec['candidate_sha256']:
            raise ValueError('loaded native implementation differs from explicit candidate')
        # Import all wrappers before taking the per-process source guard.
        from perfsage.vnext import run_publication
        from perfsage.vnext.run_pipeline import AnalysisContext
        from perfsage.vnext.catalog import Catalog
        module_before={str(path.resolve()):_sha(path)
            for path in Path(engine.__file__).resolve().parents[1].rglob('*.py')}
        before=time.perf_counter()
        admission={}
        for field,argument in (('baseline_inputs','baseline'),('source_bindings','source_bindings')):
            if field in spec:admission[argument]=spec[field]
        run=engine.create_run(spec['inputs'],root/'workspace',run_id='native-baseline',
            analysis_config=spec['configuration'],**admission)
        result['admission_seconds']=time.perf_counter()-before
        manifest=read_json(run/'import.json')
        result['manifest_sha256']=_sha(run/'import.json')
        if spec.get('baseline_inputs'):
            result['source_populations']={side:[{key:source[key] for key in
                ('source_id','sha256','path','side','test_case_name','test_case_execution_id') if key in source}
                for source in manifest['sources'] if source.get('side')==side] for side in ('target','baseline')}
        result['analysis_configuration_sha256']=hashlib.sha256(json.dumps(manifest['config'],sort_keys=True,
            ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()
        result['implementation']=actual
        cold_executions=[];native_results={};cold_reduction=None;registered_by_phase={}
        for phase in ('cold_parse','fact_restore','checkpoint_restore','result_reuse'):
            archive=root/phase;archive.mkdir()
            _write_progress(root/'progress.json',dict(phase=phase))
            state=dict(calls=[],executions=[],implementation=actual)
            report_before={str(path):dict(sha256=_sha(path),mtime_ns=path.stat().st_mtime_ns)
                for path in (run/'analysis.json',run/'report.html') if path.is_file()}
            if phase=='checkpoint_restore':
                # This benchmark owns this synthetic tree. Archive rather than delete
                # the completed outer result, reproducing missing outer publication.
                (run/'analysis.json').replace(archive/'previous-analysis.json')
            start=time.perf_counter()
            with _measure_boundaries(state,archive):
                if phase=='fact_restore':
                    references=[]
                    for index,(cold_request,assets) in enumerate(cold_executions):
                        if not assets:raise ValueError('native execution produced no fact recovery assets')
                        request=dict(cold_request,input_assets=assets,continuation={})
                        outcome=native_unit.execute(request)
                        references.append(native_execution._save_outcome(archive/'checkpoints',request,outcome,nullcontext,lambda:False))
                    # Retain the ACTUAL frozen reduction request (history/marker
                    # bindings included), changing only this phase's receipts.
                    value=native_unit.reduce(dict(cold_reduction,receipts=references))
                    # The same production publisher is included in this phase;
                    # do not compare a cold report run against a warm compute-only run.
                    value['elapsed_ms']=(time.perf_counter()-start)*1000
                    value['case_batch_execution']=dict(batches=len(references),completed=len(references),
                        boundary='test_case_name+test_case_execution_id',external_inputs_deleted=False)
                    context=AnalysisContext(run=run,manifest=manifest,config=manifest['config'],workers=1,
                        backend='cpp',analysis_fingerprint=cold_executions[0][0]['analysis_fingerprint'],
                        catalog=Catalog(run.parent/'catalog.sqlite'),started=start)
                    value=run_publication.publish_trace(context,value,[])
                else:
                    value=engine._analyze_run(run,resume=phase!='cold_parse')
            elapsed=time.perf_counter()-start
            if phase=='cold_parse':
                cold_executions=list(state['executions']);cold_reduction=state.get('reduction_request')
            if 'reduced_path' in state:
                native_results[phase]=json.loads(state['reduced_path'].read_text(encoding='utf-8'))
            registered_by_phase[phase]=state.get('registered_references',[])
            calls=state['calls']
            stages={name:dict(status='measured' if any(row['stage']==name for row in calls) else 'not_invoked',
                    elapsed_seconds=sum(row['elapsed_seconds'] for row in calls if row['stage']==name),
                    calls=sum(row['stage']==name for row in calls))
                for name in ('source_preparation','native_execute','global_reduce','checkpoint_save',
                             'checkpoint_lookup','publication_save_and_report')}
            for name in ('parse','fact_restore','index','matching','investigation'):
                stages[name]=dict(status='not_recorded',elapsed_seconds=None,calls=None,
                    reason='current native diagnostic exposes whole execute only')
            recovery=[item.get('diagnostics',{}).get('recovery_status')
                for row in calls for item in row.get('source_diagnostics',[])]
            report_after={str(path):dict(sha256=_sha(path),mtime_ns=path.stat().st_mtime_ns)
                for path in (run/'analysis.json',run/'report.html') if path.is_file()}
            cache_proven=(bool(recovery) and all(item=='reused' for item in recovery) if phase=='fact_restore' else
                bool(recovery) and all(item=='saved' for item in recovery) if phase=='cold_parse' else
                stages['native_execute']['calls']==0 and stages['global_reduce']['calls']>0 if phase=='checkpoint_restore' else
                stages['native_execute']['calls']==0 and stages['global_reduce']['calls']==0 and report_before==report_after)
            row=dict(phase=phase,elapsed_seconds=elapsed,status=value.get('status'),
                observed_metrics=len(value.get('metrics',[])),sources=len(value.get('sources',[])),
                stages=stages,call_records=calls,recovery_statuses=recovery,cache_path_proven=cache_proven,
                diagnostic_archive_seconds=sum(call['diagnostic_archive_seconds'] for call in calls),
                execution_scope=('compute, checkpoint, reduce, production report publication' if phase in ('cold_parse','fact_restore')
                                 else 'checkpoint reduction and publication' if phase=='checkpoint_restore' else 'saved result/report reuse'),
                cache_semantics={'cold_parse':'empty application fact cache; OS cache uncontrolled',
                    'fact_restore':'verified native recovery assets; new native computation',
                    'checkpoint_restore':'durable unit receipt reuse plus real native global reduction/publication',
                    'result_reuse':'engine fingerprint/kernel validation and saved result/report reuse'}[phase],
                frames_per_second=(spec['frames']*len(spec['inputs'])/elapsed if phase in ('cold_parse','fact_restore') else None),
                bytes_per_second=(sum(Path(path).stat().st_size for path in spec['inputs'])/elapsed
                                  if phase in ('cold_parse','fact_restore') else None),
                boundary_disk=_bytes_at_boundary(root))
            if spec.get('baseline_inputs'):
                metrics=value.get('metrics')
                if not isinstance(metrics,list) or any(not isinstance(metric,dict) for metric in metrics):
                    raise ValueError('paired benchmark metrics must be an array of objects')
                row['target_observed_metrics']=sum(metric.get('side')=='target' for metric in metrics)
                row['baseline_observed_metrics']=sum(metric.get('side')=='baseline' for metric in metrics)
                row['unknown_side_metrics']=sum(metric.get('side') not in ('target','baseline') for metric in metrics)
                row['baseline_input_bytes']=sum(Path(path).stat().st_size for path in spec['baseline_inputs'])
                row['throughput_scope']='target frames/bytes only; this worker also processes baseline inputs'
                measurements=value.get('comparison_contract',{}).get('comparison_measurements') or {}
                row['comparison_measurement_evidence']=dict(schema=measurements.get('schema'),
                    pair_comparison_count=len(measurements.get('pair_comparisons') or []),
                    unit_reference_count=len(measurements.get('unit_refs') or []),
                    completeness=measurements.get('completeness'),
                    omitted_units=measurements.get('omitted_units'),
                    unit_sections=[reference.get('section') for reference in measurements.get('unit_refs') or []])
            result['phases'].append(row);_write(result_path,result)
        _write_progress(root/'progress.json',dict(phase='validation'))
        validation_started=time.perf_counter()
        pairs={phase:_classify_native_result_pair(phase,native_results['cold_parse'],value,
            owned_root=root,registered_references=(registered_by_phase['cold_parse'],registered_by_phase[phase]),
            implementation=actual) for phase,value in native_results.items() if phase!='cold_parse'}
        result['native_asset_validation_seconds']=time.perf_counter()-validation_started
        result['registered_references']=registered_by_phase
        result['native_output_differences']={phase:pair['differences'] for phase,pair in pairs.items()}
        result['native_difference_classification']={phase:pair['classified'] for phase,pair in pairs.items()}
        result['native_asset_relocation_validation']={phase:pair['asset_validation'] for phase,pair in pairs.items()}
        result['native_output_equal']=all(not rows for rows in result['native_output_differences'].values())
        result['checkpoint_output_equal']=not result['native_output_differences'].get('checkpoint_restore',[])
        # A full-output difference remains visible. Only the explicit cache
        # provenance leaves above may differ; arbitrary source/status objects
        # and unknown paths are NEVER discarded.
        result['checks']=dict(cache_paths=all(row['cache_path_proven'] for row in result['phases']),
            terminal=all(row['status']=='succeeded' for row in result['phases']),
            metrics=all(row['observed_metrics']==spec['frames']*len(spec['inputs']) for row in result['phases']),
            native_business_equal=all(pair['business_equal'] for pair in pairs.values()),
            checkpoint_output_equal=result['checkpoint_output_equal'])
        if spec.get('baseline_inputs'):
            result['checks']['metrics']=all(row['target_observed_metrics']==spec['frames']*len(spec['inputs'])
                and row['baseline_observed_metrics']==spec['frames']*len(spec['baseline_inputs'])
                and row['unknown_side_metrics']==0 for row in result['phases'])
            result['checks']['comparison_measurements_and_pairs']=all(
                row['comparison_measurement_evidence']['schema']=='comparison-measurements/1'
                and row['comparison_measurement_evidence']['pair_comparison_count']>0 for row in result['phases'])
            result['checks']['real_M03_asset_relocation']=pairs.get('fact_restore',{}).get('asset_validation',{}).get('measurement_validation',{}).get('status')=='verified'
        result['status']='passed' if all(result['checks'].values()) else 'failed'
    except BaseException as exc:
        result.update(status='failed',error_type=type(exc).__name__,error=str(exc))
        raise
    finally:
        current={str(Path(module.__file__).resolve()):_sha(module.__file__)
            for name,module in list(sys.modules.items()) if name.startswith('perfsage')
            and getattr(module,'__file__',None) and str(module.__file__).endswith('.py')}
        result['python_sources']=current
        result['preimport_source_drift']=[name for name,sha in current.items() if module_before.get(name)!=sha]
        if result['preimport_source_drift']:result['status']='failed'
        _write(result_path,result);_write_progress(root/'progress.json',dict(phase='finished'))
    return result


def run_native_benchmark(workspace,output,*,native_library,sizes=(10,100),trace_files=2,
                         repeats=3,timeout_seconds=600,source=False,sample_seconds=.02,baseline_trace_files=0):
    """Reproducible isolated worker benchmark; never changes the default library."""
    workspace=Path(workspace).resolve();output=Path(output).resolve()
    if workspace.exists() and any(workspace.iterdir()):raise ValueError('benchmark requires a new workspace')
    if (type(repeats) is not int or repeats<2 or type(trace_files) is not int or trace_files<1
            or not sizes or any(type(size) is not int or size<1 for size in sizes)):
        raise ValueError('positive workload sizes and at least two repetitions required')
    if (not math.isfinite(timeout_seconds) or timeout_seconds<=0 or not math.isfinite(sample_seconds)
            or not .005<=sample_seconds<=1):raise ValueError('invalid observation interval or timeout')
    if type(baseline_trace_files) is not int or baseline_trace_files<0:
        raise ValueError('baseline_trace_files must be a nonnegative integer')
    candidate=_candidate_binding(native_library)
    environment=_environment()
    environment['sample_loop']=dict(observer='separate benchmark parent',sleep_seconds=sample_seconds,
        actual_intervals='see sample at_seconds values; observation and disk reads add overhead',
        exclusive_machine_reservation=False)
    report=dict(schema='workbench-native-baseline/1',status='registered',environment=environment,
        candidate=candidate,workspace=str(workspace),source_tree=source,
        workload=dict(frame_sizes=list(sizes),trace_files=trace_files,repeats=repeats),measurements=[],
        scope='shared production native execute/checkpoint/reduce/publication boundaries; no HTTP or scheduler capacity measurement',
        native_stage_breakdown_complete=False,os_cold_cache_controlled=False,
        limitations=['native parse/index/matching/investigation substage timers unavailable',
                     'sampled USS is not an exact OS high watermark','no real-scale or business-effect acceptance'])
    if baseline_trace_files:
        report['workload'].update(baseline_trace_files=baseline_trace_files,
            data_origin='independent synthetic target/baseline sources grouped by explicit case/execution directories',
            throughput_scope='existing target frames/bytes only; baseline work is additional')
    _write(output,report)  # register expectations before generating fixtures
    workspace.mkdir(parents=True,exist_ok=True)
    config_path=Path(__file__).resolve().parents[1]/'src/perfsage/vnext/default_config.json'
    config=json.loads(config_path.read_text(encoding='utf-8'))
    config.update(workers=1,backend='cpp',history_runs=[],frame_platform='aosp')
    config['jank_detection']['mode']='frame_duration'
    for name in ('llm','codrax','trace_streamer','trace_conversion','io_conversion'):config[name]={'enabled':False}
    report['configuration']=config
    report['configuration_sha256']=hashlib.sha256(json.dumps(config,sort_keys=True,
        ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    report['benchmark_source_sha256']=_sha(__file__)
    env=dict(os.environ,PERFSAGE_NATIVE_LIBRARY=candidate['library'],PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
    if source:
        src=str(Path(__file__).resolve().parents[1]/'src')
        env['PYTHONPATH']=src+(os.pathsep+env['PYTHONPATH'] if env.get('PYTHONPATH') else '')
        if src not in sys.path:sys.path.insert(0,src)
    from perfsage.process_resources import sample_tree
    try:
        for size in sizes:
            inputs=workspace/('inputs-'+str(size));inputs.mkdir()
            files=[]
            for variant in range(trace_files):
                directory=inputs/'target'/('benchmark_%d'%variant)/'hitrace' if baseline_trace_files else inputs
                if baseline_trace_files:directory.mkdir(parents=True)
                path=directory/('capture-%d.ftrace'%variant);path.write_bytes(synthetic_trace(size,variant));files.append(str(path))
            identities=[dict(path=name,sha256=_sha(name),bytes=Path(name).stat().st_size) for name in files]
            baseline_files=[];baseline_identities=[];bindings={}
            if baseline_trace_files:
                for variant in range(baseline_trace_files):
                    directory=inputs/'baseline'/('benchmark_%d'%variant)/'hitrace';directory.mkdir(parents=True)
                    path=directory/('capture-%d.ftrace'%variant);path.write_bytes(synthetic_trace(size,variant));baseline_files.append(str(path))
                baseline_identities=[dict(path=name,sha256=_sha(name),bytes=Path(name).stat().st_size) for name in baseline_files]
                for side,rows in (('target',identities),('baseline',baseline_identities)):
                    for position,item in enumerate(rows):
                        bindings[str(Path(item['path']).resolve())]=dict(source_id='source-benchmark-%s-%d-%d'%(side,size,position),sha256=item['sha256'],side=side)
            for repeat in range(repeats):
                root=workspace/('size-%d-repeat-%d'%(size,repeat));root.mkdir()
                spec=dict(root=str(root),inputs=files,frames=size,configuration=config,
                          candidate_sha256=candidate['artifact_sha256'])
                if baseline_trace_files:spec.update(baseline_inputs=baseline_files,source_bindings=bindings)
                _write(root/'spec.json',spec)
                argv=[sys.executable,str(Path(__file__).resolve()),'--native-worker',str(root/'spec.json')]
                samples=[];before=time.perf_counter();timed_out=False
                with (root/'stdout.log').open('w',encoding='utf-8') as stdout,(root/'stderr.log').open('w',encoding='utf-8') as stderr:
                    process=subprocess.Popen(argv,env=env,stdout=stdout,stderr=stderr)
                    try:
                        while process.poll() is None:
                            phase='startup'
                            try:phase=json.loads((root/'progress.json').read_text(encoding='utf-8')).get('phase','unknown')
                            except (OSError,ValueError):pass
                            samples.append(dict(phase=phase,at_seconds=time.perf_counter()-before,
                                                **sample_tree(process.pid,include_cpu=False)))
                            if time.perf_counter()-before>timeout_seconds:
                                timed_out=True;break
                            time.sleep(sample_seconds)
                    finally:
                        if process.poll() is None:
                            # Only this benchmark-owned worker tree, never the service.
                            import psutil
                            try:
                                children=psutil.Process(process.pid).children(recursive=True)
                                for child in reversed(children):child.terminate()
                            except psutil.NoSuchProcess:pass
                            process.terminate()
                        process.wait()
                elapsed=time.perf_counter()-before
                _write(root/'samples.json',samples)
                trial=json.loads((root/'trial.json').read_text(encoding='utf-8')) if (root/'trial.json').is_file() else {}
                if timed_out:trial=dict(trial,status='failed',error_type='TimeoutError',error='benchmark-owned worker exceeded its budget')
                for phase in trial.get('phases',[]):
                    phase['uss_observation']=summarize_uss([row for row in samples if row['phase']==phase['phase']])
                measured=dict(frames_per_trace=size,repeat=repeat,inputs=identities,argv=argv,
                    child_exit_code=process.returncode,timed_out=timed_out,subprocess_elapsed_seconds=elapsed,
                    worker_subtree_uss=summarize_uss(samples),trial=trial,trial_path=str(root/'trial.json'),
                    sampling_interval_seconds=sample_seconds,sample_path=str(root/'samples.json'))
                if baseline_trace_files:measured.update(baseline_inputs=baseline_identities,throughput_scope='target only; baseline bytes separately recorded')
                report['measurements'].append(measured);_write(output,report)
        report['distributions']=[dict(frames_per_trace=size,phase=phase,
            elapsed_seconds=distribution([row['elapsed_seconds'] for measured in report['measurements']
                if measured['frames_per_trace']==size for row in measured['trial'].get('phases',[]) if row['phase']==phase]))
            for size in sizes for phase in ('cold_parse','fact_restore','checkpoint_restore','result_reuse')]
        report['checks']=dict(all_trials=all(item['child_exit_code']==0 and item['trial'].get('status')=='passed'
            for item in report['measurements']),
            candidate_unchanged=_candidate_binding(native_library)==candidate,
            benchmark_unchanged=_sha(__file__)==report['benchmark_source_sha256'],
            inputs_unchanged=all(_sha(row['path'])==row['sha256'] for item in report['measurements'] for row in item['inputs']))
        if baseline_trace_files:
            report['checks']['baseline_inputs_unchanged']=all(_sha(row['path'])==row['sha256']
                for item in report['measurements'] for row in item['baseline_inputs'])
        report['status']='passed' if all(report['checks'].values()) else 'failed'
    except BaseException as exc:
        report.update(status='failed',error_type=type(exc).__name__,error=str(exc));raise
    finally:_write(output,report)
    return report


def main(argv=None):
    argv=sys.argv[1:] if argv is None else list(argv)
    if len(argv)==2 and argv[0]=='--native-worker':
        value=_run_native_trial(argv[1]);return 0 if value['status']=='passed' else 1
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
    parser.add_argument('--mode',choices=('native','http'),default='native')
    parser.add_argument('--native-library',required=True,help='explicit candidate; never silently selects the service/default library')
    parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--sample-seconds',type=float,default=.02)
    args=parser.parse_args(argv)
    if args.mode=='native':
        result=run_native_benchmark(args.workspace,args.output,native_library=args.native_library,
            sizes=tuple(int(value) for value in args.sizes.split(',')),trace_files=args.trace_files,
            repeats=args.repeats,timeout_seconds=args.timeout_seconds,source=args.source,sample_seconds=args.sample_seconds)
    else:
        _candidate_binding(args.native_library)
        os.environ['PERFSAGE_NATIVE_LIBRARY']=str(Path(args.native_library).resolve())
        result=run_benchmark(args.workspace,args.output,directory_files=args.directory_files,
        sizes=tuple(int(value) for value in args.sizes.split(',')),trace_files=args.trace_files,
        admission_seconds=args.admission_seconds,response_seconds=args.response_seconds,timeout_seconds=args.timeout_seconds,source=args.source)
    print(json.dumps({'status':result['status'],'output':str(Path(args.output).resolve()),'checks':result.get('checks',{})},ensure_ascii=False))
    return 0 if result['status']=='passed' else 1


if __name__=='__main__':raise SystemExit(main())
