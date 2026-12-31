"""Project-scoped reuse of frozen analytical inputs, independent of submitter."""
import json
import sqlite3
import re
from pathlib import Path

from .contracts import request_digest
from .storage import encode
from .case_selection import case_platforms,selected_cases


def case_platform_policy(request):
    default,platforms=case_platforms(request)
    values=(default,*platforms.values())
    if 'guest' in values:return 'case-platform-dh/2'
    if 'harmony' in values:return 'case-platform-dh/1'
    return None


def incomplete_summary(store,job,*,preview=False):
    """Only saved run metadata may reopen a completed summary publication."""
    if job['kind']!='analysis' or not job['engine_run_id']:return False
    try:
        from .worker import execution_run
        from ..vnext.summary_publication import summary_run_pending
        return summary_run_pending(execution_run(store,job),preview=preview)
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error):return False


def compatible_resume_run(store,job):
    """Return a proven frozen run; missing/corrupt legacy metadata fails closed."""
    if not job['engine_run_id']:return None
    from ..vnext.window_tasks import read_task_database,task_database_path
    from .worker import execution_workspace
    try:
        with read_task_database(task_database_path(execution_workspace(store,job))) as engine:
            if engine is None:return None
            row=engine.execute('SELECT payload FROM window_task WHERE run_id=?',(job['engine_run_id'],)).fetchone()
        if not row:return None
        frozen=json.loads(row[0])
        from ..vnext.window_tasks import _engine_revisions
        revision=frozen.get('engine_revision')
        if (isinstance(revision,str) and re.fullmatch(r'window-engine-[0-9a-f]{16}',revision)
                and _engine_revisions(expected=revision)):
            return job['engine_run_id']
    except (OSError,sqlite3.Error,ValueError,TypeError,AttributeError):return None
    return None


def published_frame_resume_run(store,job,*,preview=False):
    if job['kind']!='analysis' or not job['engine_run_id']:return None
    if json.loads(job['request']).get('kind','trace')!='trace':return None
    with store.db() as db:
        report=db.execute("SELECT path FROM artifacts WHERE job_id=? AND name='report.html' AND state='published'",
                          (job['id'],)).fetchone()
    if not report or not Path(report['path']).is_file():return None
    from .worker import execution_run
    from ..vnext.summary_publication import published_frame_input
    if published_frame_input(execution_run(store,job),preview=preview):
        return job['engine_run_id']
    return None


def defer_shared_identity(store, project, dataset_ids):
    """Classify registered selections using service metadata only."""
    with store.db() as db:
        for dataset_id in dataset_ids:
            row=db.execute('SELECT request FROM datasets WHERE id=? AND project_id=?',
                           (dataset_id,project)).fetchone()
            sources=json.loads(row[0]).get('sources',[]) if row else []
            if not sources or not all(source.get('root_id') for source in sources):return False
    return True


def background_shared_identity(store, job, request, engine_revision):
    """Cache immutable prepared identities by exact manifest revision/content.

    No file stat: shared preparation is the immutable observation authority.
    Only completed local results may be reused; active tasks retain their owners.
    """
    with store.db() as db:
        rows=[db.execute('SELECT revision,manifest,status FROM datasets WHERE id=? AND project_id=?',
                         (key,job['project_id'])).fetchone() for key in request['dataset_ids']]
        if any(row is None or row['status']!='ready' for row in rows):return None
        identity=[job['project_id'],engine_revision,request,
            [(row['revision'],request_digest(row['manifest'] or '')) for row in rows]]
        policy=case_platform_policy(request)
        if policy:identity.insert(0,policy)
        if selected_cases(request):identity.insert(0,'case-selection-by-side/1')
        cache='shared-manifest-identity:'+request_digest(identity)
        saved=db.execute('SELECT value FROM settings WHERE key=?',(cache,)).fetchone()
        key=json.loads(saved[0]) if saved else analysis_identity(db,job['project_id'],request,engine_revision,verify_files=False)
        previous=reusable_job(db,key,store=store) if key else None
    if key:
        with store.db(write=True) as db:
            db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)',(cache,encode(key)))
            remember_job(db,key,job)
    if previous and previous['id']!=job['id'] and previous['status']=='completed' and previous['engine_run_id']:
        return previous
    return None


def submission_identity(store, project, value, engine_revision,*,workers=None):
    """Potentially slow file checks run without holding a catalog write lock."""
    with store.db() as db:
        profile = db.execute('SELECT config FROM profiles WHERE id=? AND (project_id=? OR project_id IS NULL)',
                             (value['profile_id'], project)).fetchone()
        if not profile:
            return None, None, None
        from ..analysis_execution_policy import deterministic_configuration
        configuration = deterministic_configuration(json.loads(profile['config']),kind=value.get('kind','trace'),analysis_intensity=value.get('analysis_intensity','medium'))
        if workers is not None:configuration['workers']=workers
        # Shared preparation already froze exact observations. A new submission
        # needs no mount IO or legacy history search unless the reuse index hits.
        if defer_shared_identity(store,project,value['dataset_ids']):
            request = dict(value, configuration=configuration)
            key = analysis_identity(db, project, request, engine_revision, verify_files=False)
            if key and reusable_job(db, key,store=store):
                key = analysis_identity(db, project, request, engine_revision)
            return configuration, key, None
        key = analysis_identity(db, project, dict(value, configuration=configuration), engine_revision)
        historical = None
        if key and reusable_job(db, key,store=store):
            return configuration, key, None
        # Legacy engine metadata cannot prove which case policy selected inputs.
        if key and not case_platform_policy(dict(value,configuration=configuration)):
            from .worker import execution_workspace
            for job in db.execute("SELECT * FROM jobs WHERE project_id=? AND kind='analysis' AND status='completed' AND cancel_requested=0 ORDER BY updated DESC", (project,)):
                request = json.loads(job['request'])
                if request.get('workbench_agent_policy') != value.get('workbench_agent_policy'):
                    continue
                if request.get('analysis_parent') or request.get('analysis_intent') != value.get('analysis_intent'):
                    continue
                if request.get('configuration') != configuration:
                    continue
                selectors=('kind','application_name','duration_threshold_ms','frame_interval_threshold_ms','fence_gap_threshold_ms','radar_frames_gt','frame_platform_by_side')
                if request.get('analysis_intensity','medium')!=value.get('analysis_intensity','low'):
                    continue
                if any(request.get(field)!=value.get(field) for field in selectors):
                    continue
                if (request.get('mode','frame_duration')!=value.get('mode','frame_duration') or
                        request.get('frame_platform','all')!=value.get('frame_platform','all') or
                        request.get('history_ids',[])!=value.get('history_ids',[]) or
                        request.get('history_comparison_pairs')!=value.get('history_comparison_pairs')):
                    continue
                # Backfill only when the engine's frozen metadata proves compatibility.
                from ..vnext.window_tasks import read_task_database,task_database_path
                catalog = task_database_path(execution_workspace(store, dict(job)))
                try:
                    with read_task_database(catalog) as engine:
                        if engine is None:continue
                        record = engine.execute('SELECT payload FROM window_task WHERE run_id=?', (job['engine_run_id'],)).fetchone()
                    if not record or json.loads(record[0]).get('engine_revision') != engine_revision:
                        continue
                except (sqlite3.Error, ValueError):
                    continue
                if analysis_identity(db, project, request, engine_revision) == key and reusable_job_id(db, job['id'],store=store):
                    historical = job['id']
                    break
        return configuration, key, historical


def analysis_identity(db, project, request, engine_revision, *, verify_files=True):
    assets = {}
    inputs = []
    has_shared_versions=False
    for dataset_id in request['dataset_ids']:
        row = db.execute('SELECT status,manifest FROM datasets WHERE id=? AND project_id=?',
                         (dataset_id, project)).fetchone()
        if not row or row['status'] != 'ready':
            return None
        manifest = json.loads(row['manifest'] or '{}')
        if manifest.get('shared_versions'):has_shared_versions=True
        entries = manifest.get('entries', [])
        if not entries or not manifest.get('complete') or manifest.get('errors'):
            return None
        for entry in entries:
            from .dataset_roles import apply_role
            entry = apply_role(entry, request, dataset_id)
            # A content identity is usable only while its frozen file still exists.
            path = Path(entry['path'])
            fingerprint = entry.get('fingerprint')
            if not entry.get('sha256') or not fingerprint:
                return None
            if verify_files:
                try:
                    stat = path.stat()
                except OSError:
                    return None
                from ..source_identity import fingerprint as file_fingerprint
                if stat.st_size != entry['size'] or fingerprint != file_fingerprint(stat):
                    return None
            from ..vnext.case_identity import from_trace_path
            case = from_trace_path(path)
            if case:
                case = {key: case[key] for key in ('test_case_name', 'test_case_execution_id')}
            descriptor = {key: entry.get(key) for key in ('sha256', 'size', 'side', 'kind', 'context_key')}
            descriptor.update(format=entry.get('format'), suffix=path.suffix.lower())
            descriptor['case'] = case
            # Auxiliary file names/context can alter operation or Excel resolution.
            if entry.get('kind') != 'trace':
                descriptor.update(name=entry.get('name'), context_key=entry.get('context_key'))
            assets[entry['asset_id']] = descriptor
            inputs.append(descriptor)
    # An Excel URL can resolve to mutable remote data; do not claim a content hit.
    if any(item.get('kind') == 'windows' for item in inputs):
        return None
    windows = []
    for window in request.get('windows', []):
        if window['asset_id'] not in assets:
            return None
        windows.append(dict(window, asset_id=assets[window['asset_id']]))
    semantic = {key: request.get(key) for key in
                ('kind', 'application_name', 'duration_threshold_ms', 'frame_interval_threshold_ms',
                 'fence_gap_threshold_ms', 'configuration','frame_platform_by_side')}
    semantic.update(mode=request.get('mode', 'frame_duration'),
                    analysis_intensity=request.get('analysis_intensity','medium'),
                    frame_platform=request.get('frame_platform', 'all'),
                    history_ids=request.get('history_ids', []), windows=windows,
                    inputs=inputs, engine_revision=engine_revision)
    if request.get('analysis_intent'):
        semantic['analysis_intent']=request['analysis_intent']
    if request.get('analysis_parent'):
        semantic['analysis_parent']=request['analysis_parent']
    if request.get('workbench_agent_policy'):
        semantic['workbench_agent_policy']=request['workbench_agent_policy']
    policy=case_platform_policy(request)
    if policy:semantic['case_platform_policy']=policy
    if selected_cases(request):
        semantic['test_case_names']=selected_cases(request)
    if has_shared_versions:
        from .job_names import report_version_names,version_report
        if version_report(request):
            semantic['report_version_names']=report_version_names(db,project,request)
    if 'radar_frames_gt' in request:
        semantic['radar_frames_gt']=request['radar_frames_gt']
    if 'history_comparison_pairs' in request:
        semantic['history_comparison_pairs']=request['history_comparison_pairs']
    return 'analysis-reuse:' + project + ':' + request_digest(semantic)


def verified_report_paths(store,key,historical_job):
    ids={historical_job} if historical_job else set()
    with store.db() as db:
        index=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone() if key else None
        if index:ids.add(json.loads(index['value']))
        rows=[]
        for value in ids:
            job=db.execute('SELECT * FROM jobs WHERE id=?',(value,)).fetchone()
            if job and incomplete_summary(store,job):continue
            rows.extend(row['path'] for row in db.execute(
                "SELECT path FROM artifacts WHERE job_id=? AND name='report.html' AND state='published'",(value,)))
    return frozenset(path for path in rows if Path(path).is_file())


def reusable_job(db, key, *, verified_paths=None,store=None):
    if not key:
        return None
    index = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
    if not index:
        return None
    return reusable_job_id(db, json.loads(index['value']),verified_paths=verified_paths,store=store)


def reusable_job_id(db, job_id, *, verified_paths=None,store=None):
    row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
    if not row or row['cancel_requested']:
        return None
    if row['status'] in ('queued', 'ready', 'preparing', 'running'):
        return dict(row)
    if row['status'] == 'completed':
        # HTTP admission supplies the prevalidated paths from outside its write
        # transaction. Other reuse callers validate the same saved run here.
        if verified_paths is None and store is not None and incomplete_summary(store,row):return None
        reports = db.execute("SELECT path FROM artifacts WHERE job_id=? AND name='report.html' AND state='published'", (row['id'],))
        if any(report['path'] in verified_paths if verified_paths is not None else Path(report['path']).is_file() for report in reports):
            return dict(row)
    return None


def remember_job(db, key, job):
    if key:
        db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)', (key, encode(job['id'])))


def retryable_version_summary(store,job,*,preview=False):
    if job['kind']!='analysis' or not job['engine_run_id']:return False
    try:
        from .worker import execution_run
        from ..vnext.summary_publication import version_summary_retry_candidate,version_summary_retry_input
        run=execution_run(store,job)
        if preview:return version_summary_retry_candidate(run)
        return version_summary_retry_input(run) is not None
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error):return False
