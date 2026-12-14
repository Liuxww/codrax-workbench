"""The current jobs-table authority: short, fenced control-plane transitions."""
import json
import time

from .storage import encode,identity


TERMINAL=frozenset(('completed','partial','failed','cancelled'))


def record_engine_mapping(db,job_id,attempt,run_id,*,now=None):
    """A service projection belongs to one current attempt, never its successor."""
    row=db.execute('SELECT attempt,status,explicit_resume FROM jobs WHERE id=?',(job_id,)).fetchone()
    if (not row or row['attempt']!=attempt or row['status'] in TERMINAL or
            row['status']=='queued' and row['explicit_resume']):return False
    db.execute('UPDATE jobs SET engine_run_id=?,updated=? WHERE id=? AND attempt=?',
        (run_id,time.time() if now is None else now,job_id,attempt))
    return True


def begin_attempt(db,job_id,expected_attempt,*,authorized,workers,parse_admission,now=None):
    row=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
    timestamp=time.time() if now is None else now
    if (not row or row['attempt']!=expected_attempt or row['cancel_requested'] or not authorized(db,row)
            or row['status'] not in ('accepted','queued','ready')
            or (row['scheduled_at'] is not None and row['scheduled_at']>timestamp)):
        return None
    projection=json.loads(row['projection'] or '{}')
    # Failure context belongs to its attempt. Keep frozen inputs, allocations,
    # saved statistics and artifact registrations when a new owner starts.
    for key in ('execution_progress','downloaded_files','total_files','prepared_files','prepare_total',
                'analysis_error_code','analysis_coverage','goal_outcome','resource_limit_kind',
                'resource_limit_value','resource_observed_value','memory_metric',
                'memory_budget_bytes','memory_observed_bytes','time_budget_seconds','time_observed_seconds'):
        projection.pop(key,None)
    projection['phase']='launch'
    if workers is not None:projection['allocated_workers']=workers
    projection['parse_admission']=parse_admission
    attempt=row['attempt']+1
    db.execute('UPDATE jobs SET projection=?,status=?,attempt=?,updated=?,error_code=NULL WHERE id=? AND attempt=?',
        (encode(projection),'preparing' if row['kind']=='prepare' else 'running',attempt,timestamp,job_id,expected_attempt))
    db.execute('INSERT INTO attempts(id,job_id,number,status,started,phase) VALUES(?,?,?,?,?,?)',
        (identity('attempt'),job_id,attempt,'running',timestamp,'launch'))
    from .job_intents import claim_start
    claim_start(db,job_id,row['control_revision'])
    return attempt


def bind_process(db,job_id,attempt,pid,start_identity,*,authorized):
    row=db.execute('SELECT * FROM jobs WHERE id=? AND attempt=?',(job_id,attempt)).fetchone()
    if not row or row['status'] not in ('running','preparing') or row['cancel_requested'] or not authorized(db,row):
        return False
    db.execute('UPDATE jobs SET pid=?,start_identity=? WHERE id=? AND attempt=?',(pid,start_identity,job_id,attempt))
    db.execute('UPDATE attempts SET pid=?,start_identity=? WHERE job_id=? AND number=?',(pid,start_identity,job_id,attempt))
    return True


def record_process_exit(db,job_id,attempt,code,progress,*,now=None):
    row=db.execute('SELECT * FROM jobs WHERE id=? AND attempt=?',(job_id,attempt)).fetchone()
    if row is None:return False
    timestamp=time.time() if now is None else now
    projection=json.loads(row['projection'] or '{}');projection.update(progress)
    state=row['status'] if row['status'] in TERMINAL else 'cancelled' if row['cancel_requested'] else 'recovery_required'
    db.execute('UPDATE jobs SET projection=?,status=?,updated=? WHERE id=? AND attempt=?',
        (encode(projection),state,row['updated'] if row['status'] in TERMINAL else timestamp,job_id,attempt))
    attempt_state=state if state in TERMINAL else 'worker_lost'
    db.execute('UPDATE attempts SET status=?,finished=COALESCE(finished,?),reason=COALESCE(reason,?) '
        'WHERE job_id=? AND number=?',(attempt_state,timestamp,'exit_'+str(code),job_id,attempt))
    if progress.get('phase'):
        db.execute('UPDATE attempts SET phase=? WHERE job_id=? AND number=?',(progress['phase'],job_id,attempt))
    return True


def record_launch_failure(db,job_id,attempt,*,now=None):
    row=db.execute('SELECT * FROM jobs WHERE id=? AND attempt=?',(job_id,attempt)).fetchone()
    if row is None or row['status'] in TERMINAL:return False
    timestamp=time.time() if now is None else now
    state='cancelled' if row['cancel_requested'] else 'recovery_required'
    db.execute('UPDATE jobs SET status=?,error_code=?,updated=? WHERE id=? AND attempt=?',
        (state,'worker_launch_failed',timestamp,job_id,attempt))
    db.execute('UPDATE attempts SET status=?,finished=COALESCE(finished,?),reason=? WHERE job_id=? AND number=?',
        ('cancelled' if state=='cancelled' else 'failed',timestamp,'worker_launch_failed',job_id,attempt))
    return True


def reject_queued(db,job_id,attempt,status,error_code=None,*,now=None):
    if status not in ('failed','cancelled','recovery_required'):raise ValueError('invalid queue rejection')
    row=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
    if not row or row['attempt']!=attempt or row['status'] not in ('accepted','queued','ready'):return False
    if status=='cancelled':request_cancel(db,job_id,expected_attempt=attempt,now=now)
    db.execute('UPDATE jobs SET status=?,cancel_requested=CASE WHEN ?=? THEN 1 ELSE cancel_requested END,'
        'error_code=?,updated=? WHERE id=? AND attempt=?',
        (status,status,'cancelled',error_code,time.time() if now is None else now,job_id,attempt))
    return True


def recover_attempt(db,job_id,attempt,status,progress,*,owner_alive,now=None):
    if status not in ('cancelled','recovery_required'):raise ValueError('invalid recovery outcome')
    row=db.execute('SELECT * FROM jobs WHERE id=? AND attempt=?',(job_id,attempt)).fetchone()
    if not row or row['status'] in TERMINAL or (row['status']=='queued' and row['explicit_resume']):return False
    timestamp=time.time() if now is None else now
    projection=json.loads(row['projection'] or '{}');projection.update(progress)
    db.execute('UPDATE jobs SET status=?,updated=?,projection=? WHERE id=? AND attempt=?',
        (status,timestamp,encode(projection),job_id,attempt))
    if not owner_alive:
        db.execute("UPDATE attempts SET status='worker_lost',finished=?,reason='service_restart' "
            'WHERE job_id=? AND number=? AND finished IS NULL',(timestamp,job_id,attempt))
    return True


def request_resume(db,job_id,attempt,expected_status,resume_actor,*,now=None,compatible_engine_run_id=None,allow_incomplete_summary=False,resume_stage=None):
    from ..vnext.summary_publication import PUBLISHED_FRAME_RESUME
    if resume_stage not in (None,'version_summary_only',PUBLISHED_FRAME_RESUME):raise ValueError('unknown summary resume stage')
    row=db.execute('SELECT * FROM jobs WHERE id=? AND attempt=?',(job_id,attempt)).fetchone()
    published=(row and resume_stage==PUBLISHED_FRAME_RESUME and row['kind']=='analysis'
               and compatible_engine_run_id and row['engine_run_id']==compatible_engine_run_id)
    if (not row or row['status']!=expected_status or not (row['status'] in ('failed','cancelled','recovery_required')
                or row['kind']=='analysis' and allow_incomplete_summary is True and (
                    row['status']=='completed' or row['status']=='partial' and json.loads(row['projection'] or '{}').get('goal_outcome'))
                or published and row['status'] in ('completed','partial'))
            or resume_stage==PUBLISHED_FRAME_RESUME and not published
            or (row['error_code']=='analysis_engine_changed' and
                (not compatible_engine_run_id or row['engine_run_id']!=compatible_engine_run_id))):
        return None
    projection=json.loads(row['projection'] or '{}');projection['resume_actor']=resume_actor
    if resume_stage is not None:projection['resume_stage']=resume_stage
    db.execute("UPDATE jobs SET status='queued',cancel_requested=0,explicit_resume=1,control_revision=control_revision+1,projection=?,updated=? "
        'WHERE id=? AND attempt=?',(encode(projection),time.time() if now is None else now,job_id,attempt))
    from .job_intents import enqueue
    enqueue(db,job_id,row['control_revision']+1,'start')
    return dict(db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone())


def prepare_recovery_publication(db,job_id,attempt,*,authorized):
    row=db.execute('SELECT * FROM jobs WHERE id=? AND attempt=?',(job_id,attempt)).fetchone()
    if not row or row['status'] in TERMINAL or row['cancel_requested'] or not authorized(db,row):return False
    if row['status']=='queued' and row['explicit_resume']:return False
    db.execute("UPDATE jobs SET status='running' WHERE id=? AND attempt=?",(job_id,attempt))
    return True


def request_cancel(db,job_id,*,expected_attempt=None,stop_running=False,error_code=None,now=None):
    row=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
    if row is None:return None
    if expected_attempt is not None and row['attempt']!=expected_attempt:return None
    if row['status'] in TERMINAL:return dict(row)
    state=('stopping' if stop_running and row['status'] in ('running','preparing','stopping') else row['status'])
    revision=row['control_revision']+(0 if row['cancel_requested'] else 1)
    db.execute('UPDATE jobs SET cancel_requested=1,control_revision=?,status=?,error_code=COALESCE(error_code,?),updated=? '
        'WHERE id=? AND attempt=?',(revision,state,error_code,time.time() if now is None else now,job_id,row['attempt']))
    from .job_intents import enqueue
    enqueue(db,job_id,revision,'cancel')
    return dict(db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone())


def record_worker_outcome(db,job_id,attempt,status,progress,*,authorized,error_code=None,now=None):
    row=db.execute('SELECT * FROM jobs WHERE id=? AND attempt=?',(job_id,attempt)).fetchone()
    if row is None:return False
    # A late worker cannot overwrite a published terminal state or the queued
    # handoff to a replacement attempt. Replays do not change finish timestamps.
    if row['status'] in TERMINAL:return row['status']==status
    if row['status']=='queued' and row['explicit_resume']:return False
    if row['cancel_requested'] or not authorized(db,row):status='cancelled'
    elif status not in TERMINAL:
        status='recovery_required';error_code=error_code or 'worker_lost'
    projection=json.loads(row['projection'] or '{}');projection.update(progress)
    timestamp=time.time() if now is None else now
    db.execute('UPDATE jobs SET projection=?,status=?,error_code=?,explicit_resume=0,updated=? '
        'WHERE id=? AND attempt=?',(encode(projection),status,error_code,timestamp,job_id,attempt))
    attempt_status='worker_lost' if status=='recovery_required' else status
    db.execute('UPDATE attempts SET status=?,finished=COALESCE(finished,?),reason=COALESCE(reason,?) '
        'WHERE job_id=? AND number=?',(attempt_status,timestamp,error_code,job_id,attempt))
    if progress.get('phase'):
        db.execute('UPDATE attempts SET phase=? WHERE job_id=? AND number=?',(progress['phase'],job_id,attempt))
    return True
