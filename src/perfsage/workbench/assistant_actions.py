"""Small action catalog and server-owned resource context for the assistant."""
import re
from .contracts import WorkbenchError, TASK_KINDS, MODES

EXTRA_ACTIONS = ('datasets', 'profiles', 'roots', 'reports', 'download', 'evidence', 'resources',
                 'audit', 'accounts', 'password', 'account', 'logout', 'refresh', 'more_jobs',
                 'more_datasets', 'submit_analysis', 'import_directory', 'model_info', 'dataset_files',
                 'reset_account', 'disable_account', 'archive', 'load-results','import_version')
JOB_ACTIONS = ('job', 'cancel', 'resume', 'rerun', 'reports', 'download', 'evidence', 'archive', 'load-results')
PARAMETERS = {
    'analysis': ('dataset_ids', 'profile_id', 'analysis_kind', 'mode', 'history_ids', 'frame_platform','frame_platform_by_side','analysis_intensity'),
    'submit_analysis': ('dataset_ids', 'profile_id', 'analysis_kind', 'mode', 'history_ids', 'frame_platform','frame_platform_by_side','analysis_intensity'),
    'directory': ('root_id', 'relative_path', 'side'),
    'import_directory': ('root_id', 'relative_path', 'side', 'analysis_kind', 'mode', 'frame_platform'),
    'import_version': ('version_name','product_name','analysis_kind','mode','frame_platform'),
    'upload': ('side', 'kind'),
    'evidence': ('evidence_id',),
    'dataset_files': ('dataset_ids',),
    'reset_account': ('account_id',),
    'disable_account': ('account_id',),
}


def resource_context(store, selected_job_id=None, attachment_ids=None, message=''):
    """Bounded metadata only: no Trace, model configuration, credentials or paths."""
    if selected_job_id is not None and (not isinstance(selected_job_id, str) or not re.fullmatch(r'job-[a-f0-9]{32}', selected_job_id)):
        raise WorkbenchError('invalid_assistant_context')
    if attachment_ids is None:attachment_ids = []
    if not isinstance(attachment_ids, list) or len(attachment_ids) > 10 or any(not isinstance(x, str) for x in attachment_ids) or len(set(attachment_ids)) != len(attachment_ids):
        raise WorkbenchError('invalid_assistant_attachments')
    with store.db() as db:
        jobs = [dict(row) for row in db.execute('SELECT id,kind,status,created FROM jobs ORDER BY created DESC,id DESC LIMIT 20')]
        # Explicit task identities must resolve across history, not only the recent page.
        identities=set(re.findall(r'(?<![a-f0-9])(?:job-[a-f0-9]{32}|[a-f0-9]{8})(?![a-f0-9])',message))
        for identity in identities:
            historical=db.execute('SELECT id,kind,status,created FROM jobs WHERE id=? OR substr(id,-8)=? LIMIT 3',
                                  (identity,identity)).fetchall()
            jobs.extend(dict(row) for row in historical if not any(job['id']==row['id'] for job in jobs))
        if selected_job_id and not db.execute('SELECT 1 FROM jobs WHERE id=?', (selected_job_id,)).fetchone():
            raise WorkbenchError('not_found', 404)
        datasets = [dict(row) for row in db.execute('SELECT id,status FROM datasets ORDER BY created DESC,id DESC LIMIT 30')]
        for dataset in datasets:
            dataset['files'] = [row[0][:128] for row in db.execute('SELECT name FROM assets WHERE dataset_id=? ORDER BY id LIMIT 5', (dataset['id'],))]
        attachments = []
        for identity in attachment_ids:
            row = db.execute('SELECT id,status FROM datasets WHERE id=?', (identity,)).fetchone()
            if not row:raise WorkbenchError('invalid_assistant_attachments')
            item = dict(row)
            assets = db.execute('SELECT name,side,kind FROM assets WHERE dataset_id=? ORDER BY id LIMIT 5', (identity,)).fetchall()
            item['files'] = [x['name'][:128] for x in assets]
            item['side'] = assets[0]['side'] if assets else ''
            item['kind'] = assets[0]['kind'] if assets else ''
            attachments.append(item)
            if not any(x['id'] == identity for x in datasets):datasets.append(item)
        profiles = [dict(row) for row in db.execute('SELECT id,name FROM profiles ORDER BY id LIMIT 30')]
        from .shared_directories import require_allowed
        roots = []
        for row in db.execute('SELECT id,label FROM import_roots ORDER BY id'):
            try:require_allowed(db,row['id'])
            except WorkbenchError:continue
            roots.append(dict(row))
            if len(roots)==30:break
        accounts = [dict(row) for row in db.execute('SELECT id,username,enabled FROM users ORDER BY username LIMIT 30')]
    return dict(jobs=jobs, datasets=datasets, attachments=attachments, profiles=profiles, roots=roots,
                accounts=accounts,
                selected_job_id=selected_job_id, scope='recent_metadata_only',
                limits=dict(jobs=20, datasets=30, files_per_dataset=5, profiles=30, roots=30, accounts=30))


def resolve_job(job_id, message, context):
    """Only explicit identities or the explicitly referenced open task may resolve."""
    selected = (context or {}).get('selected_job_id')
    if selected and any(word in message for word in ('这个任务', '当前任务', '该任务', '当前打开', '这个报告')):
        if not job_id or job_id == selected:return selected
    if job_id and re.fullmatch(r'job-[a-f0-9]{32}', job_id) and job_id in message:return job_id
    matches = [row['id'] for row in (context or {}).get('jobs', [])
               if row['id'] in message or row['id'][-8:] in message]
    if len(matches) == 1 and (not job_id or job_id == matches[0]):return matches[0]
    if len(matches)>1:return ''
    if job_id:raise ValueError('job must be explicitly selected')
    return ''


def validate_parameters(action, value, message, context):
    if value is None:value = {}
    if not isinstance(value, dict) or set(value) - set(PARAMETERS.get(action, ())):
        raise ValueError('invalid action parameters')
    value = {key: item for key, item in value.items() if item is not None and item != ''
             and (item != [] or key == 'history_ids' and any(word in message for word in ('清除历史', '不使用历史', '不用历史')))}
    output = dict(value)
    if action=='import_version' and not value.get('version_name'):
        raise ValueError('explicit version is required')
    for key, items in (('dataset_ids', 'datasets'), ('history_ids', None)):
        if key not in value:continue
        ids = value[key]
        if not isinstance(ids, list) or len(ids) > 30 or len(set(x for x in ids if isinstance(x, str))) != len(ids):
            raise ValueError('invalid selected identities')
        attached = {row['id'] for row in (context or {}).get('attachments', [])} if key == 'dataset_ids' else set()
        if any(not isinstance(x, str) or not x or (x not in message and x not in attached) for x in ids):
            raise ValueError('selection must be explicitly named')
        if items and any(x not in {row['id'] for row in (context or {}).get(items, [])} for x in ids):
            raise ValueError('unknown dataset')
    for key, items in (('profile_id', 'profiles'), ('root_id', 'roots'), ('account_id', 'accounts')):
        if key not in value:continue
        identity = value[key]
        rows = (context or {}).get(items, [])
        row = next((row for row in rows if row['id'] == identity), None)
        name = row.get('name', row.get('label', row.get('username',''))) if row else ''
        names = [item for item in rows if item.get('name', item.get('label', item.get('username',''))) == name]
        if not row or not (identity in message or name and name in message and len(names) == 1):
            raise ValueError('resource must be explicitly and uniquely named')
    for key, allowed in (('analysis_kind', TASK_KINDS), ('mode', MODES), ('frame_platform', ('all', 'aosp', 'harmony', 'guest')), ('side', ('target', 'baseline')), ('kind', ('trace', 'metrics', 'windows'))):
        if key in value and value[key] not in allowed:raise ValueError('invalid form option')
    from ..analysis_intensity import validate_intensity
    validate_intensity(value.get('analysis_intensity','medium'))
    if 'frame_platform_by_side' in value:
        from ..vnext.platform_scope import validate_side_platforms
        validate_side_platforms(value['frame_platform_by_side'])
        if not ('卓易通' in message and any(word in message.lower() for word in ('安卓','aosp'))):
            raise ValueError('cross-platform comparison must be explicitly requested')
    if 'relative_path' in value:
        path = value['relative_path']
        if not isinstance(path, str) or not path or len(path) > 1024 or path not in message:
            raise ValueError('path must be literal')
        if path.startswith(('/', '\\')) or ':' in path or '..' in path.replace('\\', '/').split('/'):
            raise ValueError('invalid relative path')
    for key in ('version_name','product_name'):
        if key in value and (not isinstance(value[key],str) or not value[key] or len(value[key])>128 or value[key] not in message):
            raise ValueError('version selection must be literal')
    if 'evidence_id' in value and (not isinstance(value['evidence_id'], str) or not value['evidence_id'] or len(value['evidence_id']) > 128 or value['evidence_id'] not in message):
        raise ValueError('evidence must be explicitly named')
    return output
