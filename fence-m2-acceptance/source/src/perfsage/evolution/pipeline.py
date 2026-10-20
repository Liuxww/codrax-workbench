"""Public capability lifecycle: source gate -> package -> checks -> human gate.

Known deterministic handlers are packaged without model-written executable code.
Unknown handlers stay as implementation requests, never silently become rules.
"""
import json
import os
import shutil
import time
import uuid
from pathlib import Path
from .store import digest
from .review import read_json,import_proposals,SourceVerifier,export_packets
from .implementation import core_root,snapshot,file_digest,_check
from .applicability import validate_scope
from . import packages

HANDLER='art_lock_owner_wait_chain_v1'
HANDLER_COMPONENTS={HANDLER:'aosp.art','bionic_pi_owner_wait_chain_v1':'aosp.bionic','oh_ffrt_lock_context_v1':'oh.ffrt'}
HANDLER_CAPTURES={'oh_ffrt_lock_context_v1':dict(tid_namespace='linux_tid',task_identity='process_scoped_gid')}
HANDLER_REPOSITORIES={HANDLER:'https://android.googlesource.com/platform/art',
    'bionic_pi_owner_wait_chain_v1':'https://android.googlesource.com/platform/bionic',
    'oh_ffrt_lock_context_v1':'https://github.com/openharmony/resourceschedule_ffrt'}


def _under(path,root):
    try:path.relative_to(root);return True
    except ValueError:return False


def _freeze_core(store,root):
    """Materialize an immutable public candidate, not the changing checkout."""
    root=root.resolve();directory=store.root/'code-snapshots'
    if directory.is_symlink() or directory.resolve().parent!=store.root:raise ValueError('candidate root escapes workspace')
    directory.mkdir(exist_ok=True);temporary=directory/('.stage-'+str(time.time_ns()));temporary.mkdir()
    captured=[]
    for folder in ('src','native','scripts','tests'):
        for path in sorted((root/folder).rglob('*')):
            allowed={'src':('.py','.json'),'native':('.cpp','.h'),'scripts':('.py','.sh'),'tests':('.py',)}[folder]
            if not path.is_file() or path.suffix not in allowed:continue
            if path.is_symlink() or not _under(path.resolve(),root):raise ValueError('candidate source link escapes core')
            relative=path.relative_to(root);target=temporary/relative;target.parent.mkdir(parents=True,exist_ok=True)
            before=path.stat();shutil.copyfile(path,target);after=path.stat()
            if (before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):
                raise ValueError('source changed while capturing candidate; retry explicitly')
            captured.append((relative.as_posix(),file_digest(target)))
    for name in ('pyproject.toml','AGENTS.md'):
        if (root/name).is_file():
            shutil.copyfile(root/name,temporary/name);captured.append((name,file_digest(temporary/name)))
    identity=digest(captured);destination=directory/identity
    if destination.exists():
        if destination.is_symlink() or any(not (destination/p).is_file() or file_digest(destination/p)!=sha for p,sha in captured):
            raise ValueError('existing candidate copy changed')
        # Only the just-created, validated public copy is redundant; never core.
        if temporary.resolve().parent!=directory or not temporary.name.startswith('.stage-'):raise ValueError('unsafe candidate cleanup')
        shutil.rmtree(temporary)
    else:temporary.rename(destination)
    _write_owned(store,'code-manifests',identity,dict(files=[list(row) for row in captured]))
    return destination


def _candidate_checks(settings,origin,candidate):
    def located(value):
        if value.startswith('{'):return value
        path=Path(value)
        if path.is_absolute() and _under(path.resolve(),origin.resolve()):
            target=candidate/path.resolve().relative_to(origin.resolve())
            if target.is_file():return str(target)
        return value
    return [dict(row,argv=[located(v) for v in row['argv']],inputs=[located(v) for v in row['inputs']]) for row in _checks(settings)]


def _checks(settings):
    checks=(settings.get('public_pipeline') or {}).get('checks')
    if not isinstance(checks,list) or len(checks)!=3 or {r.get('role') for r in checks if isinstance(r,dict)}!={'behavior','counterexample','performance'}:
        raise ValueError('operator behavior, counterexample and performance checks required')
    for row in checks:
        if set(row)!={'role','argv','inputs'} or not isinstance(row['argv'],list) or not row['argv'] or any(not isinstance(v,str) or '\0' in v for v in row['argv']):
            raise ValueError('operator checks must be argv arrays, never model commands')
        if not isinstance(row['inputs'],list) or not row['inputs'] or '{kernel}' not in row['argv'] or '{result}' not in row['argv']:
            raise ValueError('frozen inputs and exact evaluated kernel/result placeholders required')
    return checks


def _write_owned(store,folder,identity,value):
    directory=store.root/folder
    if directory.is_symlink() or directory.resolve().parent!=store.root:raise ValueError('pipeline output escapes workspace')
    directory.mkdir(exist_ok=True);path=directory/(identity+'.json')
    if path.is_symlink():raise ValueError('pipeline output is a symlink')
    if path.exists():
        if read_json(path)!=value:raise ValueError('immutable pipeline output changed')
    else:
        temporary=directory/('.'+uuid.uuid4().hex+'.tmp')
        try:
            with temporary.open('x',encoding='utf8') as stream:
                json.dump(value,stream,ensure_ascii=False,indent=2)
                stream.flush();os.fsync(stream.fileno())
            # Publish a fully written inode without replacing another writer's
            # immutable result. Readers never observe half-written JSON.
            try:os.link(str(temporary),str(path))
            except FileExistsError:
                if path.is_symlink() or read_json(path)!=value:raise ValueError('immutable pipeline output changed')
        finally:
            temporary.unlink()
    return str(path)


def lock_proposal(store,settings):
    """Consume the existing source-audit result, not a new fabricated LLM result."""
    from importlib import resources
    with resources.open_text('perfsage.knowledge','public_lock_owner_sources.json',encoding='utf8') as stream:audit=json.load(stream)
    evidence=[dict(row,repository=audit['repository'],commit=audit['commit']) for row in audit['excerpts']]
    proposal=dict(mechanism_id='public.art.lock_owner_wait_chain',handler=HANDLER,
        origin='deterministic_import_of_existing_reviewed_source_audit_not_new_model_research',
        source_evidence=evidence,claims=[audit['verified_interpretation']],
        required_facts=['synchronous_lock_marker','process_and_thread_lifetime','actual_wait_intervals','owner_wakeup'],
        counterexamples=['missing_owner_identity','reused_tid','conflicting_wake','unknown_component_version'],
        tests=['owner_running_and_upstream_wait','invalid_identity_and_wake','cycle_and_budget','bounded_native_source_cost'],
        applicability=[dict(component='aosp.art',repository=audit['repository'],commits=[audit['commit']],
            capture=dict(tid_namespace='linux_tid'))])
    body=dict(schema='codrax-mechanism-candidates/1',proposals=[proposal])
    return dict(path=_write_owned(store,'pipeline-proposals',digest(body),body),proposal_digest=digest(proposal))


def stage(store,settings,path):
    imported=import_proposals(store,settings,path);results=[]
    for row in imported['candidates']:
        if row['status']!='source_verified_pending_behavior_review':
            results.append(dict(candidate_id=row['id'],state='source_rejected'));continue
        candidate=store.candidate(row['id']);proposal=json.loads(candidate['payload'])
        scope=validate_scope(proposal.get('applicability'))
        proof={(r['repository'],r['commit']) for r in proposal['source_evidence']}
        if any((r['repository'],commit) not in proof for r in scope for commit in r['commits']):
            raise ValueError('applicability commit has no pinned source proof')
        handler=proposal.get('handler')
        domain_review=json.loads(candidate['review'])
        if handler in HANDLER_COMPONENTS and any(r.get('access_domain')!='public' for r in domain_review['evidence']):
            raise ValueError('public handler package cannot override public core with internal source evidence')
        if handler not in HANDLER_COMPONENTS:
            task=dict(schema='codrax-public-implementation-request/1',candidate_id=row['id'],
                core_snapshot=snapshot(core_root()),proposal=proposal,release_approved=False,
                state='requires_reviewed_native_handler',
                next_action='Use existing prepare-implementation/verify-implementation for an isolated internal extension; public native changes require an isolated core implementation worker. Never execute proposal commands.')
            results.append(dict(candidate_id=row['id'],state=task['state'],
                task_path=_write_owned(store,'implementation-requests',digest(task),task)));continue
        if len(scope)!=1 or scope[0]['component']!=HANDLER_COMPONENTS[handler] or scope[0]['capture']!=HANDLER_CAPTURES.get(handler,{'tid_namespace':'linux_tid'}):
            raise ValueError('known lock handler requires its exact component and Linux TID capture')
        repository=scope[0]['repository'].rstrip('/')
        if repository.endswith('.git'):repository=repository[:-4]
        if repository!=HANDLER_REPOSITORIES[handler]:raise ValueError('native handler producer repository does not match its component')
        origin=core_root();candidate_root=_freeze_core(store,origin)
        checks=_candidate_checks(settings,origin,candidate_root)
        frozen={str(Path(p).resolve()):file_digest(Path(p).resolve()) for check in checks for p in check['inputs']}
        configured=Path(settings.get('public_pipeline',{}).get('native_library','')).resolve()
        if not configured.is_file() or configured.is_symlink():raise ValueError('operator native artifact required')
        directory=store.root/'artifacts'
        if directory.is_symlink() or directory.resolve().parent!=store.root:raise ValueError('artifact directory escapes workspace')
        directory.mkdir(exist_ok=True);sha=file_digest(configured)
        target=directory/(sha+configured.suffix)
        if target.is_symlink():raise ValueError('artifact is a symlink')
        if not target.exists():
            with configured.open('rb') as source,target.open('xb') as output:shutil.copyfileobj(source,output,1024*1024)
        if file_digest(target)!=sha:raise ValueError('artifact changed during copy')
        package=dict(schema='codrax-capability-package/1',candidate_id=row['id'],handler=handler,
            applicability=scope,source_review=json.loads(candidate['review']),
            code_evidence=proposal['source_evidence'],
            required_facts=proposal['required_facts'],claims=proposal['claims'],
            code_guidance=dict(status='investigation_direction_only',code_change_approved=False,
                applicability='pinned_upstream_not_vendor_build_inference',
                direction=('核对同任务锁调用、执行段和唤醒路径，补齐锁对象、持有者及Ready证据；观测间隔不当作持锁、纯阻塞或排队时长。' if handler=='oh_ffrt_lock_context_v1' else
                    '沿已核验owner唤醒和实际等待继续调查持锁关联线程的执行或上游依赖；不能据采样owner或锁名直接指定修改锁粒度。')),
            core_snapshot=snapshot(candidate_root),candidate_root=candidate_root.relative_to(store.root).as_posix(),
            checks=checks,frozen_check_inputs=frozen,
            artifacts=[dict(name='kernel',object_key='artifacts/'+target.name,sha256=sha)],
            runtime_llm=False,abi=(dict(public_lifecycle_task_lock_context=1) if handler=='oh_ffrt_lock_context_v1' else dict(public_lifecycle_locks=1,public_lifecycle_pthread_locks=1)
                if handler=='bionic_pi_owner_wait_chain_v1' else dict(public_lifecycle_locks=1)),
            ownership_boundary=('observed_task_execution_context_not_owner_wait_or_queue_attribution' if handler=='oh_ffrt_lock_context_v1' else
                'sampled_owner_plus_observed_wake_not_interval_long_ownership'))
        identity=packages.put(store,'capability_packages',package)
        _write_owned(store,'package-manifests',identity,package)
        results.append(dict(candidate_id=row['id'],package_id=identity,state='packaged_pending_checks'))
    return dict(stages=results,publication='requires_explicit_human_approval')


def evaluate(store,settings,package_id,*,force=False):
    package=packages.get(store,'capability_packages',package_id);root=(store.root/package['candidate_root']).resolve()
    if root.parent!=store.root/'code-snapshots' or root.is_symlink():raise ValueError('invalid frozen candidate root')
    if snapshot(root)!=package['core_snapshot']:raise ValueError('core changed; restage against current source')
    packages.check_artifacts(store,package)
    packages.check_candidate(store,package)
    if _candidate_checks(settings,core_root(),root)!=package['checks']:raise ValueError('acceptance commands changed; restage required')
    frozen=package['frozen_check_inputs']
    if any(file_digest(Path(p))!=sha for p,sha in frozen.items()):raise ValueError('frozen acceptance inputs changed')
    if not force:
        with store.db() as db:prior=db.execute('SELECT evaluation FROM capability_latest_evaluation WHERE package=?',(package_id,)).fetchone()
        if prior:
            previous=packages.get(store,'capability_evaluations',prior[0])
            return dict(evaluation_id=prior[0],package_id=package_id,status=previous['status'],reused=True)
    candidate=store.candidate(package['candidate_id']);proposal=json.loads(candidate['payload'])
    evidence=[SourceVerifier(settings).verify(row) for row in proposal['source_evidence']]
    if any(row['status']!='source_verified' for row in evidence):raise ValueError('source revalidation failed')
    config=settings.get('public_pipeline') or {};checks=package['checks']
    directory=store.root/'pipeline-checks'
    if directory.is_symlink():raise ValueError('check log directory is a symlink')
    directory.mkdir(exist_ok=True);attempt=str(time.time_ns());outcomes=[]
    timeout=config.get('check_timeout_seconds',300)
    if type(timeout) is not int or not 1<=timeout<=1200:raise ValueError('invalid check timeout')
    for index,row in enumerate(checks):
        report=directory/(attempt+'-'+str(index)+'.json')
        substitutions={'{kernel}':str(store.root/package['artifacts'][0]['object_key']),'{result}':str(report)}
        argv=[substitutions.get(arg,arg) for arg in row['argv']]
        outcome=_check(argv,root,directory/(attempt+'-'+str(index)+'.log'),timeout)
        if outcome['exit_code']==0 and not outcome['resource_limit_hit']:
            if report.is_symlink() or report.resolve().parent!=directory:raise ValueError('check report escaped the owned directory')
            observed=read_json(report)
            if observed.get('schema')!='codrax-lock-capability-check/1' or observed.get('role')!=row['role'] or observed.get('status')!='passed' or observed.get('kernel_digest')!=package['artifacts'][0]['sha256']:
                raise ValueError('check report is not bound to the evaluated kernel/role')
            outcome['report_digest']=file_digest(report)
        outcomes.append(dict(role=row['role'],**outcome))
        if outcome['exit_code'] or outcome['resource_limit_hit']:break
    unchanged=snapshot(root)==package['core_snapshot'] and all(file_digest(Path(p))==sha for p,sha in frozen.items())
    try:packages.check_candidate(store,package)
    except ValueError:unchanged=False
    packages.check_artifacts(store,package)
    passed=unchanged and len(outcomes)==3 and all(r['exit_code']==0 and not r['resource_limit_hit'] for r in outcomes)
    evaluation=dict(schema='codrax-capability-evaluation/1',attempt_id=attempt,package_id=package_id,status='passed' if passed else 'failed',
        core_unchanged=unchanged,frozen_check_inputs=frozen,checks=checks,outcomes=outcomes,
        independent_quality_accepted=False,
        quality_limit='Operator regression/performance commands are not independent real-positive causal ground truth.',
        release_approved=False)
    identity=packages.put(store,'capability_evaluations',evaluation)
    _write_owned(store,'evaluations',identity,evaluation)
    return dict(evaluation_id=identity,package_id=package_id,status=evaluation['status'],
        next_state='awaiting_staging_approval' if passed else 'evaluation_failed',production_quality_accepted=False)


def cycle(store,settings,proposal=None):
    from .scanner import scan,drain_research
    scanned=[scan(store,source,settings) for source in settings['repositories']]
    research=drain_research(store,settings.get('llm') or {})
    packets=export_packets(store,settings)
    paths=[proposal] if proposal else []
    packages.initialize(store)
    with store.db(write=True) as db:
        db.execute('CREATE TABLE IF NOT EXISTS pipeline_research_imports(id TEXT PRIMARY KEY,state TEXT)')
    with store.db() as db:
        completed=list(db.execute("SELECT id,payload FROM research WHERE status='candidate' AND id NOT IN (SELECT id FROM pipeline_research_imports WHERE state IN ('completed','requires_literal_source_and_component_followup')) ORDER BY id LIMIT 8"))
    for row in completed:
        value=json.loads(row['payload'])['candidate']
        if value.get('schema')=='codrax-mechanism-proposal/2':
            body=dict(schema='codrax-mechanism-candidates/1',proposals=[value])
            paths.append(_write_owned(store,'pipeline-proposals',digest(body),body));state='structured_proposal_exported'
        else:
            followup=dict(state='requires_literal_source_and_component_followup',research_id=row['id'],proposal=value,
                instructions='Return a structured version-2 proposal; do not invent source lines or widen component compatibility.')
            _write_owned(store,'implementation-requests',digest(followup),followup);state=followup['state']
        with store.db(write=True) as db:db.execute('INSERT INTO pipeline_research_imports VALUES(?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state',(row['id'],state))
    if not paths:return dict(scan=scanned,research=research,export=packets,state='awaiting_structured_proposal')
    stages=[]
    for path in paths:stages.extend(stage(store,settings,path)['stages'])
    staged=dict(stages=stages)
    evaluated=[evaluate(store,settings,row['package_id']) for row in staged['stages'] if 'package_id' in row]
    with store.db(write=True) as db:
        for row in completed:db.execute("UPDATE pipeline_research_imports SET state='completed' WHERE id=? AND state='structured_proposal_exported'",(row['id'],))
    return dict(scan=scanned,research=research,export=packets,staged=staged,evaluated=evaluated,
        publication='requires_explicit_human_approval',runtime_research=False)
