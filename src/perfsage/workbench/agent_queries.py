"""Read-only dialogue projections over existing workbench query contracts."""
from .identifiers import JOB_ID
import re

from .contracts import WorkbenchError
MAX_REPORT_BYTES = 64 * 1024 * 1024


def resources(store, authorize, selected_job_id, message, attachment_ids=(), include_trace_files=False, *, report_only=False):
    from .assistant_actions import resource_context
    context = resource_context(store, selected_job_id, list(attachment_ids), message,
                               **({'report_only':True} if report_only else {}))
    context.pop('accounts', None)
    checked=set()
    def authorized(project,capability):
        scope=(project,capability)
        if scope not in checked:
            authorize(project,capability)
            checked.add(scope)
    with store.db() as db:
        for item in context['jobs']:
            row = db.execute('SELECT project_id FROM jobs WHERE id=?', (item['id'],)).fetchone()
            authorized(row['project_id'], 'report.read')
        for item in context['datasets']:
            row = db.execute('SELECT project_id FROM datasets WHERE id=?', (item['id'],)).fetchone()
            authorized(row['project_id'], 'read')
            if include_trace_files:
                authorized(row['project_id'], 'raw_trace.read')
                files=db.execute("SELECT id,name,size FROM assets WHERE dataset_id=? AND available=1 AND kind='trace' ORDER BY id LIMIT 6",(item['id'],)).fetchall()
                item['trace_files']=[dict(asset_id=file['id'],name=file['name'],size=file['size']) for file in files[:5]]
                item['trace_files_truncated']=len(files)>5
    return context


def read_report(store, authorize, job_id, question):
    if not re.fullmatch(JOB_ID, job_id) or not 1 <= len(question) <= 2048:
        raise WorkbenchError('invalid_agent_query')
    with store.db() as db:
        row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
        if not row:
            raise WorkbenchError('not_found', 404)
        job = dict(row)
        artifact = db.execute("SELECT * FROM artifacts WHERE job_id=? AND name='report.html'", (job_id,)).fetchone()
    authorize(job['project_id'], 'report.read')
    if artifact and artifact['state'] == 'published':
        from .artifacts import _controlled
        path = _controlled(store, job['project_id'], artifact['path'])
        # Reuse the existing verified report reader within a small foreground IO budget.
        if path.is_file() and path.stat().st_size > MAX_REPORT_BYTES:
            return dict(status='budget_exceeded', job_id=job_id,
                        message='报告超过本轮64MiB读取预算，请在报告页面查看；未重新解析Trace。')
    from .report_answers import report_context
    return report_context(store, job, question, max_read_bytes=MAX_REPORT_BYTES)
