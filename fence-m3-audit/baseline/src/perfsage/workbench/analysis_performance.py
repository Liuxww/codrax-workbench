"""Small control-plane aggregates; never reopen reports, Trace or progress trees."""
import time


def snapshot(store,now=None):
    now=time.time() if now is None else now
    with store.db() as db:
        states={row['status']:row['count'] for row in db.execute(
            "SELECT status,COUNT(*) AS count FROM jobs WHERE kind='analysis' GROUP BY status")}
        measured=db.execute('SELECT j.status,COUNT(*) AS count,AVG((SELECT SUM(a2.finished-a2.started) FROM attempts a2 '
            'WHERE a2.job_id=j.id AND a2.finished IS NOT NULL AND a2.finished>=a2.started)) AS average_seconds '
            'FROM attempts a JOIN jobs j ON j.id=a.job_id AND j.attempt=a.number '
            "WHERE j.kind='analysis' AND j.status IN ('completed','partial','failed','cancelled') "
            'AND a.finished>? AND a.finished<=? GROUP BY j.status',(now-3600,now)).fetchall()
    rows={row['status']:dict(row) for row in measured}
    complete=rows.get('completed',{}).get('count',0)
    return dict(scope='console_analysis_jobs',checked_at=now,window_seconds=3600,
        running=sum(states.get(key,0) for key in ('running','preparing','stopping')),
        waiting=sum(states.get(key,0) for key in ('accepted','queued','ready')),
        completed=complete,partial=rows.get('partial',{}).get('count',0),failed=rows.get('failed',{}).get('count',0),
        cancelled=rows.get('cancelled',{}).get('count',0),jobs_per_hour=complete,
        average_execution_seconds=rows.get('completed',{}).get('average_seconds'),trace_per_hour=None)
