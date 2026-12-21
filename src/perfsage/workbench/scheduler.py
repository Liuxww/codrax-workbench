"""One persistent dispatcher, with engine-owned execution and service projections."""
import json
import logging
import os
import shutil
from threading import Event,Thread,RLock,Lock,Timer
import weakref
import time
from .contracts import runtime_limits,WorkbenchError
from .memory_budget import available_memory
from .storage import encode,identity
from .processes import DispatcherLock,ProcessTree,worker_command,process_alive
from .worker import authorized,execution_workspace,reconcile_mapping,save_projection,validate_request,publication_summary
from ..vnext import tasks
from .worker_capacity import allocated_workers,unowned_workers,worker_demand,preparation_demand
from .job_authority import (TERMINAL,request_cancel,begin_attempt,bind_process,
    record_process_exit,record_launch_failure,reject_queued,recover_attempt,prepare_recovery_publication)


def _output_size(roots):
    total=0
    for root in roots:
        if not root.exists():continue
        for path in root.rglob('*'):
            try:
                if path.is_file():total+=path.stat().st_size
            except FileNotFoundError:pass # atomic publication can rename a temp file
    return total


def _tree_stopped(tree):
    if tree.process.poll() is None:return False
    if hasattr(tree,'poll_stopped'):return tree.poll_stopped()
    return not hasattr(tree,'stopped') or tree.stopped()


# Linux measurements before the first compute grant: ~55 MiB worker USS
# (including ~35 MiB private native mappings) plus ~9 MiB heartbeat.
ANALYSIS_START_BYTES=64*1024**2


class Scheduler:
    def __init__(self,store,limits=None,*,summary_model=None,before_recovery=None):
        self.store=store;self.limits=runtime_limits(limits);self.active={}
        self.before_recovery=before_recovery
        self.summary_model=summary_model
        self.lock=DispatcherLock(store.root/'scheduler.lock');self.stop_event=Event();self.thread=None
        self.wake_event=Event()
        self.guard=RLock();self.started=False;self.last_project=None;self.last_user={}
        self.tick_guard=Lock()
        self.observed_memory=0
        self.starting_bytes=0
        self.memory_waiting=False
        self.memory_sample_complete=True
        self.compute_pool=None
        self.release_root=None
        from .output_sampler import OutputSizeSampler
        self.output_sampler=OutputSizeSampler(self.limits['workers'],lambda roots:_output_size(roots))
        self.progress_sampler=OutputSizeSampler(2,
            lambda args:tasks.task_progress(execution_workspace(self.store,args[0]),args[0]['engine_run_id']),
            interval=.5,stage='job_progress')
        # Parser workers do not bound Agent/tool subprocesses. Only an explicit
        # operator limit restricts the owned tree; zero retains lifecycle ownership.
        self.process_limit=self.limits.get('max_task_processes',0)
        from .result_cleanup import ResultCleanup
        self.result_cleanup=ResultCleanup(store)
        from .job_intents import ControlIntentDelivery
        self.control_intents=ControlIntentDelivery(store.db,self._send_cancel_intent)
        self.cancel_sampler=OutputSizeSampler(1,lambda _:self.control_intents.deliver_cancellations(),
            interval=.5,stage='engine_cancel')
        self.mapping_sampler=OutputSizeSampler(2,lambda args:(reconcile_mapping(self.store,args[0]),),
            interval=.5,stage='engine_mapping')
        from .evolution_collection import GapCollectionPump
        self.gap_collection=GapCollectionPump(store)
    def start(self,background=True):
        with self.guard:
            if self.started:return self
            self.stop_event.clear()
            self.wake_event.clear()
            self.lock.acquire()
            try:
                if self.before_recovery:self.before_recovery()
                self._recover()
                from .version_lifecycle import mark_unmarked
                mark_unmarked(self.store)
                from .compute_pool import ComputePool
                input_capacity=min(self.limits['max_tree_rss_bytes'],available_memory())//2
                self.compute_pool=ComputePool(self.limits['workers'],input_capacity=input_capacity,
                                              download_capacity=self.limits['download_workers'])
                self.compute_pool.start()
            except BaseException:self.lock.close();raise
            self.started=True
            if background:
                self.thread=Thread(target=self._loop,name='workbench-dispatch',daemon=True);self.thread.start()
        return self
    def _loop(self):
        while not self.stop_event.is_set():
            try:self.tick()
            except Exception:
                import logging
                logging.getLogger(__name__).exception('workbench dispatch tick failed')
            self.wake_event.wait(.5);self.wake_event.clear()
    def _recover(self):
        # One startup reconciliation covers legacy registrations and a crash
        # between the service cancellation and engine submission mapping.
        from .job_intents import enqueue
        with self.store.db(write=True) as db:
            for row in db.execute('SELECT id,control_revision FROM jobs WHERE cancel_requested=1').fetchall():
                enqueue(db,row['id'],row['control_revision'],'cancel')
        with self.store.db() as db:
            jobs=db.execute("SELECT * FROM jobs WHERE status IN ('running','preparing','stopping','queued','accepted')").fetchall()
        for job in jobs:
            status=reconcile_mapping(self.store,job) if job['kind']=='analysis' else None
            alive=process_alive(job['pid'],job['start_identity']) if job['pid'] else False
            if alive:
                # Never adopt or kill an unowned process solely on its PID.
                state='recovery_required'
            elif status and status['status'] in ('completed','partial') and not job['cancel_requested']:
                with self.store.db() as db:permitted=authorized(db,job)
                if permitted:
                    from .artifacts import publish_job,uses_summary_publication
                    # Recovery of a confirmed result is a dispatcher action,
                    # fenced by the existing attempt and cancellation intent.
                    with self.store.db(write=True) as db:
                        if not prepare_recovery_publication(db,job['id'],job['attempt'],authorized=authorized):continue
                    request=validate_request(job)
                    state,summary=publication_summary(self.store,job,request,status)
                    save_projection(self.store,job['id'],job['attempt'],'analysis',**summary)
                    from .job_progress import read_progress
                    if publish_job(self.store,job['id'],status,attempt=job['attempt'],outcome_status=state,
                        outcome_progress=read_progress(self.store.root,job['id'],job['attempt']),
                        **(dict(progressive=True) if uses_summary_publication(request) else {})):
                        continue
                    with self.store.db() as db:
                        current=db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone()
                        state='cancelled' if current and (current['cancel_requested'] or not authorized(db,current)) else 'recovery_required'
                else:state='cancelled'
            elif job['cancel_requested']:state='cancelled'
            elif job['status'] in ('running','preparing','stopping'):state='recovery_required'
            else:continue
            from .job_progress import read_progress
            progress=read_progress(self.store.root,job['id'],job['attempt'])
            with self.store.db(write=True) as db:
                recover_attempt(db,job['id'],job['attempt'],state,progress,owner_alive=alive)
    def notify_revocation(self,*args,**kwargs):
        # Auth has already committed cancellation intent; next tick projects it.
        self.wake_event.set()
    def _cancel_engine(self,job):
        try:
            if job['engine_run_id']:
                tasks.cancel_task(execution_workspace(self.store,job),job['engine_run_id'])
            elif job['engine_request_id']:reconcile_mapping(self.store,job)
        except Exception:
            # Persisted intent is retried; a locked engine cannot block tree exit.
            import logging
            logging.getLogger(__name__).exception('engine cancellation deferred for job %s',job['id'])
    def _send_cancel_intent(self,job):
        if job['kind']!='analysis':return True # worker observes the durable service flag
        workspace=execution_workspace(self.store,job)
        status=reconcile_mapping(self.store,job) if job['engine_request_id'] else None
        if not status:
            return job['status'] not in ('running','preparing','stopping')
        if status['status'] in ('completed','partial') or status.get('cancel_requested'):return True
        outcome=tasks.cancel_task(workspace,status['run_id'])
        return bool(outcome and (outcome.get('cancel_requested') or outcome.get('status') in ('completed','partial')))
    def _arm_stop(self,item,job_id,*,diagnostic=None,immediate=False):
        """The OS stop must not wait behind catalog commits or engine cancellation."""
        if diagnostic:item.setdefault('resource_diagnostic',diagnostic)
        retry=item.get('stop_failed')
        if item.get('cancel_begin') is not None and (retry is None or not retry.is_set()):return
        failed=Event();item['stop_failed']=failed
        item.setdefault('cancel_begin',time.monotonic())
        owner=weakref.ref(item['tree'])
        grace=0 if immediate or retry is not None else self.limits['stop_grace_seconds']
        import logging
        logging.getLogger(__name__).warning('Task %s OS stop armed grace_seconds=%s diagnostic=%s',
            job_id,grace,diagnostic or {})
        def stop():
            tree=owner()
            if tree is None:return
            try:
                if tree.process.poll() is not None and (not hasattr(tree,'stopped') or tree.stopped()):return
                tree.terminate()
                if hasattr(tree,'stopped') and not tree.stopped():
                    raise RuntimeError('owned worker tree exit is not confirmed')
            except Exception:
                import logging
                logging.getLogger(__name__).exception('owned worker stop failed job=%s',job_id)
                failed.set()
        timer=Timer(grace,stop);timer.daemon=True
        item['stop_timer']=timer;timer.start()
    def _resource_diagnostic(self,item,sample,total_uss):
        """Evaluate the owned tree before any catalog or telemetry operation."""
        delivery=item.get('delivery_policy') or {}
        time_used=(max(0,time.time()-delivery['accepted_at']) if delivery else sample['elapsed_seconds'])
        timed_out=(not item.get('summary_unbounded') and not sample.get('_defer_wall_timeout') and
            (time.time()>=delivery['deadline'] if delivery else
            self.limits['task_timeout_seconds'] is not None and time_used>self.limits['task_timeout_seconds']))
        # Memory budgets gate admission; observed USS must not cancel work that
        # is already running. Keep samples for telemetry and queue headroom.
        if self.process_limit>0 and sample['process_count']>self.process_limit:
            return dict(resource_limit_kind='process_count',resource_limit_value=self.process_limit,
                        resource_observed_value=sample['process_count'])
        if timed_out:
            return dict(resource_limit_kind='wall_time',time_budget_seconds=self.limits['task_timeout_seconds'],
                        time_observed_seconds=time_used)
        if sample['cpu_seconds']>self.limits.get('task_cpu_seconds',float('inf')):
            return dict(resource_limit_kind='cpu_time',resource_limit_value=self.limits['task_cpu_seconds'],
                        resource_observed_value=sample['cpu_seconds'])
        if sample.get('disk_free_bytes',float('inf'))<self.limits.get('min_free_disk_bytes',0):
            return dict(resource_limit_kind='disk_free',resource_limit_value=self.limits['min_free_disk_bytes'],
                        resource_observed_value=sample['disk_free_bytes'])
        output_limit=self.limits.get('max_output_bytes')
        if output_limit is not None and item.get('output_bytes',0)>output_limit:
            return dict(resource_limit_kind='output_size',resource_limit_value=output_limit,
                        resource_observed_value=item['output_bytes'])
        return {}
    def _release_summary_capacity(self,job_id,item):
        """Return admission grants, retaining the owned tree and frozen allocation."""
        if not item.get('summary_unbounded') or item.get('kind')!='analysis':return
        workers=item.get('workers',0)
        item['workers']=0
        if workers:
            import logging
            logging.getLogger(__name__).info(
                'stage=summary_capacity_release job=%s attempt=%s workers=%s',
                job_id,item.get('attempt'),workers)

    def _release_tree_capacity(self,item):
        token=item.pop('compute_token',None)
        if token is not None:self.compute_pool.retire(token)

    def _poll(self):
        # Confirm and return all exited owners' grants before unrelated progress
        # reads, telemetry writes or terminal-state commits.
        stopped={job_id:_tree_stopped(item['tree']) for job_id,item in self.active.items()}
        for job_id,item in self.active.items():
            if stopped[job_id]:
                self._release_tree_capacity(item)
        samples={job_id:item['tree'].sample() for job_id,item in self.active.items()}
        total_uss=sum(sample['uss_bytes'] for sample in samples.values())
        budget=self.limits['max_tree_rss_bytes']
        if (self.observed_memory>=budget)!=(total_uss>=budget):
            logging.getLogger(__name__).warning(
                'stage=analysis_memory_admission status=%s uss_bytes=%d budget_bytes=%d active=%d',
                'blocked' if total_uss>=budget else 'resumed',total_uss,budget,len(samples))
        self.observed_memory=total_uss
        # Charge only the part of startup not already in the live sample.
        self.starting_bytes=sum(max(0,ANALYSIS_START_BYTES-sample['uss_bytes'])
            for key,sample in samples.items() if self.active[key]['kind']=='analysis' and not stopped[key])
        self.memory_sample_complete=all(sample.get('memory_sample_complete',True) for sample in samples.values())
        total_rss=sum(sample['rss_bytes'] for sample in samples.values())
        # Arm every over-budget owner first. Failure/slow IO for one job must
        # not leave the other owned workers without their OS stop deadline.
        for job_id,item in list(self.active.items()):
            diagnostic=self._resource_diagnostic(item,dict(samples[job_id],_defer_wall_timeout=True),total_uss)
            if diagnostic:self._arm_stop(item,job_id,diagnostic=diagnostic)
        for job_id,item in list(self.active.items()):
            # The worker publishes this attempt-scoped transition before agent
            # work starts. Read it before arming a wall stop, without catalog IO.
            if not item.get('summary_unbounded') and item.get('attempt') is not None:
                from .job_progress import read_progress
                telemetry=read_progress(self.store.root,job_id,item['attempt'])
                summary=telemetry.get('execution_progress') or {}
                if not isinstance(summary,dict):summary={}
                if telemetry.get('phase')=='summarizing' or summary.get('summary_unbounded'):
                    item['summary_unbounded']=True
            self._release_summary_capacity(job_id,item)
            diagnostic=self._resource_diagnostic(item,samples[job_id],total_uss)
            if diagnostic:self._arm_stop(item,job_id,diagnostic=diagnostic)
        if samples:
            free_disk=shutil.disk_usage(self.store.root).free
            for job_id,item in list(self.active.items()):
                samples[job_id]['disk_free_bytes']=free_disk
                diagnostic=self._resource_diagnostic(item,samples[job_id],total_uss)
                if diagnostic:self._arm_stop(item,job_id,diagnostic=diagnostic)
        for job_id,item in list(self.active.items()):
            tree=item['tree']
            with self.store.db() as db:job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
            owner_attempt=item.get('attempt',job['attempt'] if job else None)
            if job is None or job['attempt']!=owner_attempt:
                # This tree remains ours, but no longer owns the row. Stop only
                # that registered tree; never project its exit onto a new owner.
                if not stopped[job_id]:
                    self._arm_stop(item,job_id,immediate=True)
                    continue
                if item.get('stop_timer'):item['stop_timer'].cancel()
                self._release_tree_capacity(item)
                self.progress_sampler.discard((job_id,owner_attempt))
                tree.close();self.output_sampler.discard((job_id,owner_attempt))
                del self.active[job_id];continue
            sample=samples[job_id];sample['global_tree_uss_bytes']=total_uss
            sample['global_tree_rss_bytes']=total_rss
            sample['memory_budget_bytes']=self.limits['max_tree_rss_bytes']
            output_limit=self.limits.get('max_output_bytes')
            if output_limit is not None:
                workspace=execution_workspace(self.store,job)
                run=job['engine_run_id']
                from .worker import execution_run
                roots=[workspace/run,execution_run(self.store,job)] if run else []
                if run:
                    from ..runtime_storage import artifact_directories
                    from .report_snapshots import snapshot_roots
                    execution=roots[1]
                    roots.extend(root/job_id for root in snapshot_roots(self.store,job['project_id'],self.store.runtime_storage()))
                    for name in ('completed-frames','native-unit-checkpoints','native-planning-results','case-inputs'):
                        for path in artifact_directories(execution,name):
                            if not any(root==path or root in path.parents for root in roots):roots.append(path)
                    roots=list(dict.fromkeys(roots))
                observed=self.output_sampler.sample((job_id,job['attempt']),roots)
                if observed is not None:item['output_bytes']=observed
                sample['output_sample_complete']=observed is not None
            sample['output_bytes']=item.get('output_bytes',0)
            from .job_progress import ProgressWriter,with_progress,read_progress
            job=with_progress(self.store.root,job)
            telemetry=item.setdefault('progress_writer',ProgressWriter(self.store.root,job_id,job['attempt'],'monitor'))
            projection=json.loads(job['projection'] or '{}');phase=projection.get('phase',job['kind'])
            item['delivery_policy']=projection.get('delivery_policy')
            diagnostic=item.get('resource_diagnostic') or self._resource_diagnostic(item,dict(sample,_defer_wall_timeout=True),total_uss)
            if diagnostic:self._arm_stop(item,job_id,diagnostic=diagnostic)
            progress_values={}
            if job['kind']=='analysis' and job['engine_run_id'] and job['status'] not in TERMINAL and phase!='publication':
                progress=self.progress_sampler.sample((job_id,job['attempt']),
                    (job,))
                if progress:
                    progress_values['execution_progress']=progress
                    if progress.get('summary_unbounded'):item['summary_unbounded']=True
            if phase=='summarizing':item['summary_unbounded']=True
            self._release_summary_capacity(job_id,item)
            if not diagnostic:
                diagnostic=self._resource_diagnostic(item,sample,total_uss)
                if diagnostic:self._arm_stop(item,job_id,diagnostic=diagnostic)
            stages=item.setdefault('stage_resources',projection.get('stage_resources',{}))
            stage=stages.setdefault(phase,dict(peak_rss_bytes=0,sampled_seconds=0,cpu_seconds=0))
            stage['peak_rss_bytes']=max(stage['peak_rss_bytes'],sample['rss_bytes'])
            stage['peak_uss_bytes']=max(stage.get('peak_uss_bytes',0),sample['uss_bytes'])
            stage['memory_metric']='uss'
            stage['sampled_seconds']+=max(0,sample['elapsed_seconds']-item.get('last_elapsed',0))
            stage['cpu_seconds']+=max(0,sample['cpu_seconds']-item.get('last_cpu',0))
            item['last_elapsed']=sample['elapsed_seconds'];item['last_cpu']=sample['cpu_seconds']
            telemetry(phase,resources=sample,stage_resources=stages,**progress_values)
            exceeded=bool(diagnostic)
            with self.store.db() as db:permitted=authorized(db,job)
            if diagnostic:telemetry(phase,**diagnostic)
            if job['status'] not in TERMINAL and (exceeded or job['cancel_requested'] or not permitted):
                self._arm_stop(item,job_id)
                if not job['cancel_requested'] or job['status'] not in ('stopping','cancelled'):
                    with self.store.db(write=True) as db:
                        current=db.execute('SELECT projection FROM jobs WHERE id=? AND attempt=?',(job_id,job['attempt'])).fetchone()
                        if current:
                            projection=json.loads(current[0] or '{}');projection.update(diagnostic)
                            db.execute('UPDATE jobs SET projection=? WHERE id=? AND attempt=?',(encode(projection),job_id,job['attempt']))
                        current=request_cancel(db,job_id,expected_attempt=job['attempt'],stop_running=True,
                            error_code='resource_limit' if exceeded else None)
                        if current is None or current['status'] in TERMINAL:continue
                    logging.getLogger(__name__).warning(
                        'task_stop job_id=%s attempt=%s run_id=%s reason=%s diagnostic=%s',
                        job_id,job['attempt'],job['engine_run_id'],
                        'resource_limit' if exceeded else 'authorization_lost' if not permitted else 'cancel_requested',
                        diagnostic)
            code=tree.process.poll()
            if code is not None:
                if not stopped[job_id]:
                    confirmed=_tree_stopped(tree)
                    if not confirmed:
                        if confirmed is False:self._arm_stop(item,job_id,immediate=True)
                        continue
                self._release_tree_capacity(item)
                telemetry.flush()
                progress=read_progress(self.store.root,job_id,job['attempt'])
                with self.store.db(write=True) as db:
                    record_process_exit(db,job_id,job['attempt'],code,progress)
                self.output_sampler.discard((job_id,job['attempt']))
                self.progress_sampler.discard((job_id,job['attempt']))
                if item.get('stop_timer'):item['stop_timer'].cancel()
                tree.close();del self.active[job_id]

    def _queue(self,kind):
        if not self.memory_sample_complete:return []
        capacity=self.limits['prepare_workers'] if kind=='prepare' else self.limits['workers']
        with self.store.db() as db:
            rows=db.execute("SELECT * FROM jobs WHERE kind=? AND status IN ('accepted','queued','ready') ORDER BY created,id",(kind,)).fetchall()
            if kind=='analysis':
                keys={(row['id'],row['attempt'],row['control_revision']) for row in rows}
                for key in self.mapping_sampler.last.keys()-keys:self.mapping_sampler.discard(key)
            if not rows:return []
            unresolved=db.execute("SELECT * FROM jobs WHERE status='recovery_required' AND pid IS NOT NULL").fetchall()
        live=[row for row in unresolved if process_alive(row['pid'],row['start_identity'])]
        max_tasks=self.limits['max_tasks']
        if kind=='analysis' and max_tasks is not None:
            running_ids={key for key,item in self.active.items() if item['kind']=='analysis'}
            running_ids.update(row['id'] for row in live if row['kind']=='analysis')
            if len(running_ids)>=max_tasks:return []
        preparation_keys={}
        occupied_preparation=set()
        if kind=='prepare':
            running_ids={row['id'] for row in live if row['kind']=='prepare'} | {
                key for key,item in self.active.items() if item['kind']=='prepare'}
            if len(running_ids)>=capacity:return []
            if self.observed_memory>=self.limits['max_tree_rss_bytes']:return []
            from .preparation_admission import resources
            queued_ids={job['id'] for job in rows}
            with self.store.db() as db:
                roots={row['id']:row['path'] for row in db.execute('SELECT id,path FROM import_roots')}
                running_rows=[db.execute('SELECT * FROM jobs WHERE id=?',(key,)).fetchone()
                              for key in running_ids if key not in queued_ids]
                for row in rows+running_rows:
                    if row is None:continue
                    data=db.execute('SELECT request FROM datasets WHERE id=?',(row['dataset_id'],)).fetchone()
                    try:frozen=json.loads(data['request']) if data else {}
                    except (TypeError,ValueError):frozen={}
                    keys=resources(row['dataset_id'],frozen,roots)
                    preparation_keys[row['id']]=keys
                    if row['id'] in running_ids:occupied_preparation.update(keys)
        if kind=='prepare':
            reserved=sum(allocated_workers(row,capacity) for row in live if row['kind']=='prepare')
            used=sum(item['workers'] for item in self.active.values() if item['kind']=='prepare')
            if reserved+used>=capacity:return []
        if kind=='analysis' and self.observed_memory>=self.limits['max_tree_rss_bytes']:return []
        eligible=[];queued_preparation=set()
        for job in rows:
            if job['id'] in self.active:continue
            with self.store.db() as db:permitted=authorized(db,job)
            if job['cancel_requested'] or not permitted:
                with self.store.db(write=True) as db:
                    reject_queued(db,job['id'],job['attempt'],'cancelled')
                continue
            if job['scheduled_at'] is not None and job['scheduled_at']>time.time():continue
            if job['pid'] and process_alive(job['pid'],job['start_identity']):continue
            if kind=='prepare' and (occupied_preparation|queued_preparation).intersection(preparation_keys.get(job['id'],())):continue
            try:request=validate_request(job)
            except WorkbenchError as exc:
                with self.store.db(write=True) as db:
                    reject_queued(db,job['id'],job['attempt'],'failed',exc.code)
                continue
            from .version_lifecycle import job_input_dataset_ids,version_datasets
            with self.store.db() as db:
                try:version_ids=version_datasets(db,job['kind'],request,job['dataset_id'])
                except WorkbenchError as exc:
                    version_ids=None
                occupied=False
                if version_ids:
                    version_id_set=set(version_ids)
                    for running in db.execute("SELECT * FROM jobs WHERE status IN ('running','preparing','stopping','recovery_required')"):
                        if running['id']!=job['id'] and not version_id_set.isdisjoint(
                                job_input_dataset_ids(running['kind'],json.loads(running['request']),running['dataset_id'])):
                            occupied=True
                            break
            if version_ids is None:
                with self.store.db(write=True) as db:reject_queued(db,job['id'],job['attempt'],'failed','version_data_cleaned')
                continue
            if version_ids and occupied:continue
            if job['kind']=='analysis':
                with self.store.db() as db:
                    datasets=[db.execute('SELECT status,request FROM datasets WHERE id=? AND project_id=?',(value,job['project_id'])).fetchone()
                              for value in request['dataset_ids']]
                from .version_registration import is_deferred_version
                eager=[row for row in datasets if row and (not is_deferred_version(json.loads(row['request'])) or
                       json.loads(row['request']).get('version_auxiliary_prepare'))]
                if any(not row for row in datasets) or any(row['status'] in ('failed','cancelled') for row in eager):
                    with self.store.db(write=True) as db:reject_queued(db,job['id'],job['attempt'],'failed','dataset_unavailable')
                    continue
                if any(row['status']!='ready' for row in eager):continue
                # Only an earlier attempt can have submitted an engine request.
                status=None
                if job['attempt'] or job['engine_run_id'] or job['explicit_resume']:
                    key=(job['id'],job['attempt'],job['control_revision'])
                    observed=self.mapping_sampler.sample(key,(job,))
                    if observed is None:continue
                    status=observed[0]
                if status and status.get('lease_active'):continue
                if status and status['status'] not in ('queued','completed') and not job['explicit_resume']:
                    with self.store.db(write=True) as db:reject_queued(db,job['id'],job['attempt'],'recovery_required')
                    self.mapping_sampler.discard(key)
                    continue
            eligible.append(job)
            if kind=='prepare':queued_preparation.update(preparation_keys.get(job['id'],()))
        return eligible
    def _fair(self,rows):
        projects=list(dict.fromkeys(row['project_id'] for row in rows))
        if self.last_project in projects:
            offset=projects.index(self.last_project)+1;projects=projects[offset:]+projects[:offset]
        project=projects[0];members=[row for row in rows if row['project_id']==project]
        users=list(dict.fromkeys(row['creator'] for row in members));last=self.last_user.get(project)
        if last in users:
            offset=users.index(last)+1;users=users[offset:]+users[:offset]
        job=next(row for row in members if row['creator']==users[0])
        self.last_project=project;self.last_user[project]=job['creator'];return job
    def _launch(self,job,workers=None):
        self.mapping_sampler.discard((job['id'],job['attempt'],job['control_revision']))
        workers=workers if workers is not None else allocated_workers(job,self.limits['workers'])
        queue_projection={}
        release=None
        if self.release_root:
            from .online_release import worker_release,launch
            try:
                release=worker_release(self.release_root,json.loads(job['projection'] or '{}'))
            except ValueError:
                logging.getLogger(__name__).exception('Cannot recover worker for job %s',job['id'])
                with self.store.db(write=True) as db:
                    reject_queued(db,job['id'],job['attempt'],'recovery_required','worker_release_missing')
                return
            queue_projection['worker_release']=release.name
        storage=self.store.runtime_storage()
        frozen_storage=json.loads(job['projection'] or '{}').get('runtime_storage')
        queue_projection['runtime_storage']=(frozen_storage if job['attempt'] and frozen_storage is not None else
            dict(storage,control=str(self.store.root),
                 unit_prepare_workers=min(workers,self.limits.get('unit_prepare_workers',16))))
        if job['kind']=='analysis':
            if self.compute_pool:queue_projection['shared_compute']=True
            from .version_source_lifecycle import owns_versions
            version=owns_versions(self.store,validate_request(job))
            # Local prefetch width only. Actual slots are borrowed per transfer.
            queue_projection['allocated_download_workers']=self.limits['download_workers'] if version else 0
            queue_projection['shared_downloads']=version
            queue_projection['input_limits']={key:self.limits[key] for key in ('max_project_bytes','max_upload_bytes','max_files')}
            budget=self.limits['task_timeout_seconds']
            queue_projection['delivery_policy']=None
            if budget is not None:
                from ..vnext.delivery_control import report_reserve_seconds
                accepted=job['updated'] if job['explicit_resume'] else job['created']
                queue_projection['delivery_policy']=dict(deadline=accepted+budget,accepted_at=accepted,
                    reserve_seconds=report_reserve_seconds(budget))
        token=identity('gate')
        compute_owner=self.compute_pool is not None and job['kind']=='analysis'
        if compute_owner:self.compute_pool.register(token,(job['created'],job['id']))
        attempt=None
        try:
            with self.store.db(write=True) as db:
                admission=dict(directory=str(self.store.root/'parse-admission'),
                    slots=self.limits['max_parse_workers'],memory_bytes=self.limits['max_tree_rss_bytes'],
                    root_pid=os.getpid())
                attempt=begin_attempt(db,job['id'],job['attempt'],authorized=authorized,workers=workers,parse_admission=admission)
                if attempt is not None:
                    row=db.execute('SELECT projection FROM jobs WHERE id=? AND attempt=?',(job['id'],attempt)).fetchone()
                    projection=json.loads(row['projection'] or '{}')
                    projection.update(queue_projection)
                    db.execute('UPDATE jobs SET projection=? WHERE id=? AND attempt=?',(encode(projection),job['id'],attempt))
            if attempt is None:
                if compute_owner:self.compute_pool.retire(token)
                return
            log=self.store.root/'logs';log.mkdir(exist_ok=True)
            command=worker_command(self.store,job['id'],attempt,token)
            options={}
            if release:
                command[0],options['env']=launch(release)
            tree=ProcessTree(command,**options,
                             log_path=log/(job['id']+'-'+str(attempt)+'.log'),memory_bytes=self.limits['max_tree_rss_bytes'],
                             process_limit=self.process_limit)
            with self.store.db(write=True) as db:
                if not bind_process(db,job['id'],attempt,tree.pid,tree.identity,authorized=authorized):
                    raise RuntimeError('worker launch cancelled or superseded before gate')
            workers=workers if workers is not None else allocated_workers(job,self.limits['workers'])
            with self.guard:
                if self.stop_event.is_set():raise RuntimeError('dispatcher stopped before worker launch')
                self.active[job['id']]=dict(tree=tree,project=job['project_id'],user=job['creator'],kind=job['kind'],workers=0 if compute_owner else workers,attempt=attempt,
                                           delivery_policy=queue_projection.get('delivery_policy'))
                options={}
                if compute_owner:
                    self.active[job['id']]['compute_token']=token
                    options['compute_pool']=(self.compute_pool.address,self.compute_pool.capacity)
                if self.summary_model is not None:options['summary_model']=self.summary_model
                tree.release(token,**options)
        except Exception:
            if 'tree' in locals():tree.terminate();tree.close();self.active.pop(job['id'],None)
            if compute_owner:self.compute_pool.retire(token)
            if attempt is not None:
                with self.store.db(write=True) as db:
                    record_launch_failure(db,job['id'],attempt)
            raise
    def tick(self):
        # Only dispatcher turns serialize here. Control/OS-stop callbacks use
        # guard and never queue behind filesystem work or database admission.
        with self.tick_guard:
            if not self.started:return
            self.gap_collection.kick()
            self._poll()
            parallel_bytes=None
            if self.active:
                parallel_bytes=min(available_memory(parallel=True),
                    max(0,self.limits['max_tree_rss_bytes']-self.observed_memory))
            if not self.stop_event.is_set():self.result_cleanup.tick()
            self.cancel_sampler.sample('cancel',())
            if self.stop_event.is_set():return
            prepare_capacity=self.limits['prepare_workers']
            while True:
                rows=self._queue('prepare')
                if not rows:break
                if parallel_bytes==0:break
                with self.store.db() as db:
                    recovery=db.execute("SELECT * FROM jobs WHERE kind='prepare' AND status='recovery_required' AND pid IS NOT NULL").fetchall()
                reserved=sum(allocated_workers(row,prepare_capacity) for row in recovery
                             if process_alive(row['pid'],row['start_identity']))
                used=sum(item['workers'] for item in self.active.values() if item['kind']=='prepare')
                free=prepare_capacity-reserved-used
                if free<=0:break
                chosen=self._fair(rows)
                demand=preparation_demand(self.store,chosen,prepare_capacity)
                if self._launch(chosen,min(demand,free,max(1,free//len(rows)))) is False:break

            capacity=self.limits['workers']
            if self.compute_pool:
                with self.store.db() as db:
                    recovery=db.execute("SELECT * FROM jobs WHERE kind='analysis' AND status='recovery_required' AND pid IS NOT NULL").fetchall()
                live=[row for row in recovery if process_alive(row['pid'],row['start_identity'])]
                # A surviving version worker can still hold its entire previous
                # width. Older workers without a recorded width reserve all IO.
                downloads=sum(json.loads(row['projection'] or '{}').get(
                    'allocated_download_workers',self.limits['download_workers']) for row in live)
                self.compute_pool.update_unowned(sum(unowned_workers(row,capacity) for row in live),downloads,
                    parallel_bytes=parallel_bytes)
            # Refresh process memory on the next turn before starting another
            # analysis process. Running processes do not reserve compute here.
            rows=self._queue('analysis')
            waiting=bool(rows and parallel_bytes is not None and
                         parallel_bytes < self.starting_bytes+ANALYSIS_START_BYTES)
            if waiting!=self.memory_waiting:
                logging.getLogger(__name__).warning(
                    'stage=analysis_start_memory status=%s parallel_bytes=%s starting_bytes=%d '
                    'worker_bytes=%d uss_bytes=%d', 'blocked' if waiting else 'released',
                    parallel_bytes,self.starting_bytes,ANALYSIS_START_BYTES,self.observed_memory)
                self.memory_waiting=waiting
            if waiting:return
            if rows:
                chosen=rows[0]
                workers=worker_demand(self.store,chosen,json.loads(chosen['request']),capacity)
                self._launch(chosen,workers if chosen['engine_run_id'] else min(workers,64))
    def stop(self):
        self.stop_event.set()
        self.wake_event.set()
        for job_id,item in list(self.active.items()):self._arm_stop(item,job_id)
        if self.thread and self.thread is not __import__('threading').current_thread():self.thread.join(timeout=5)
        # Snapshot ownership briefly; database/engine waits are outside guard.
        with self.guard:owners=list(self.active.items())
        for job_id,item in owners:
            with self.store.db(write=True) as db:
                job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
                if job['status'] in TERMINAL:continue
                request_cancel(db,job_id,expected_attempt=job['attempt'],stop_running=True)
            logging.getLogger(__name__).warning('task_stop job_id=%s attempt=%s run_id=%s reason=scheduler_shutdown',
                                                job_id,job['attempt'],job['engine_run_id'])
            self._cancel_engine(job)
            item['cancel_begin']=time.monotonic()
        deadline=time.monotonic()+self.limits['stop_grace_seconds']
        while self.active and time.monotonic()<deadline:self.tick();time.sleep(.1)
        with self.tick_guard:
            for item in self.active.values():item['tree'].terminate()
            self._poll();self.result_cleanup.close();self.output_sampler.close();self.progress_sampler.close();self.gap_collection.close()
            self.cancel_sampler.close();self.mapping_sampler.close()
            if self.compute_pool:self.compute_pool.close()
            self.lock.close();self.started=False
