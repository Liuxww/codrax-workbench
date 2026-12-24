"""Configured endpoints, dispatch control and observed workbench process ownership."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
import math
import re
from itertools import islice

from ..analysis_execution_policy import uses_framewise_codrax
from ..codrax_capacity import SUMMARY_ENDPOINT_CONCURRENCY,endpoint_key,endpoint_dispatch_paused,set_endpoint_dispatch
from .contracts import WorkbenchError
from .identifiers import DATED_ID
from .job_progress import progress_directory


_ENGINE_RUN_ID=re.compile(rf'(?:[a-f0-9]{{32}}|run-{DATED_ID})')


def endpoint_progress(store, job, endpoint_id, now):
    """Read small records owned by this live worker; never infer from caches."""
    run=job.get('engine_run_id')
    if not isinstance(run,str) or not _ENGINE_RUN_ID.fullmatch(run):return None
    from ..codrax_runtime import progress_path,retained_progress_path
    from .worker import execution_run
    directory=execution_run(store,job)/'codrax'
    path=progress_path(directory,endpoint_id)
    if not path.is_file():path=retained_progress_path(directory,endpoint_id)
    try:
        path.resolve().relative_to(directory.parent.resolve())
        with path.open('rb') as stream:raw=stream.read(8193)
        if len(raw)>8192:return None
        value=json.loads(raw)
        if value.get('schema')!=1 or value.get('endpoint_id')!=endpoint_id:return None
        expected={'pid':job['pid'],'start_identity':job['start_identity']}
        ancestors=value.get('ancestors',[])
        if not isinstance(ancestors,list) or len(ancestors)>16:return None
        if any(not isinstance(item,dict) or set(item)!={'pid','start_identity'} or type(item['pid']) is not int or not isinstance(item['start_identity'],str) for item in ancestors):return None
        if value.get('owner')!=expected and expected not in ancestors:return None
        started,updated=value['started_at'],value['updated_at']
        if any(type(x) not in (int,float) or not math.isfinite(x) for x in (started,updated)):return None
        if not 0<started<=updated<=now+1:return None
        successful,failed=value['successful'],value['failed']
        if any(type(x) is not int or not 0<=x<10**12 for x in (successful,failed)):return None
        recent=value['recent']
        if not isinstance(recent,list) or len(recent)>61:return None
        previous=-1;count=0;total=0
        for bucket in recent:
            if not isinstance(bucket,list) or len(bucket)!=2:return None
            second,number=bucket
            if type(second) is not int or type(number) is not int or number<=0 or not previous<second<=updated+1:return None
            previous=second;total+=number
            if now-60<second<=now:count+=number
        if total>successful:return None
        historical=job.get('status') in ('completed','partial','failed','cancelled')
        duration=max(0,updated-started) if historical else min(60,max(0,now-started))
        if historical:count=successful
        return dict(successful=successful,failed=failed,sample_seconds=round(duration,1),
                    throughput_per_minute=round(count*60/duration,2) if duration>0 and successful+failed>0 else None)
    except (OSError,ValueError,TypeError,KeyError,AttributeError):return None


def _path(value, cwd=None):
    path=Path(os.path.expandvars(value)).expanduser()
    if not path.is_absolute() and cwd:path=Path(cwd)/path
    return os.path.normcase(str(path.resolve()))


def observe_processes(job):
    """Only inspect an identity-checked service worker and its descendants."""
    import psutil
    if not job.get('pid') or not job.get('start_identity'):return None
    try:
        root=psutil.Process(job['pid'])
        if format(root.create_time(),'.6f')!=job['start_identity']:return None
        processes=[root]+root.children(recursive=True)
        rows=[];complete=True
        for process in processes:
            try:
                # These details stay internal; no command lines reach the API.
                rows.append(dict(pid=process.pid,start_identity=format(process.create_time(),'.6f'),executable=process.exe(),arguments=process.cmdline(),cwd=process.cwd()))
            except psutil.NoSuchProcess:continue
            except (psutil.AccessDenied,OSError):complete=False
        if format(root.create_time(),'.6f')!=job['start_identity']:return None
        return rows,complete
    except (psutil.NoSuchProcess,psutil.AccessDenied,OSError):return None


def discover_endpoint():
    """Discover the service environment's tool without invoking or enabling it."""
    path=shutil.which('codrax')
    return _path(path) if path and Path(path).is_file() else None


def observe_installed(path):
    """Exact executable identity; do not read external command lines or secrets."""
    import psutil
    running=False;complete=True
    try:
        for process in psutil.process_iter(['name']):
            try:
                name=process.info.get('name')
                if name is None:complete=False;continue
                if name.casefold()==Path(path).name.casefold() and _path(process.exe())==path:running=True
            except psutil.NoSuchProcess:continue
            except (psutil.AccessDenied,OSError):complete=False
    except (psutil.AccessDenied,OSError):complete=False
    return 'running' if running else 'idle' if complete else 'unknown'


def invocation_bindings(store,job,processes):
    """Read receipts for this attempt, with compatibility for engine-run receipts."""
    directory=progress_directory(store.root,job['id'],job['attempt'])/'codrax'
    run=job.get('engine_run_id')
    if directory.is_dir():
        paths=(directory/f'{process["pid"]}.json' for process in processes if 'pid' in process)
    elif not job.get('framewise_only') and isinstance(run,str) and _ENGINE_RUN_ID.fullmatch(run):
        from .worker import execution_run
        directory=execution_run(store,job)/'codrax'
        paths=islice(directory.glob('*/codrax-runtime.json'),1000)
    else:
        return {}
    bindings={}
    for path in paths:
        try:
            path.resolve().relative_to(directory.resolve())
            if path.stat().st_size>4096:continue
            value=json.loads(path.read_text(encoding='utf-8'))
            if value.get('schema')==1 and isinstance(value.get('pid'),int) and isinstance(value.get('start_identity'),str) and isinstance(value.get('endpoint_id'),str):
                bindings[(value['pid'],value['start_identity'])]=value['endpoint_id']
        except (OSError,ValueError,TypeError,AttributeError):continue
    return bindings


def _configured_slots(store, *, include_recent=False):
    with store.db() as db:
        profiles=db.execute('SELECT id,config FROM profiles ORDER BY id').fetchall()
        jobs=[dict(row) for row in db.execute("SELECT id,project_id,engine_run_id,request,projection,attempt,status,pid,start_identity FROM jobs WHERE kind='analysis' AND status IN ('running','stopping','recovery_required') ORDER BY created,id")]
        recent_jobs=[dict(row) for row in db.execute("SELECT id,project_id,engine_run_id,request,projection,status,pid,start_identity,updated FROM jobs WHERE kind='analysis' AND status IN ('completed','partial','failed','cancelled') AND engine_run_id IS NOT NULL ORDER BY updated DESC,id LIMIT 100")] if include_recent else []
    slots={};job_slots={};configuration_complete=True

    def register(raw, source, existing_only=False, active_job=None):
        nonlocal configuration_complete
        try:
            config=json.loads(raw)
            codrax=config.get('configuration',config).get('codrax') or {}
            if not isinstance(codrax.get('enabled',False),bool) or not isinstance(codrax.get('executables',[]),list):raise ValueError('invalid endpoint configuration')
            enabled=codrax.get('enabled') is True
            if enabled and not codrax.get('executables'):raise ValueError('missing endpoints')
            # Framewise investigations use the frozen executables with legacy dispatch off.
            framewise_only=active_job is not None and not enabled and uses_framewise_codrax(config)
            if framewise_only:active_job['framewise_only']=True
            keys=[]
            for index,item in enumerate(codrax.get('executables',[])):
                item={'path':item} if isinstance(item,str) else item
                path=_path(item['path']);cwd=None  # Runtime always uses the actual Trace parent.
                name=item.get('id') or 'codrax-%d' % (index+1)
                if not isinstance(name,str) or not isinstance(item.get('args',[]),list):raise ValueError('invalid endpoint')
                prefix=[]
                for argument in item.get('args',['--request','{request_prompt}']):
                    if '{' in argument:break
                    prefix.append(argument)
                dispatch_key=endpoint_key(dict(item,path=path))
                identity=[name,path,cwd,prefix]
                if item.get('capacity_key') is not None:identity.append(dispatch_key)
                key=hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:24]
                if existing_only:
                    if enabled and key in slots:keys.append(key)
                    continue
                slot=slots.setdefault(key,dict(id=key,name=name,enabled=False,path=path,cwd=cwd,prefix=prefix,profile_ids=[],job_ids=[],running_calls=0,uncertain=False,dispatch_key=dispatch_key))
                slot['enabled'] |= enabled
                if source is not None:slot['profile_ids'].append(source)
                if enabled or framewise_only:keys.append(key)
            return keys
        except (ValueError,TypeError,KeyError,AttributeError):
            if not existing_only:configuration_complete=False
            return []

    for profile in profiles:register(profile['config'],profile['id'])
    for job in jobs:job_slots[job['id']]=register(job['request'],None,active_job=job)
    recent_slots={job['id']:register(job['request'],None,existing_only=True) for job in recent_jobs}
    return slots,jobs,job_slots,recent_jobs,recent_slots,configuration_complete


def change_dispatch(store, slot_id, enabled):
    slots,*_=_configured_slots(store)
    slot=slots.get(slot_id)
    if not slot or not slot['enabled']:raise WorkbenchError('not_found',404)
    set_endpoint_dispatch(store.root/'codrax-capacity',slot['dispatch_key'],enabled)
    return dict(id=slot_id,dispatch_enabled=enabled)


def snapshot(store, probe=observe_processes, discover=None, installed_probe=observe_installed):
    now=time.time()
    slots,jobs,job_slots,recent_jobs,recent_slots,configuration_complete=_configured_slots(store,include_recent=True)
    for job in jobs:
        keys=job_slots[job['id']]
        if not keys:continue
        observed=probe(job)
        if observed is None:
            for key in keys:slots[key]['uncertain']=True
            continue
        processes,complete=observed
        bindings=invocation_bindings(store,job,processes)
        for key in keys:
            if not complete:slots[key]['uncertain']=True
        for process in processes:
            endpoint=bindings.get((process.get('pid'),process.get('start_identity')))
            bound=[key for key in keys if slots[key]['name']==endpoint] if endpoint else []
            if len(bound)==1:
                slot=slots[bound[0]]
                slot['running_calls']+=1
                if job['id'] not in slot['job_ids']:slot['job_ids'].append(job['id'])
                continue
            candidates=[]
            arguments=process.get('arguments',[])
            paths={_path(value,process.get('cwd')) for value in [process.get('executable','')]+arguments[:3] if value and not value.startswith('-') and len(value)<4096}
            for key in keys:
                slot=slots[key]
                if slot['path'] not in paths or (slot['cwd'] and slot['cwd']!=_path(process.get('cwd') or '.')):continue
                positions=[index for index,value in enumerate(arguments[:3]) if value and not value.startswith('-') and len(value)<4096 and _path(value,process.get('cwd'))==slot['path']]
                if slot['prefix'] and not any(arguments[index+1:index+1+len(slot['prefix'])]==slot['prefix'] for index in positions):continue
                if not slot['prefix'] and Path(slot['path']).stem.lower() in ('python','python3','node','bash','sh','cmd','powershell'):
                    slot['uncertain']=True;continue
                candidates.append(key)
            if len(candidates)==1:
                slot=slots[candidates[0]]
                slot['running_calls']+=1
                if job['id'] not in slot['job_ids']:slot['job_ids'].append(job['id'])
            elif candidates:
                for key in candidates:slots[key]['uncertain']=True
    result=[]
    for slot in slots.values():
        status='busy' if slot['job_ids'] else 'unknown' if slot['uncertain'] else 'disabled' if not slot['enabled'] else 'unavailable' if not Path(slot['path']).is_file() else 'idle'
        result.append({key:slot[key] for key in ('id','name','enabled','profile_ids','job_ids')})
        if slot['enabled']:
            result[-1]['dispatch_enabled']=not endpoint_dispatch_paused(store.root/'codrax-capacity',slot['dispatch_key'])
        result[-1]['status']=status
        result[-1]['running_calls']=slot['running_calls'] if not slot['uncertain'] else None
        result[-1]['concurrency_per_run']=SUMMARY_ENDPOINT_CONCURRENCY
        result[-1]['source']='configuration'
        # Ownership determines the border; telemetry survives gaps between calls.
        # Framewise calls write attempt receipts, not legacy per-endpoint progress files.
        metrics=[None if job.get('framewise_only') else endpoint_progress(store,job,slot['name'],now)
                 for job in jobs if slot['id'] in job_slots[job['id']]]
        result[-1]['performance']=None
        if metrics and all(item is not None for item in metrics):
            rates=[item['throughput_per_minute'] for item in metrics]
            result[-1]['performance']=dict(successful=sum(item['successful'] for item in metrics),
                failed=sum(item['failed'] for item in metrics),sample_seconds=min(item['sample_seconds'] for item in metrics),
                throughput_per_minute=round(sum(rates),2) if all(rate is not None for rate in rates) else None)
            result[-1]['performance']['source']='live'
        elif not metrics:
            for job in recent_jobs:
                if slot['id'] not in recent_slots[job['id']]:continue
                metric=endpoint_progress(store,job,slot['name'],job['updated'])
                if metric is not None and metric['throughput_per_minute'] is not None:
                    result[-1]['performance']=dict(metric,source='last_run',job_id=job['id'],measured_at=job['updated'])
                    break
    # Environment discovery is an onboarding fallback, not another configured
    # executor. Explicit slots are authoritative even when disabled/unavailable.
    discovered=(discover or discover_endpoint)() if not slots and configuration_complete else None
    if discovered:
        result.append(dict(id=hashlib.sha256(('discovered:'+discovered).encode()).hexdigest()[:24],
                           name='Codrax',enabled=False,profile_ids=[],job_ids=[],status='discovered',
                           source='environment',runtime_status=installed_probe(discovered)))
    return dict(items=result,checked_at=time.time(),configuration_complete=configuration_complete,scope='workbench_process_trees')
