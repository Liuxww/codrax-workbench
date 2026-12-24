"""Small control-plane aggregates; never reopen reports, Trace or progress trees."""
import json
import time
from .job_progress import read_progress
from .agent_activity import read_model_calls


_EXECUTION_SECONDS=('(SELECT SUM(a2.finished-a2.started) FROM attempts a2 '
    'WHERE a2.job_id=a.job_id AND a2.finished IS NOT NULL AND a2.finished>=a2.started)')


def snapshot(store,now=None):
    now=time.time() if now is None else now
    with store.db() as db:
        waiting=db.execute("SELECT COUNT(*) FROM jobs WHERE kind='analysis' "
            "AND status IN ('accepted','queued','ready')").fetchone()[0]
        active=db.execute("SELECT id,status,attempt,projection,cancel_requested FROM jobs "
            "WHERE status IN ('running','preparing','stopping') AND kind='analysis' ORDER BY created,id").fetchall()
        measured=db.execute("SELECT CASE WHEN j.status='partial' THEN 'completed' ELSE j.status END AS outcome,"
            f'COUNT(*) AS count,AVG({_EXECUTION_SECONDS}) AS average_seconds '
            'FROM attempts a JOIN jobs j ON j.id=a.job_id AND j.attempt=a.number '
            "WHERE j.kind='analysis' AND j.status IN ('completed','partial','failed','cancelled') "
            'AND a.finished>? AND a.finished<=? GROUP BY outcome',(now-3600,now)).fetchall()
        rows={row['outcome']:dict(row) for row in measured}
        completed=rows.get('completed',{})
        average=completed.get('average_seconds')
        last=None
        if average is None:
            last=db.execute(f'SELECT a.finished AS finished_at,{_EXECUTION_SECONDS} AS execution_seconds '
                'FROM attempts a WHERE a.finished<=? AND a.finished>=a.started '
                'AND EXISTS (SELECT 1 FROM jobs j WHERE j.id=a.job_id AND j.attempt=a.number '
                "AND j.kind='analysis' AND j.status IN ('completed','partial')) "
                'ORDER BY a.finished DESC,a.job_id DESC LIMIT 1',(now,)).fetchone()
    # Read the two existing attempt snapshots outside the DB transaction. No request bodies.
    jobs=[]
    for job in active:
        projection=json.loads(job['projection'] or '{}')
        projection.update(read_progress(store.root,job['id'],job['attempt']))
        execution=projection.get('execution_progress') or {}
        resources=projection.get('resources') or {}
        jobs.append(dict(id=job['id'],status=job['status'],cancel_requested=bool(job['cancel_requested']),
            agent_calls=read_model_calls(store.root,job['id'],job['attempt']),
            display_name=projection.get('display_name'),phase=execution.get('stage') or projection.get('phase'),
            finished=execution.get('finished'),total=execution.get('total'),elapsed_seconds=resources.get('elapsed_seconds'),
            rss_bytes=resources.get('rss_bytes'),workers=projection.get('allocated_workers')))
    complete=completed.get('count',0)
    return dict(scope='console_analysis_jobs',checked_at=now,window_seconds=3600,
        running=len(jobs),active_jobs=jobs,
        waiting=waiting,
        completed=complete,failed=rows.get('failed',{}).get('count',0),
        cancelled=rows.get('cancelled',{}).get('count',0),jobs_per_hour=complete,
        average_execution_seconds=average,last_completed_execution=dict(last) if last is not None else None,
        trace_per_hour=None)
