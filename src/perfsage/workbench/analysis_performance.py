"""Small control-plane aggregates; never reopen reports, Trace or progress trees."""
import time


_EXECUTION_SECONDS=('(SELECT SUM(a2.finished-a2.started) FROM attempts a2 '
    'WHERE a2.job_id=a.job_id AND a2.finished IS NOT NULL AND a2.finished>=a2.started)')


def snapshot(store,now=None):
    now=time.time() if now is None else now
    with store.db() as db:
        states={row['status']:row['count'] for row in db.execute(
            "SELECT status,COUNT(*) AS count FROM jobs WHERE kind='analysis' GROUP BY status")}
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
    complete=completed.get('count',0)
    return dict(scope='console_analysis_jobs',checked_at=now,window_seconds=3600,
        running=sum(states.get(key,0) for key in ('running','preparing','stopping')),
        waiting=sum(states.get(key,0) for key in ('accepted','queued','ready')),
        completed=complete,failed=rows.get('failed',{}).get('count',0),
        cancelled=rows.get('cancelled',{}).get('count',0),jobs_per_hour=complete,
        average_execution_seconds=average,last_completed_execution=dict(last) if last is not None else None,
        trace_per_hour=None)
