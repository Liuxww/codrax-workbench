"""Read exact-frame saved evidence and hand off one frame for Codrax investigation."""
import json

from .artifacts import _project
from .contracts import WorkbenchError
from .frame_issue_replay import has_replay_history
from .report_query_session import ReportQuerySession


def observation(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 256:
        raise WorkbenchError('invalid_frame_observation')
    return value


def read_evidence(store, job, actor, authorize, identity, runnable_threshold_ns=None):
    filters = {'observation_id':identity}
    if runnable_threshold_ns is not None:
        filters['replay_threshold_ns'] = runnable_threshold_ns
    session = ReportQuerySession(store, authorize, job['id'])
    try:
        report = session.read(job['id'], '读取指定帧的已保存证据', filters=filters)
    finally:
        session.close()
    observations = report.get('observations') or ()
    if report.get('status') != 'ready' or len(observations) != 1 or observations[0]['observation_id'] != identity:
        raise WorkbenchError('frame_observation_not_found', 404, '已发布报告中没有找到该帧的唯一保存记录。')
    with store.db() as db:
        saved = db.execute(
            "SELECT replay.id,replay.receipt,replay.result,asset.project_id FROM frame_issue_replays replay "
            "JOIN assets asset ON asset.id=json_extract(replay.result,'$.asset_id') AND asset.available=1 "
            "WHERE replay.job_id=? AND replay.owner=? AND replay.observation_id=? "
            "AND replay.report_sha256=? ORDER BY replay.rowid DESC LIMIT 10",
            (job['id'], actor['id'], identity, report['sha256'])).fetchall() if has_replay_history(db) else ()
    replays = []
    for row in saved:
        authorize(row['project_id'],'raw_trace.read')
        replays.append(dict(id=row['id'], receipt=json.loads(row['receipt']), result=json.loads(row['result'])))
    return _project(dict(job_id=job['id'], observation_id=identity, report_sha256=report['sha256'],
                        frame=observations[0], saved_evidence=report.get('excerpts', []), specialty_replays=replays,
                        **({'runnable_selection':report.get('replay_selection')} if runnable_threshold_ns is not None else {})))
