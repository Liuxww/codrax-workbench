"""Replay one saved operation without reopening its analysis job."""
import json
import logging
import re
from threading import BoundedSemaphore
from uuid import uuid4

from ..report_recovery import atomic_json, staged_binary
from ..vnext.contracts import stable_id
from ..vnext.result_store import ResultReader
from .artifacts import _controlled, _project
from .contracts import WorkbenchError

LOG = logging.getLogger(__name__)


def saved_operations(store, job):
    if job['kind'] != 'analysis' or job['status'] not in ('completed', 'partial'):
        raise WorkbenchError('operation_replay_source_unavailable', 409)
    with store.db() as db:
        source = db.execute(
            "SELECT path,sha256 FROM artifacts WHERE job_id=? AND name='analysis.json' AND state='published'",
            (job['id'],)).fetchone()
    if source is None:
        raise WorkbenchError('operation_replay_source_unavailable', 409, '任务缺少已保存的分析结果。')
    path = _controlled(store, job['project_id'], source['path'])
    try:
        result = ResultReader(path).read(('overview', 'report_layout', 'platform_reports'))
    except (OSError, ValueError) as error:
        raise WorkbenchError('operation_replay_source_unavailable', 409) from error
    scopes = result.get('platform_reports') or {'default': result}
    operations = []
    for platform, scope in scopes.items():
        layout = scope.get('report_layout') or result['report_layout']
        has_baseline = layout.get('has_baseline', False)
        section, rows_key = ('operation_comparison', 'rows') if has_baseline else ('trace_frame_analysis', 'groups')
        overview = scope.get('overview') or {}
        for row in (overview.get(section) or {}).get(rows_key, ()):
            evidence = row.get('operation_evidence') or {}
            if not evidence.get('summary_html') and not evidence.get('operation_summary', {}).get('overview'):
                continue
            labels = {key:row[key] for key in ('app_name', 'test_scene_name', 'atom_scene_operation')}
            description = dict(labels, platform=platform,
                operation_id=stable_id('operation', tuple(labels.values())),
                saved_phase=(evidence.get('operation_summary') or {}).get('phase'),
                revised_available=row.get('agent_analysis') is not None)
            operations.append((description, row, layout, overview, section, rows_key))
    return source['sha256'], operations


class OperationSummaryReplays:
    def __init__(self, store, settings):
        self.root = store.root/'operation-summary-replays'
        self.settings = settings if settings and settings.get('enabled') else None
        self.slots = BoundedSemaphore(2)
        # The service owns the workspace. A previous instance cannot finish these requests.
        for path in self.root.glob('*/*/result.json'):
            record = json.loads(path.read_bytes())
            if record['status'] in ('queued', 'running'):
                atomic_json(path, dict(record, status='failed', error_code='operation_replay_interrupted'), ensure_ascii=False)

    def directory(self, job_id, replay_id):
        if not re.fullmatch(r'[0-9a-f]{32}', replay_id):
            raise WorkbenchError('not_found', 404)
        return self.root/job_id/replay_id

    def begin(self, job, actor, selection, source_revision, mode, phase):
        item = selection[0]
        if phase == 'revised' and not item['revised_available']:
            raise WorkbenchError('operation_replay_investigation_unavailable', 409, '该操作缺少已保存的深查结果。')
        if mode == 'generate' and not self.settings:
            raise WorkbenchError('operation_replay_model_unavailable', 409)
        if not self.slots.acquire(blocking=False):
            raise WorkbenchError('operation_replay_busy', 429, '小结回放并发已满。', retryable=True)
        replay_id = uuid4().hex
        directory = self.directory(job['id'], replay_id)
        record = dict(id=replay_id, job_id=job['id'], owner=actor['id'], mode=mode, phase=phase,
                      operation=item, source_revision=source_revision, status='queued')
        try:
            atomic_json(directory/'result.json', record, ensure_ascii=False)
        except BaseException:
            self.slots.release()
            raise
        return record

    def read(self, job_id, replay_id, owner):
        directory = self.directory(job_id, replay_id)
        try:
            record = json.loads((directory/'result.json').read_bytes())
        except FileNotFoundError:
            raise WorkbenchError('not_found', 404) from None
        if record.pop('owner') != owner:
            raise WorkbenchError('not_found', 404)
        return record

    def run(self, record, selection):
        from ..vnext.operation_summary import POLICY, compose_operation_summary, inspect_operation_summary

        directory = self.directory(record['job_id'], record['id'])
        path = directory/'result.json'
        try:
            atomic_json(path, dict(record, status='running'), ensure_ascii=False)
            _, row, layout, overview, section, rows_key = selection
            original = (row.get('operation_evidence') or {}).get('operation_summary') or {}
            record.update(policy=POLICY, original_summary=original)
            investigation = row.get('agent_analysis') if record['phase'] == 'revised' else None
            if record['phase'] == 'first' and original.get('phase') == 'revised':
                row = dict(row, operation_evidence=dict(row['operation_evidence'], operation_summary={}))
            if record['mode'] == 'inspect':
                evidence = inspect_operation_summary(row, self.settings, lambda:None,
                    has_baseline=layout.get('has_baseline', False), investigation=investigation)
                if evidence is None:
                    record.update(status='failed', error_code='operation_replay_evidence_unavailable')
                else:
                    record.update(status='succeeded', request=_project(evidence))
            else:
                updated = compose_operation_summary(row, self.settings, lambda:None,
                    has_baseline=layout.get('has_baseline', False), investigation=investigation,
                    force=True, request_observer=lambda request:record.update(request=request))
                if 'request' in record:
                    record['request'] = _project(record['request'])
                summary = (updated.get('operation_evidence') or {}).get('operation_summary') or {}
                attempt = summary.get('last_attempt') or {}
                if attempt.get('status') != 'succeeded' or 'request' not in record:
                    record.update(status='failed', error_code=attempt.get('reason_code') or 'operation_replay_generation_failed',
                                  attempt=_project(attempt))
                else:
                    self._preview(directory, updated, layout, overview, section, rows_key)
                    record.update(status='succeeded', summary=_project(summary), preview_available=True)
        except Exception:
            LOG.exception('Operation summary replay failed: %s', record['id'])
            record.update(status='failed', error_code='operation_replay_failed')
        finally:
            try:
                atomic_json(path, _project(record), ensure_ascii=False)
            finally:
                self.slots.release()

    @staticmethod
    def _preview(directory, row, layout, overview, section, rows_key):
        from ..reporting import ReportRenderer

        section_data = dict(overview[section], **{rows_key:[row]})
        data = dict(report_layout=dict(layout, pages=['overview'], report_name='操作小结回放'),
                    overview=dict(version_comparison=overview.get('version_comparison', {}),
                                  **{section:section_data}), frame={'items':[]})
        with staged_binary(directory/'preview.html') as (stream, commit):
            for chunk in ReportRenderer().chunks(_project(data), report_title='操作小结回放', scratch_dir=directory):
                stream.write(chunk.encode('utf-8'))
            commit()
