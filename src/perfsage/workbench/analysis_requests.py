"""Asynchronous data-to-report requests backed by ordinary workbench jobs."""
import json
import logging
import sqlite3

import anyio
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .contracts import API_PREFIX, WorkbenchError, fields, request_digest
from .dataset_deletion import STOPPED, UNAVAILABLE, require_available
from .storage import audit, encode, identity
from .version_registration import is_deferred_version


def create(store, auth, actor, value, register_shared_dataset):
    key = value['request_key']
    if not isinstance(key, str) or not 1 <= len(key) <= 128:
        raise WorkbenchError('invalid_request_key')
    profile = value.get('profile_id')
    if 'profile_id' in value and (not isinstance(profile, str) or not profile):
        raise WorkbenchError('invalid_profile')
    source = fields(value['source'], ('type', 'root_id', 'target', 'baseline', 'dataset_ids', 'dataset_roles'),
                    ('type',))
    kind = source['type']
    if kind == 'shared':
        fields(source, ('type', 'root_id', 'target', 'baseline'), ('root_id', 'target'))
        if not isinstance(source['root_id'], str) or not source['root_id']:
            raise WorkbenchError('invalid_source_id')
    elif kind == 'dataset':
        fields(source, ('type', 'dataset_ids', 'dataset_roles'), ('dataset_ids',))
        dataset_ids = source['dataset_ids']
        if (not isinstance(dataset_ids, list) or not 1 <= len(dataset_ids) <= 100
                or any(not isinstance(item, str) or not item for item in dataset_ids)):
            raise WorkbenchError('invalid_datasets')
    else:
        raise WorkbenchError('invalid_source_type')

    digest = request_digest(value)
    with store.db(write=True) as db:
        previous = db.execute('SELECT * FROM analysis_requests WHERE creator=? AND request_key=?',
                              (actor['id'], key)).fetchone()
        if previous:
            if previous['request_digest'] != digest:
                raise WorkbenchError('idempotency_conflict', 409)
            request_id = previous['id']
            status = _progress(db, previous)['status']
        else:
            if kind == 'shared':
                root = db.execute('SELECT project_id FROM import_roots WHERE id=?', (source['root_id'],)).fetchone()
                if not root:
                    raise WorkbenchError('not_found', 404)
                project = root['project_id']
            else:
                projects = [db.execute('SELECT project_id FROM datasets WHERE id=?', (item,)).fetchone()
                            for item in dataset_ids]
                if any(row is None for row in projects):
                    raise WorkbenchError('not_found', 404)
                project = projects[0]['project_id']
                if any(row['project_id'] != project for row in projects):
                    raise WorkbenchError('invalid_datasets')
                require_available(db, dict(dataset_ids=dataset_ids))
            auth.authorize(actor, project, 'task.submit')
            if profile is None:
                default = db.execute("""SELECT id FROM profiles WHERE project_id IS NULL
                    AND name IN ('默认分析','基础规则（无模型）') ORDER BY id LIMIT 1""").fetchone()
                if not default:
                    raise WorkbenchError('default_profile_unavailable', 409)
                profile = default['id']
            elif not db.execute('SELECT 1 FROM profiles WHERE id=? AND (project_id=? OR project_id IS NULL)',
                                (profile, project)).fetchone():
                raise WorkbenchError('not_found', 404)

            request_id = identity('ar')
            parameters = dict(value['analysis'], profile_id=profile, request_key=request_id)
            if kind == 'shared':
                auth.authorize(actor, project, 'dataset.write')
                roles = {}
                for side in ('target', 'baseline'):
                    if side in source:
                        dataset_id, _ = register_shared_dataset(db, actor, project, {
                            'sources': [dict(root_id=source['root_id'], relative_path=source[side],
                                             side=side, kind='trace')],
                        })
                        roles[dataset_id] = side
                parameters.update(dataset_ids=list(roles), dataset_roles=roles)
            else:
                parameters['dataset_ids'] = dataset_ids
                if 'dataset_roles' in source:
                    parameters['dataset_roles'] = source['dataset_roles']
            db.execute("""INSERT INTO analysis_requests
                (id,project_id,creator,creator_revision,request_key,request_digest,parameters)
                VALUES(?,?,?,?,?,?,?)""",
                (request_id, project, actor['id'], actor['revision'], key, digest, encode(parameters)))
            audit(db, actor['id'], 'analysis_request.submit', request_id, project)
            status = 'preparing'
    return dict(request_id=request_id, status=status,
                report_url=f'{API_PREFIX}/analysis-requests/{request_id}/report')


def link_job(db, request_id, job_id):
    db.execute('UPDATE analysis_requests SET job_id=? WHERE id=?', (job_id, request_id))


def _preparation(db, request):
    ready = True
    job_ids = []
    error = None
    for dataset_id in json.loads(request['parameters'])['dataset_ids']:
        data = db.execute('SELECT status, request, error_code FROM datasets WHERE id=?',
                          (dataset_id,)).fetchone()
        if not data or data['status'] in UNAVAILABLE:
            error = 'dataset_unavailable'
            break
        source = json.loads(data['request'])
        if is_deferred_version(source) and not source.get('version_auxiliary_prepare'):
            continue
        job = db.execute("""SELECT id,status,error_code FROM jobs WHERE dataset_id=? AND kind='prepare'
                          ORDER BY created DESC LIMIT 1""", (dataset_id,)).fetchone()
        if job:
            job_ids.append(job['id'])
        if data['status'] == 'ready' and not data['error_code']:
            if not source.get('version_auxiliary_prepare') or (job and job['status'] == 'completed'):
                continue
        if job and job['status'] in STOPPED and job['status'] != 'completed':
            error = job['error_code'] or f'prepare_{job["status"]}'
            break
        if not job or data['status'] in ('failed', 'cancelled'):
            error = data['error_code'] or 'dataset_unavailable'
            break
        ready = False
    return ready, job_ids, error


def _fail(store, request, stage, error):
    with store.db(write=True) as db:
        db.execute("""UPDATE analysis_requests SET error_stage=?,error_code=?
                      WHERE id=? AND job_id IS NULL""", (stage, error, request['id']))


def _pending(store):
    with store.db() as db:
        return [(dict(row), _preparation(db, row)) for row in db.execute(
            'SELECT * FROM analysis_requests WHERE job_id IS NULL AND error_code IS NULL ORDER BY id')]


async def run(store, submit):
    while True:
        try:
            for request, (ready, _, error) in await run_in_threadpool(_pending, store):
                if error:
                    await run_in_threadpool(_fail, store, request, 'prepare', error)
                elif ready:
                    actor = dict(id=request['creator'], revision=request['creator_revision'])
                    try:
                        await submit(request['project_id'], actor, json.loads(request['parameters']),
                                     analysis_request_id=request['id'])
                    except WorkbenchError as exc:
                        if not exc.retryable:
                            await run_in_threadpool(_fail, store, request, 'analysis', exc.code)
                    except sqlite3.OperationalError:
                        raise
                    except Exception:
                        logging.getLogger(__name__).exception('analysis request submission failed request_id=%s',
                                                             request['id'])
                        await run_in_threadpool(_fail, store, request, 'analysis', 'analysis_submission_failed')
        except sqlite3.OperationalError:
            logging.getLogger(__name__).exception('analysis request dispatch database operation failed')
        await anyio.sleep(1)


def _progress(db, request):
    result = dict(request_id=request['id'])
    if request['job_id']:
        job = db.execute('SELECT status,error_code FROM jobs WHERE id=?', (request['job_id'],)).fetchone()
        result['job_id'] = request['job_id']
        if not job:
            return dict(result, status='failed', stage='report', error_code='job_unavailable')
        if job['status'] in ('failed', 'cancelled', 'recovery_required'):
            return dict(result, status=job['status'], stage='analysis',
                        error_code=job['error_code'] or f'analysis_{job["status"]}')
        return dict(result, status=job['status'])
    _, job_ids, error = _preparation(db, request)
    result['prepare_job_ids'] = job_ids
    if request['error_code'] or error:
        return dict(result, status='failed', stage=request['error_stage'] or 'prepare',
                    error_code=request['error_code'] or error)
    return dict(result, status='preparing')


def report(store, actor, request):
    from .artifacts import artifact_response
    from .result_archives import summary

    def pending():
        return JSONResponse(result, status_code=202, headers={'Retry-After': '2'})

    with store.db() as db:
        result = _progress(db, request)
        if 'error_code' in result:
            return JSONResponse(result, status_code=409)
        if result['status'] not in ('completed', 'partial'):
            return pending()
        state = summary(db, result['job_id'])['state']
        if state in ('archiving', 'restoring'):
            result['result_storage'] = state
            return pending()
        artifact = db.execute("""SELECT * FROM artifacts WHERE job_id=? AND name='report.html'
                               AND media_type='text/html' AND access='report' AND state='published'""",
                              (result['job_id'],)).fetchone()
    if not artifact:
        code = 'results_archived' if state in ('archived', 'restore_failed') else 'report_unavailable'
        return JSONResponse(dict(result, stage='report', error_code=code), status_code=409)
    try:
        with store.db(write=True) as db:
            audit(db, actor['id'], 'artifact.download', artifact['id'], artifact['project_id'])
        response = artifact_response(store, artifact, 'download')
    except WorkbenchError as exc:
        return JSONResponse(dict(result, stage='report', error_code=exc.code), status_code=409)
    response.headers['X-Analysis-Status'] = result['status']
    return response
