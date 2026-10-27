"""Report identity grounding must not enumerate unrelated source inventories."""
from contextlib import contextmanager

import pytest

from perfsage.workbench.agent_queries import resources
from perfsage.workbench.contracts import WorkbenchError
from test_inquiry_lightweight import client
from test_report_followups import publish
from test_workbench_app import service


def test_report_resources_skip_unrelated_inventory_and_deduplicate_authority(service):
    app, _, _, project, _ = service
    for digit in ('a', 'b'):
        publish(app.state.store, project, digit, '<p>布局证据</p>')
    queries = []
    store = app.state.store
    original_db = store.db

    @contextmanager
    def traced(*args, **kwargs):
        with original_db(*args, **kwargs) as db:
            db.set_trace_callback(queries.append)
            yield db

    store.db = traced
    authorized = []
    value = resources(store, lambda *args: authorized.append(args), None,
                      'aaaaaaaa任务的主要问题是什么', report_only=True)
    assert len(value['jobs']) == 2
    assert authorized == [(project['id'], 'report.read')]
    assert all(value[key] == [] for key in ('datasets', 'attachments', 'profiles', 'roots'))
    assert not any('FROM ' + table in sql for sql in queries
                   for table in ('datasets', 'import_roots', 'profiles', 'users'))


@pytest.mark.parametrize('report_only', [False, True])
def test_resource_authority_deduplication_does_not_survive_a_call(service, report_only):
    app, _, _, project, _ = service
    publish(app.state.store, project, 'a', '<p>报告事实</p>')
    allowed = True

    def authorize(*scope):
        if not allowed:
            raise WorkbenchError('forbidden', 403)

    resources(app.state.store, authorize, None, 'aaaaaaaa主要问题', report_only=report_only)
    allowed = False
    with pytest.raises(WorkbenchError, match='forbidden'):
        resources(app.state.store, authorize, None, 'aaaaaaaa主要问题', report_only=report_only)


def test_read_report_reuses_turn_resource_snapshot_but_rechecks_authorization(service, monkeypatch):
    from perfsage.workbench import agent_chat, agent_queries
    from perfsage.workbench.report_query_session import ReportQuerySession
    app, browser, headers, project = client(service)
    job, _ = publish(app.state.store, project, 'a', '<p>布局耗时23ms，影响12帧。</p>')
    calls = []
    original = agent_queries.resources

    def counted(*args, **kwargs):
        calls.append(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(agent_queries, 'resources', counted)
    authorizations = []
    original_read = ReportQuerySession.read

    def read(self, *args, **kwargs):
        original_authorize = self.authorize

        def authorize(*scope):
            authorizations.append(scope)
            return original_authorize(*scope)

        self.authorize = authorize
        try:
            return original_read(self, *args, **kwargs)
        finally:
            self.authorize = original_authorize

    monkeypatch.setattr(ReportQuerySession, 'read', read)

    async def reply(config, model, message, history, mode, handlers, check, **kwargs):
        await handlers['list_resources']()
        result = await handlers['read_report'](job, '主要问题')
        assert result['status'] == 'ready'
        yield dict(type='result', result=dict(provider='langchain', reply='布局耗时23ms。[1]'))

    monkeypatch.setattr(agent_chat, 'reply', reply)
    response = browser.post('/api/workbench/v1/agent/chat?stream=false', headers=headers,
        json=dict(message=job + '任务的主要问题是什么', selected_job_id=job))
    assert response.status_code == 200, response.text
    assert len(calls) == 1 and calls[0]['report_only'] is True
    assert authorizations == [(project['id'], 'report.read')]
