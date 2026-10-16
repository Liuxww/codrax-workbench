"""Operator-owned agent handoff and checks. No model commands are executable."""
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import time

from .store import digest


def core_root():return Path(__file__).resolve().parents[3]


def file_digest(path):
    value=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


def snapshot(root):
    paths=[]
    for folder in ('src','native'):
        for path in sorted((root/folder).rglob('*')):
            if path.is_file() and path.suffix in ('.py','.cpp','.h','.json'):
                paths.append((path.relative_to(root).as_posix(),file_digest(path)))
    for name in ('pyproject.toml','AGENTS.md'):
        if (root/name).is_file():paths.append((name,file_digest(root/name)))
    return digest(paths)


def private_root(path,core):
    path=Path(path).resolve();core=core.resolve()
    if path==core or core in path.parents or path in core.parents or path==Path(path.anchor):
        raise ValueError('private workspace must be separate from and not contain the core')
    if not path.is_dir():raise ValueError('private workspace must already exist')
    return path


def prepare(store,settings,candidate_id):
    return _prepare(store,settings,candidate_id,snapshot(core_root()))


def prepare_many(store,settings,candidate_ids):
    """One core fingerprint per bounded handoff batch, not per source chunk."""
    frozen=snapshot(core_root())
    return [_prepare(store,settings,identity,frozen) for identity in candidate_ids]


def _prepare(store,settings,candidate_id,core_snapshot):
    root=core_root();private=private_root(settings['private_workspace'],root)
    candidate=store.candidate(candidate_id)
    if candidate['status']!='source_verified_pending_behavior_review':raise ValueError('source evidence has not passed')
    checks=settings.get('implementation_checks',[])
    if not isinstance(checks,list) or any(not isinstance(row,list) or not row or any(not isinstance(arg,str) or '\x00' in arg for arg in row) for row in checks):
        raise ValueError('checks must be operator-owned argv arrays')
    task=dict(schema='codrax-implementation-task/1',candidate_id=candidate_id,
        proposal=json.loads(candidate['payload']),source_review=json.loads(candidate['review']),
        private_workspace=str(private),core_workspace=str(root),core_snapshot=core_snapshot,
        analysis_ir='codrax-analysis-ir/1',checks=checks,
        contract_resources=dict(analysis_ir='perfsage.evolution.contracts/analysis-ir.schema.json',
            extension_manifest='perfsage.evolution.contracts/extension-manifest.schema.json'),
        native_boundaries=dict(scenario_abi=2,public_mechanisms_abi=2,public_lifecycle_abi=1,public_task_context_abi=1,public_block_sites_abi=1,public_async_observations_abi=1,
            private_extension_sdk='not_implemented'),
        instructions=[
            'Review the causal claim and counterexamples before implementation; reject unsupported proposals.',
            'Write private C++ calculation modules and thin Python orchestration only in the private workspace.',
            'Core source, frozen answers, deployment state and credentials are read-only. Never modify them.',
            'Do not invent SDK functions. If host capability is missing, return a core interface request, not a core patch.',
            'Return code, development tests, mechanism-specific verification and risks; model claims are not test results.',
            'No deployment, publication, network source research during online analysis, or silent Python rule fallback.'
        ],runtime_extension_loader='not_implemented',release_approved=False)
    identity=store.save_implementation_task(task)
    directory=private/'agent-tasks'
    if directory.resolve().parent!=private or directory.is_symlink():raise ValueError('agent task directory escapes workspace')
    directory.mkdir(exist_ok=True);path=directory/(identity+'.json')
    if path.is_symlink():raise ValueError('task is a symlink')
    if path.exists():
        from .review import read_json
        if read_json(path)!=dict(task,task_id=identity):raise ValueError('existing agent task was modified')
    if not path.exists():
        with path.open('x',encoding='utf8') as stream:json.dump(dict(task,task_id=identity),stream,ensure_ascii=False,indent=2)
    return dict(task_id=identity,path=str(path),state='ready_for_agent_review',release_approved=False)


def _check(argv,cwd,log,timeout):
    # Run only commands frozen from operator config, never strings from a proposal.
    # Use a dedicated sandbox account with OS-enforced read-only core access.
    environment={key:value for key,value in os.environ.items() if key.upper() in
        ('PATH','SYSTEMROOT','WINDIR','TEMP','TMP','HOME','USERPROFILE','COMSPEC','PATHEXT','LANG','LC_ALL')}
    options=dict(cwd=str(cwd),env=environment,stdin=subprocess.DEVNULL)
    if os.name=='posix':options['start_new_session']=True
    else:options['creationflags']=subprocess.CREATE_NEW_PROCESS_GROUP
    with log.open('xb') as output:
        process=subprocess.Popen(argv,stdout=output,stderr=subprocess.STDOUT,**options)
        deadline=time.monotonic()+timeout;limited=False
        while process.poll() is None:
            if time.monotonic()>deadline or log.stat().st_size>64*1024*1024:
                limited=True
                if os.name=='posix':os.killpg(process.pid,signal.SIGKILL)
                else:subprocess.run(['taskkill','/PID',str(process.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=False)
                break
            time.sleep(.1)
        code=process.wait()
    return dict(exit_code=code,resource_limit_hit=limited,log_digest=file_digest(log))


def verify(store,settings,task_id):
    task=store.implementation_task(task_id);core=core_root()
    private=private_root(task['private_workspace'],core)
    if private!=private_root(settings['private_workspace'],core):raise ValueError('private workspace no longer authorized')
    if task['core_workspace']!=str(core) or snapshot(core)!=task['core_snapshot']:
        raise ValueError('core changed since task preparation; explicitly rebase and prepare a new task')
    if not settings.get('implementation_checks_enabled',False):raise ValueError('operator checks are disabled')
    if os.name!='posix':raise ValueError('isolated implementation checks require a Linux validation worker')
    if hasattr(os,'geteuid') and os.geteuid()==0:raise ValueError('validation must not run as root')
    if not os.statvfs(core).f_flag & os.ST_RDONLY:raise ValueError('validation worker requires a read-only core mount')
    if not task['checks']:raise ValueError('operator validation commands are not configured')
    timeout=settings.get('implementation_check_timeout_seconds',300)
    if type(timeout) is not int or not 1<=timeout<=1200:raise ValueError('invalid validation timeout')
    directory=store.root/'validations';directory.mkdir(exist_ok=True)
    if directory.is_symlink() or directory.resolve().parent!=store.root:raise ValueError('validation directory escapes workspace')
    attempt=str(time.time_ns());results=[]
    for index,argv in enumerate(task['checks']):
        results.append(_check(argv,private,directory/(task_id+'-'+attempt+'-'+str(index)+'.log'),timeout))
        if results[-1]['exit_code'] or results[-1]['resource_limit_hit']:break
    unchanged=snapshot(core)==task['core_snapshot']
    passed=unchanged and len(results)==len(task['checks']) and all(row['exit_code']==0 and not row['resource_limit_hit'] for row in results)
    result=dict(schema='codrax-implementation-check/1',task_id=task_id,core_unchanged=unchanged,checks=results,
        status='operator_checks_passed' if passed else 'failed',independent_acceptance_proven=False,release_approved=False)
    with (directory/(task_id+'-'+attempt+'.json')).open('x',encoding='utf8') as stream:json.dump(result,stream,indent=2)
    return result
