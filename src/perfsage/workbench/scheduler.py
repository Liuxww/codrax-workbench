"""One persistent dispatcher, with engine-owned execution and service projections."""
import json
import os
import shutil
from threading import Event,Thread,RLock,Lock,Timer
import weakref
import time
from .contracts import runtime_limits,WorkbenchError
from .storage import encode,identity
from .processes import DispatcherLock,ProcessTree,worker_command,process_alive
from .worker import authorized,execution_workspace,reconcile_mapping,save_projection,validate_request,optional_input_summary
from ..vnext import tasks
from .worker_capacity import allocated_workers,worker_demand,preparation_demand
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


class Scheduler:
    def __init__(self,store,limits=None,*,summary_model=None):
        self.store=store;self.limits=runtime_limits(limits);self.active={}
        self.summary_model=summary_model
        self.lock=DispatcherLock(store.root/'scheduler.lock');self.stop_event=Event();self.thread=None
        self.wake_event=Event()
        self.guard=RLock();self.started=False;self.last_project=None;self.last_user={}
        self.tick_guard=Lock()
        self.observed_memory=0
        self.memory_sample_complete=True
        self.last_analysis_lane=None
        from .output_sampler import OutputSizeSampler
        self.output_sampler=OutputSizeSampler(self.limits['workers'],lambda roots:_output_size(roots))
        # Parser workers do not bound Agent/tool subprocesses. Only an explicit
        # operator limit restricts the owned tree; zero retains lifecycle ownership.
        self.process_limit=self.limits.get('max_task_processes',0)
        from .result_cleanup import ResultCleanup
        self.result_cleanup=ResultCleanup(store)
        from .job_intents import ControlIntentDelivery
        self.control_intents=ControlIntentDelivery(store.db,self._send_cancel_intent)
        from .evolution_collection import GapCollectionPump
        self.gap_collection=GapCollectionPump(store)
    def start(self,background=True):
        with self.guard:
            if self.started:return self
            self.stop_event.clear()
            self.wake_event.clear()
            self.lock.acquire()
            try:
                self._recover()
                from .version_lifecycle import mark_unmarked
                mark_unmarked(self.store)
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
                    summary=optional_input_summary(self.store,request)
                    save_projection(self.store,job['id'],job['attempt'],'analysis',**summary)
                    state='partial' if summary.get('input_error_count') else status['status']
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
    def _arm_stop(self,item,job_id,*,diagnostic=None):
        """The OS stop must not wait behind catalog commits or engine cancellation."""
        if diagnostic:item.setdefault('resource_diagnostic',diagnostic)
        if item.get('cancel_begin') is not None:return
        item['cancel_begin']=time.monotonic();owner=weakref.ref(item['tree'])
        import logging
        logging.getLogger(__name__).warning('Task %s OS stop armed grace_seconds=%s diagnostic=%s',
            job_id,self.limits['stop_grace_seconds'],diagnostic or {})
        def stop():
            tree=owner()
            if tree is None:return
            try:
                if tree.process.poll() is not None and (not hasattr(tree,'stopped') or tree.stopped()):return
                tree.terminate()
            except Exception:
                import logging
                logging.getLogger(__name__).exception('owned worker stop failed job=%s',job_id)
        timer=Timer(self.limits['stop_grace_seconds'],stop);timer.daemon=True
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
        workers=item.get('workers',0);downloads=item.get('download_workers',0)
        item['workers']=0;item['download_workers']=0
        if workers or downloads:
            import logging
            logging.getLogger(__name__).info(
                'stage=summary_capacity_release job=%s attempt=%s workers=%s download_workers=%s',
                job_id,item.get('attempt'),workers,downloads)

    def _poll(self):
        samples={job_id:item['tree'].sample() for job_id,item in self.active.items()}
        total_uss=sum(sample['uss_bytes'] for sample in samples.values())
        self.observed_memory=total_uss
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
                tree.terminate()
                if hasattr(tree,'stopped') and not tree.stopped():
                    raise RuntimeError('superseded worker tree exit is not confirmed')
                if item.get('stop_timer'):item['stop_timer'].cancel()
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
                roots=[workspace/run,execution_run(self.store,job),self.store.project_dir(job['project_id'])/'summary-reports'/job_id] if run else []
                if run:
                    from ..runtime_storage import artifact_directory
                    execution=roots[1]
                    for name in ('completed-frames','native-unit-checkpoints','native-planning-results','case-inputs'):
                        path=artifact_directory(execution,name)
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
                from ..vnext.tasks import task_progress
                try:progress=task_progress(execution_workspace(self.store,job),job['engine_run_id'])
                except Exception:
                    progress=None
                    if time.monotonic()-item.get('progress_warning_at',0)>=60:
                        import logging
                        logging.getLogger(__name__).warning('stage=job_progress status=read_deferred')
                        item['progress_warning_at']=time.monotonic()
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
                with self.store.db() as db:
                    current=db.execute('SELECT status,attempt FROM jobs WHERE id=?',(job_id,)).fetchone()
                if not current or current['attempt']!=job['attempt'] or current['status'] in TERMINAL:continue
                self._cancel_engine(job)
                if tree.process.poll() is None and time.monotonic()-item['cancel_begin']>=self.limits['stop_grace_seconds']:
                    tree.terminate()
            code=tree.process.poll()
            if code is not None:
                if hasattr(tree,'stopped') and not tree.stopped():
                    tree.terminate()
                    if not tree.stopped():raise RuntimeError('worker tree exit is not confirmed')
                telemetry.flush()
                progress=read_progress(self.store.root,job_id,job['attempt'])
                with self.store.db(write=True) as db:
                    record_process_exit(db,job_id,job['attempt'],code,progress)
                self.output_sampler.discard((job_id,job['attempt']))
                if item.get('stop_timer'):item['stop_timer'].cancel()
                tree.close();del self.active[job_id]
    def _free_download_workers(self,live=None):
        capacity=self.limits['download_workers']
        if live is None:
            with self.store.db() as db:
                rows=db.execute("SELECT * FROM jobs WHERE status='recovery_required' AND pid IS NOT NULL").fetchall()
            live=[row for row in rows if process_alive(row['pid'],row['start_identity'])]
        # An unadopted older owner has no independent IO grant. Reserve the
        # whole dimension until that process exits; never oversubscribe it.
        reserved=sum(json.loads(row['projection'] or '{}').get('allocated_download_workers',capacity)
                     for row in live if row['kind']=='analysis')
        used=sum(item.get('download_workers',0) for item in self.active.values() if item['kind']=='analysis')
        return max(0,capacity-reserved-used)

    def _queue(self,kind):
        if not self.memory_sample_complete:return []
        capacity=self.limits['prepare_workers'] if kind=='prepare' else self.limits['workers']
        with self.store.db() as db:
            rows=db.execute("SELECT * FROM jobs WHERE kind=? AND status IN ('accepted','queued','ready') ORDER BY created,id",(kind,)).fetchall()
            unresolved=db.execute("SELECT * FROM jobs WHERE status='recovery_required' AND pid IS NOT NULL").fetchall()
        live=[row for row in unresolved if process_alive(row['pid'],row['start_identity'])]
        download_free=self._free_download_workers(live) if kind=='analysis' else 0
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
        reserved=sum(allocated_workers(row,capacity) for row in live if row['kind']==kind)
        free=capacity-reserved-sum(item.get('workers',0) for item in self.active.values() if item['kind']==kind)
        if free<=0:return []
        if kind=='analysis' and self.observed_memory>=self.limits['max_tree_rss_bytes']:return []
        eligible=[];queued_preparation=set()
        for job in rows:
            with self.store.db() as db:permitted=authorized(db,job)
            if job['cancel_requested'] or not permitted:
                with self.store.db(write=True) as db:
                    rejected=reject_queued(db,job['id'],job['attempt'],'cancelled')
                if rejected:self._cancel_engine(job)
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
                if job['engine_run_id'] and allocated_workers(job,self.limits['workers'])>free:continue
                with self.store.db() as db:
                    datasets=[db.execute('SELECT status,request FROM datasets WHERE id=? AND project_id=?',(value,job['project_id'])).fetchone()
                              for value in request['dataset_ids']]
                from .version_registration import is_deferred_version
                eager=[row for row in datasets if row and (not is_deferred_version(json.loads(row['request'])) or
                       json.loads(row['request']).get('version_auxiliary_prepare'))]
                if download_free<1 and any(row and json.loads(row['request']).get('version_groups') for row in datasets):
                    continue
                if any(not row for row in datasets) or any(row['status'] in ('failed','cancelled') for row in eager):
                    with self.store.db(write=True) as db:reject_queued(db,job['id'],job['attempt'],'failed','dataset_unavailable')
                    continue
                if any(row['status']!='ready' for row in eager):continue
                status=reconcile_mapping(self.store,job)
                if status and status.get('lease_active'):continue
                if status and status['status'] not in ('queued','completed') and not job['explicit_resume']:
                    with self.store.db(write=True) as db:reject_queued(db,job['id'],job['attempt'],'recovery_required')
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
        workers=workers if workers is not None else allocated_workers(job,self.limits['workers'])
        queue_projection={};download_workers=0
        storage=self.store.runtime_storage()
        frozen_storage=json.loads(job['projection'] or '{}').get('runtime_storage')
        queue_projection['runtime_storage']=(frozen_storage if job['attempt'] and frozen_storage is not None else
            dict(storage,control=str(self.store.root),
                 unit_prepare_workers=min(workers,self.limits.get('unit_prepare_workers',16))))
        if job['kind']=='analysis':
            from .version_source_lifecycle import owns_versions
            if owns_versions(self.store,validate_request(job)):
                free=self._free_download_workers()
                if not free:return False
                share=max(1,self.limits['download_workers']*workers//self.limits['workers'])
                download_workers=min(free,share)
            queue_projection['allocated_download_workers']=download_workers
            from .analysis_queues import classify
            lane,count=classify(self.store,validate_request(job),self.limits['workers'])
            queue_projection.update(analysis_queue=lane,analysis_trace_count=count,analysis_queue_threshold=2*self.limits['workers'])
            queue_projection['input_limits']={key:self.limits[key] for key in ('max_project_bytes','max_upload_bytes','max_files')}
            budget=self.limits['task_timeout_seconds']
            queue_projection['delivery_policy']=None
            if budget is not None:
                from ..vnext.delivery_control import report_reserve_seconds
                accepted=job['updated'] if job['explicit_resume'] else job['created']
                queue_projection['delivery_policy']=dict(deadline=accepted+budget,accepted_at=accepted,
                    reserve_seconds=report_reserve_seconds(budget))
        token=identity('gate')
        with self.store.db(write=True) as db:
            admission=dict(directory=str(self.store.root/'parse-admission'),
                slots=self.limits['max_parse_workers'],memory_bytes=self.limits['max_tree_rss_bytes'],
                root_pid=os.getpid())
            attempt=begin_attempt(db,job['id'],job['attempt'],authorized=authorized,workers=workers,parse_admission=admission)
            if attempt is None:return
            if queue_projection:
                row=db.execute('SELECT projection FROM jobs WHERE id=? AND attempt=?',(job['id'],attempt)).fetchone()
                if row:
                    projection=json.loads(row['projection'] or '{}')
                    projection.update(queue_projection)
                    db.execute('UPDATE jobs SET projection=? WHERE id=? AND attempt=?',(encode(projection),job['id'],attempt))
        log=self.store.root/'logs';log.mkdir(exist_ok=True)
        try:
            tree=ProcessTree(worker_command(self.store,job['id'],attempt,token),
                             log_path=log/(job['id']+'-'+str(attempt)+'.log'),memory_bytes=self.limits['max_tree_rss_bytes'],
                             process_limit=self.process_limit)
            with self.store.db(write=True) as db:
                if not bind_process(db,job['id'],attempt,tree.pid,tree.identity,authorized=authorized):
                    raise RuntimeError('worker launch cancelled or superseded before gate')
            workers=workers if workers is not None else allocated_workers(job,self.limits['workers'])
            with self.guard:
                if self.stop_event.is_set():raise RuntimeError('dispatcher stopped before worker launch')
                self.active[job['id']]=dict(tree=tree,project=job['project_id'],user=job['creator'],kind=job['kind'],workers=workers,attempt=attempt,
                                           download_workers=download_workers,
                                           delivery_policy=queue_projection.get('delivery_policy'))
                if self.summary_model is None:tree.release(token)
                else:tree.release(token,summary_model=self.summary_model)
        except Exception:
            if 'tree' in locals():tree.terminate();tree.close();self.active.pop(job['id'],None)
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
            if not self.stop_event.is_set():self.result_cleanup.tick()
            self.control_intents.deliver_cancellations()
            if self.stop_event.is_set():return
            for kind,capacity in (('prepare',self.limits['prepare_workers']),('analysis',self.limits['workers'])):
                while sum(item['kind']==kind and item.get('workers',0)>0 for item in self.active.values())<capacity:
                    rows=self._queue(kind)
                    if not rows:break
                    with self.store.db() as db:
                        recovery=db.execute("SELECT * FROM jobs WHERE status='recovery_required' AND pid IS NOT NULL").fetchall()
                    reserved=sum(allocated_workers(row,capacity) for row in recovery
                                 if row['kind']==kind and process_alive(row['pid'],row['start_identity']))
                    free=capacity-reserved-sum(item.get('workers',0) for item in self.active.values() if item['kind']==kind)
                    if free<=0:break
                    lane=None
                    if kind=='analysis':
                        from .analysis_queues import classify,available
                        used={'bulk':0,'small':0}
                        for item in self.active.values():
                            if item['kind']=='analysis':used[item.get('analysis_lane','bulk')]+=item['workers']
                        # Unknown recovery owners reserve this kind's budget above;
                        # classify them conservatively without changing frozen grants.
                        used['bulk']+=reserved
                        grouped={'small':[],'bulk':[]};classified={}
                        for row in rows:
                            queue,count=classify(self.store,validate_request(row),self.limits['workers'])
                            classified[row['id']]=(queue,count)
                            room=min(free,available(queue,self.limits['workers'],used))
                            if row['engine_run_id']:
                                # A frozen resumed engine may exceed the new lane
                                # quota. Preserve its grant, but require free capacity.
                                room=free
                            need=allocated_workers(row,self.limits['workers']) if row['engine_run_id'] else 1
                            if room>=need:grouped[queue].append(row)
                        order=['small','bulk']
                        if self.limits['workers']==1 and self.last_analysis_lane=='small':order.reverse()
                        lane=next((key for key in order if grouped[key]),None)
                        if lane is None:break
                        chosen=self._fair(grouped[lane]);_,trace_count=classified[chosen['id']]
                        share=min(free,available(lane,self.limits['workers'],used))
                    else:
                        chosen=self._fair(rows)
                        share=max(1,free//len(rows))
                    demand=(preparation_demand(self.store,chosen,capacity) if kind=='prepare' else
                            worker_demand(self.store,chosen,validate_request(chosen),self.limits['workers']))
                    # Preparation includes slow directory/metadata IO. Share
                    # its capacity across independent paths; analysis uses
                    # the remaining capacity of its logical queue.
                    allocation=demand if chosen['engine_run_id'] else min(demand,free,share)
                    if self._launch(chosen,allocation) is False:break
                    if lane and chosen['id'] in self.active:
                        self.active[chosen['id']]['analysis_lane']=lane
                        self.last_analysis_lane=lane
                        import logging
                        logging.getLogger(__name__).info('stage=analysis_admission job=%s queue=%s trace_count=%s threshold=%s allocated_workers=%s',
                            chosen['id'],lane,trace_count,2*self.limits['workers'],allocation)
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
            self._cancel_engine(job)
            item['cancel_begin']=time.monotonic()
        deadline=time.monotonic()+self.limits['stop_grace_seconds']
        while self.active and time.monotonic()<deadline:self.tick();time.sleep(.1)
        with self.tick_guard:
            for item in self.active.values():item['tree'].terminate()
            self._poll();self.result_cleanup.close();self.output_sampler.close();self.gap_collection.close();self.lock.close();self.started=False
