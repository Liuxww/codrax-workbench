"""One persistent dispatcher, with engine-owned execution and service projections."""
import json
import os
import shutil
from threading import Event,Thread,RLock
import time
from .contracts import runtime_limits,WorkbenchError
from .storage import encode,identity
from .processes import DispatcherLock,ProcessTree,worker_command,process_alive
from .worker import authorized,execution_workspace,reconcile_mapping,save_projection,validate_request,optional_input_summary
from ..vnext import tasks
from .worker_capacity import allocated_workers,worker_demand,preparation_demand


TERMINAL={'completed','partial','failed','cancelled'}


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
    def __init__(self,store,limits=None):
        self.store=store;self.limits=runtime_limits(limits);self.active={}
        self.lock=DispatcherLock(store.root/'scheduler.lock');self.stop_event=Event();self.thread=None
        self.wake_event=Event()
        self.guard=RLock();self.started=False;self.last_project=None;self.last_user={}
        self.observed_memory=0
        from .output_sampler import OutputSizeSampler
        self.output_sampler=OutputSizeSampler(self.limits['workers'],lambda roots:_output_size(roots))
        self.process_limit=self.limits.get('max_task_processes',
            self.limits['workers']+self.limits['max_parse_workers']+6)
        from .result_cleanup import ResultCleanup
        self.result_cleanup=ResultCleanup(store)
    def start(self,background=True):
        with self.guard:
            if self.started:return self
            self.stop_event.clear()
            self.wake_event.clear()
            self.lock.acquire()
            try:self._recover()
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
                    from .artifacts import publish_job
                    # Recovery of a confirmed result is a dispatcher action,
                    # fenced by the existing attempt and cancellation intent.
                    with self.store.db(write=True) as db:
                        db.execute("UPDATE jobs SET status='running' WHERE id=? AND attempt=? AND cancel_requested=0",
                                   (job['id'],job['attempt']))
                    publish_job(self.store,job['id'],status,attempt=job['attempt'])
                    summary=optional_input_summary(self.store,validate_request(job))
                    save_projection(self.store,job['id'],job['attempt'],'analysis',**summary)
                    state='partial' if summary.get('input_error_count') else status['status']
                else:state='cancelled'
            elif job['cancel_requested']:state='cancelled'
            elif job['status'] in ('running','preparing','stopping'):state='recovery_required'
            else:continue
            from .job_progress import read_progress
            progress=read_progress(self.store.root,job['id'],job['attempt'])
            with self.store.db(write=True) as db:
                current=db.execute('SELECT projection FROM jobs WHERE id=? AND attempt=?',(job['id'],job['attempt'])).fetchone()
                if not current:continue
                projection=json.loads(current[0] or '{}');projection.update(progress)
                db.execute('UPDATE jobs SET status=?,updated=?,projection=? WHERE id=? AND attempt=?',(state,time.time(),encode(projection),job['id'],job['attempt']))
                if not alive:
                    db.execute("UPDATE attempts SET status='worker_lost',finished=?,reason='service_restart' "
                               "WHERE job_id=? AND finished IS NULL",(time.time(),job['id']))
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
    def _poll(self):
        samples={job_id:item['tree'].sample() for job_id,item in self.active.items()}
        total_uss=sum(sample['uss_bytes'] for sample in samples.values())
        self.observed_memory=total_uss
        total_rss=sum(sample['rss_bytes'] for sample in samples.values())
        for job_id,item in list(self.active.items()):
            tree=item['tree']
            with self.store.db() as db:job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
            sample=samples[job_id];sample['global_tree_uss_bytes']=total_uss
            sample['global_tree_rss_bytes']=total_rss
            sample['memory_budget_bytes']=self.limits['max_tree_rss_bytes']
            sample['disk_free_bytes']=shutil.disk_usage(self.store.root).free
            output_limit=self.limits.get('max_output_bytes')
            if output_limit is not None:
                workspace=execution_workspace(self.store,job)
                run=job['engine_run_id']
                roots=[workspace/run,workspace/'e'/run] if run else []
                observed=self.output_sampler.sample((job_id,job['attempt']),roots)
                if observed is not None:item['output_bytes']=observed
                sample['output_sample_complete']=observed is not None
            sample['output_bytes']=item.get('output_bytes',0)
            from .job_progress import ProgressWriter,with_progress,read_progress
            job=with_progress(self.store.root,job)
            telemetry=item.setdefault('progress_writer',ProgressWriter(self.store.root,job_id,job['attempt'],'monitor'))
            projection=json.loads(job['projection'] or '{}');phase=projection.get('phase',job['kind'])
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
            stages=item.setdefault('stage_resources',projection.get('stage_resources',{}))
            stage=stages.setdefault(phase,dict(peak_rss_bytes=0,sampled_seconds=0,cpu_seconds=0))
            stage['peak_rss_bytes']=max(stage['peak_rss_bytes'],sample['rss_bytes'])
            stage['peak_uss_bytes']=max(stage.get('peak_uss_bytes',0),sample['uss_bytes'])
            stage['memory_metric']='uss'
            stage['sampled_seconds']+=max(0,sample['elapsed_seconds']-item.get('last_elapsed',0))
            stage['cpu_seconds']+=max(0,sample['cpu_seconds']-item.get('last_cpu',0))
            item['last_elapsed']=sample['elapsed_seconds'];item['last_cpu']=sample['cpu_seconds']
            telemetry(phase,resources=sample,stage_resources=stages,**progress_values)
            process_exceeded=self.process_limit>0 and sample['process_count']>self.process_limit
            exceeded=(process_exceeded or total_uss>self.limits['max_tree_rss_bytes'] or
                      (self.limits['task_timeout_seconds'] is not None and
                       sample['elapsed_seconds']>self.limits['task_timeout_seconds']) or
                      sample['cpu_seconds']>self.limits.get('task_cpu_seconds',float('inf')) or
                      sample['disk_free_bytes']<self.limits.get('min_free_disk_bytes',0) or
                      (output_limit is not None and sample['output_bytes']>output_limit))
            diagnostic={}
            if total_uss>self.limits['max_tree_rss_bytes']:
                diagnostic=dict(resource_limit_kind='memory',
                                memory_budget_bytes=self.limits['max_tree_rss_bytes'],memory_observed_bytes=total_uss,memory_metric='uss')
            elif process_exceeded:
                diagnostic=dict(resource_limit_kind='process_count',
                                resource_limit_value=self.process_limit,resource_observed_value=sample['process_count'])
            elif self.limits['task_timeout_seconds'] is not None and sample['elapsed_seconds']>self.limits['task_timeout_seconds']:
                diagnostic=dict(resource_limit_kind='wall_time',
                                time_budget_seconds=self.limits['task_timeout_seconds'],time_observed_seconds=sample['elapsed_seconds'])
            elif sample['cpu_seconds']>self.limits.get('task_cpu_seconds',float('inf')):
                diagnostic=dict(resource_limit_kind='cpu_time',
                                resource_limit_value=self.limits['task_cpu_seconds'],resource_observed_value=sample['cpu_seconds'])
            elif sample['disk_free_bytes']<self.limits.get('min_free_disk_bytes',0):
                diagnostic=dict(resource_limit_kind='disk_free',
                                resource_limit_value=self.limits['min_free_disk_bytes'],resource_observed_value=sample['disk_free_bytes'])
            elif output_limit is not None and sample['output_bytes']>output_limit:
                diagnostic=dict(resource_limit_kind='output_size',
                                resource_limit_value=output_limit,resource_observed_value=sample['output_bytes'])
            with self.store.db() as db:permitted=authorized(db,job)
            if diagnostic:telemetry(phase,**diagnostic)
            if job['status'] not in TERMINAL and (exceeded or job['cancel_requested'] or not permitted):
                if not job['cancel_requested'] or job['status'] not in ('stopping','cancelled'):
                    with self.store.db(write=True) as db:
                        current=db.execute('SELECT projection FROM jobs WHERE id=? AND attempt=?',(job_id,job['attempt'])).fetchone()
                        if current:
                            projection=json.loads(current[0] or '{}');projection.update(diagnostic)
                            db.execute('UPDATE jobs SET projection=? WHERE id=? AND attempt=?',(encode(projection),job_id,job['attempt']))
                        db.execute("UPDATE jobs SET cancel_requested=1,status=CASE WHEN status IN ('running','preparing') "
                                   "THEN 'stopping' ELSE status END,error_code=COALESCE(error_code,?),updated=? WHERE id=?",
                                   ('resource_limit' if exceeded else None,time.time(),job_id))
                if item.get('cancel_begin') is None:
                    item['cancel_begin']=time.monotonic()
                    import logging
                    logging.getLogger(__name__).warning('Task %s stopping: resource_limit=%s, cancel_requested=%s, authorized=%s; resources=%s',job_id,exceeded,bool(job['cancel_requested']),permitted,sample)
                self._cancel_engine(job)
                if tree.process.poll() is None and time.monotonic()-item['cancel_begin']>=self.limits['stop_grace_seconds']:
                    tree.terminate()
            code=tree.process.poll()
            if code is not None:
                telemetry.flush()
                progress=read_progress(self.store.root,job_id,job['attempt'])
                with self.store.db(write=True) as db:
                    current=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
                    projection=json.loads(current['projection'] or '{}');projection.update(progress)
                    db.execute('UPDATE jobs SET projection=? WHERE id=?',(encode(projection),job_id))
                    if current['status'] not in TERMINAL:
                        state='cancelled' if current['cancel_requested'] else 'recovery_required'
                        db.execute('UPDATE jobs SET status=?,updated=? WHERE id=?',(state,time.time(),job_id))
                    state='cancelled' if current['cancel_requested'] else current['status'] if current['status'] in TERMINAL else 'worker_lost'
                    db.execute('UPDATE attempts SET status=?,finished=COALESCE(finished,?),reason=COALESCE(reason,?) '
                               'WHERE job_id=? AND number=?',(state,time.time(),'exit_'+str(code),job_id,job['attempt']))
                    if progress.get('phase'):
                        db.execute('UPDATE attempts SET phase=? WHERE job_id=? AND number=?',(progress['phase'],job_id,job['attempt']))
                self.output_sampler.discard((job_id,job['attempt']))
                tree.close();del self.active[job_id]
    def _queue(self,kind):
        with self.store.db() as db:
            rows=db.execute("SELECT * FROM jobs WHERE kind=? AND status IN ('accepted','queued','ready') ORDER BY created,id",(kind,)).fetchall()
            unresolved=db.execute("SELECT * FROM jobs WHERE status='recovery_required' AND pid IS NOT NULL").fetchall()
        live=[row for row in unresolved if process_alive(row['pid'],row['start_identity'])]
        preparation_keys={}
        occupied_preparation=set()
        if kind=='prepare':
            running_ids={row['id'] for row in live if row['kind']=='prepare'} | {
                key for key,item in self.active.items() if item['kind']=='prepare'}
            if len(running_ids)>=self.limits['workers']:return []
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
        reserved=sum(allocated_workers(row,self.limits['workers']) for row in live)
        free=self.limits['workers']-reserved-sum(item.get('workers',0) for item in self.active.values())
        if free<=0:return []
        if kind=='analysis' and self.observed_memory>=self.limits['max_tree_rss_bytes']:return []
        eligible=[];queued_preparation=set()
        for job in rows:
            with self.store.db() as db:permitted=authorized(db,job)
            if job['cancel_requested'] or not permitted:
                with self.store.db(write=True) as db:
                    db.execute("UPDATE jobs SET cancel_requested=1,status='cancelled',updated=? WHERE id=?",(time.time(),job['id']))
                self._cancel_engine(job);continue
            if job['scheduled_at'] is not None and job['scheduled_at']>time.time():continue
            if job['pid'] and process_alive(job['pid'],job['start_identity']):continue
            if kind=='prepare' and (occupied_preparation|queued_preparation).intersection(preparation_keys.get(job['id'],())):continue
            try:request=validate_request(job)
            except WorkbenchError as exc:
                with self.store.db(write=True) as db:
                    db.execute("UPDATE jobs SET status='failed',error_code=?,updated=? WHERE id=?",(exc.code,time.time(),job['id']))
                continue
            from .version_lifecycle import owner,version_datasets
            with self.store.db() as db:
                try:version_ids=version_datasets(db,job['kind'],request,job['dataset_id'])
                except WorkbenchError as exc:
                    version_ids=None
                current_version=owner(db) if version_ids else None
                occupied=False
                if version_ids:
                    for running in db.execute("SELECT * FROM jobs WHERE status IN ('running','preparing','stopping','recovery_required')"):
                        if running['id']!=job['id'] and set(version_ids).intersection(version_datasets(db,running['kind'],json.loads(running['request']),running['dataset_id'])):occupied=True
            if version_ids is None:
                with self.store.db(write=True) as db:db.execute("UPDATE jobs SET status='failed',error_code='version_data_cleaned' WHERE id=?",(job['id'],))
                continue
            if version_ids and (not current_version or occupied):continue
            if job['kind']=='analysis':
                if job['engine_run_id'] and allocated_workers(job,self.limits['workers'])>free:continue
                with self.store.db() as db:
                    datasets=[db.execute('SELECT status,request FROM datasets WHERE id=? AND project_id=?',(value,job['project_id'])).fetchone()
                              for value in request['dataset_ids']]
                from .version_registration import is_deferred_version
                eager=[row for row in datasets if row and (not is_deferred_version(json.loads(row['request'])) or
                       json.loads(row['request']).get('version_auxiliary_prepare'))]
                if any(not row for row in datasets) or any(row['status'] in ('failed','cancelled') for row in eager):
                    with self.store.db(write=True) as db:db.execute("UPDATE jobs SET status='failed',error_code='dataset_unavailable' WHERE id=?",(job['id'],))
                    continue
                if any(row['status']!='ready' for row in eager):continue
                status=reconcile_mapping(self.store,job)
                if status and status.get('lease_active'):continue
                if status and status['status'] not in ('queued','completed') and not job['explicit_resume']:
                    with self.store.db(write=True) as db:db.execute("UPDATE jobs SET status='recovery_required' WHERE id=?",(job['id'],))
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
        attempt=job['attempt']+1;token=identity('gate');now=time.time()
        with self.store.db(write=True) as db:
            current=db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone()
            if current['cancel_requested'] or not authorized(db,current):return
            if current['status'] not in ('accepted','queued','ready'):return
            if current['scheduled_at'] is not None and current['scheduled_at']>now:return
            projection=json.loads(current['projection'] or '{}')
            for key in ('execution_progress','downloaded_files','total_files','prepared_files','prepare_total'):projection.pop(key,None)
            projection['phase']='launch'
            if workers is not None:projection['allocated_workers']=workers
            projection['parse_admission']=dict(directory=str(self.store.root/'parse-admission'),
                slots=self.limits['max_parse_workers'],memory_bytes=self.limits['max_tree_rss_bytes'],
                root_pid=os.getpid())
            db.execute('UPDATE jobs SET projection=? WHERE id=?',(encode(projection),job['id']))
            db.execute('UPDATE jobs SET status=?,attempt=?,updated=? WHERE id=?',
                       ('preparing' if job['kind']=='prepare' else 'running',attempt,now,job['id']))
            db.execute('INSERT INTO attempts(id,job_id,number,status,started,phase) VALUES(?,?,?,?,?,?)',
                       (identity('attempt'),job['id'],attempt,'running',now,'launch'))
        log=self.store.root/'logs';log.mkdir(exist_ok=True)
        try:
            tree=ProcessTree(worker_command(self.store,job['id'],attempt,token),
                             log_path=log/(job['id']+'-'+str(attempt)+'.log'),memory_bytes=self.limits['max_tree_rss_bytes'],
                             process_limit=self.limits.get('max_task_processes',
                                 self.limits['workers']+self.limits['max_parse_workers']+6))
            with self.store.db(write=True) as db:
                db.execute('UPDATE jobs SET pid=?,start_identity=? WHERE id=? AND attempt=?',
                           (tree.pid,tree.identity,job['id'],attempt))
                db.execute('UPDATE attempts SET pid=?,start_identity=? WHERE job_id=? AND number=?',
                           (tree.pid,tree.identity,job['id'],attempt))
            workers=workers if workers is not None else allocated_workers(job,self.limits['workers'])
            self.active[job['id']]=dict(tree=tree,project=job['project_id'],user=job['creator'],kind=job['kind'],workers=workers)
            tree.release(token)
        except Exception:
            if 'tree' in locals():tree.terminate();tree.close();self.active.pop(job['id'],None)
            with self.store.db(write=True) as db:
                db.execute("UPDATE jobs SET status='recovery_required',error_code='worker_launch_failed' WHERE id=?",(job['id'],))
                db.execute("UPDATE attempts SET status='failed',finished=?,reason='worker_launch_failed' WHERE job_id=? AND number=?",(time.time(),job['id'],attempt))
            raise
    def tick(self):
        with self.guard:
            if not self.started:return
            self._poll()
            from .version_lifecycle import cleanup_finished
            cleanup_finished(self.store)
            if not self.stop_event.is_set():self.result_cleanup.tick()
            with self.store.db() as db:
                cancelled=db.execute("SELECT * FROM jobs WHERE cancel_requested=1 AND kind='analysis' AND engine_request_id IS NOT NULL").fetchall()
            for job in cancelled:
                status=tasks.lookup_task(execution_workspace(self.store,job),job['engine_request_id'])
                if status and not status.get('cancel_requested'):
                    reconcile_mapping(self.store,job)
            if self.stop_event.is_set():return
            for kind,capacity in (('prepare',self.limits['workers']),('analysis',self.limits['workers'])):
                while sum(item['kind']==kind for item in self.active.values())<capacity:
                    rows=self._queue(kind)
                    if not rows:break
                    chosen=self._fair(rows)
                    with self.store.db() as db:
                        recovery=db.execute("SELECT * FROM jobs WHERE status='recovery_required' AND pid IS NOT NULL").fetchall()
                    reserved=sum(allocated_workers(row,self.limits['workers']) for row in recovery if process_alive(row['pid'],row['start_identity']))
                    free=self.limits['workers']-reserved-sum(item.get('workers',0) for item in self.active.values())
                    if free<=0:break
                    demand=(preparation_demand(self.store,chosen,self.limits['workers']) if kind=='prepare' else
                            worker_demand(self.store,chosen,validate_request(chosen),self.limits['workers']))
                    # Preparation includes slow directory/metadata IO. Share
                    # its capacity across independent paths; ready analysis
                    # uses available compute capacity without a queue divisor.
                    share=max(1,free//len(rows)) if kind=='prepare' else free
                    allocation=demand if chosen['engine_run_id'] else min(demand,free,share)
                    self._launch(chosen,allocation)
    def stop(self):
        self.stop_event.set()
        self.wake_event.set()
        if self.thread and self.thread is not __import__('threading').current_thread():self.thread.join(timeout=5)
        with self.guard:
            # Shutdown is an interruption requiring explicit resume, not a rerun.
            for job_id,item in self.active.items():
                with self.store.db(write=True) as db:
                    job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
                    if job['status'] in TERMINAL:continue
                    db.execute("UPDATE jobs SET cancel_requested=1,status='stopping',updated=? WHERE id=?",(time.time(),job_id))
                self._cancel_engine(job)
                item['cancel_begin']=time.monotonic()
        deadline=time.monotonic()+self.limits['stop_grace_seconds']
        while self.active and time.monotonic()<deadline:self.tick();time.sleep(.1)
        with self.guard:
            for item in self.active.values():item['tree'].terminate()
            self._poll();self.result_cleanup.close();self.output_sampler.close();self.lock.close();self.started=False
