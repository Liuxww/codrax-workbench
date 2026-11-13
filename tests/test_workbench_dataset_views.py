import json
import sqlite3

import pytest

from perfsage.workbench.dataset_views import public_dataset
from test_workbench_version_deferred import register
from test_workbench_version_flow import group, internal_tool, service


@pytest.mark.parametrize('deferred,entries,units,expected', [
    (True, [], [{'members': [{}, {}]}, {'members': [{}]}], 3),
    (True, [{'kind': 'trace', 'path': 'partial.sys', 'asset_id': 'a'}],
     [{'members': [{}, {}]}, {'members': [{}]}], 3),
    (True, [], [], 0),
    (False, [{'kind': 'trace', 'path': 'capture.sys', 'asset_id': 'a'}, {'kind': 'inode'}],
     [{'members': [{}, {}]}], 1),
])
def test_trace_count_uses_frozen_members_only_for_deferred_versions(deferred, entries, units, expected):
    request = dict(version_groups=[dict(product_id='p', version_id='v', items=[])],
                   version_execution_units=dict(units=units))
    if deferred:
        request['version_download_mode'] = 'on_analysis'
    with sqlite3.connect(':memory:') as db:
        db.row_factory = sqlite3.Row
        db.executescript('''
            CREATE TABLE assets(id TEXT, name TEXT, side TEXT, kind TEXT,
                                available INTEGER, dataset_id TEXT);
            CREATE TABLE jobs(id TEXT, dataset_id TEXT, kind TEXT, created REAL);
        ''')
        row = dict(id='dataset', request=json.dumps(request),
                   manifest=json.dumps(dict(entries=entries)))
        assert public_dataset(db, row)['trace_count'] == expected


@pytest.mark.parametrize('same_execution', [False, True])
def test_dataset_lists_count_registered_traces_without_downloading(tmp_path, internal_tool, same_execution):
    state, config = internal_tool
    state.update(pages=True, same_execution=same_execution)
    app, client, headers, base = service(tmp_path, config)
    dataset = register(client, headers, base, [group(client, headers, base)])
    for url in (base + '/datasets', '/api/workbench/v1/datasets'):
        reply = client.get(url)
        assert reply.status_code == 200, reply.text
        value = next(row for row in reply.json()['items'] if row['id'] == dataset)
        assert value['trace_count'] == 2
        assert value['download_on_analysis']
    assert not any(call['action'] == 'download' for call in state['calls'])
    with app.state.store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0] == 0
