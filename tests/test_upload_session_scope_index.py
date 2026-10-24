"""History size must not determine an unrelated project's upload work."""
import json

import pytest

from perfsage.workbench.upload_sessions import UploadSessions
from perfsage.workbench import upload_session_storage as storage
from test_workbench_inputs import environment


def record(number, *, project='other', creator='other-user', status='completed'):
    return dict(session_id='upload-' + ('%032x' % number), project_id=project, creator=creator,
                status=status, size=256 * storage.DEFAULT_CHUNK_SIZE, received=list(range(256)),
                name='trace.ftrace', sha256='a' * 64, side='target', kind='trace', updated=number,
                asset_id='asset-' + ('%032x' % number), dataset_id='dataset-' + ('%032x' % number))


def test_listing_only_decodes_current_active_scope(environment, monkeypatch):
    store, _ = environment
    sessions = UploadSessions(store, {})
    with store.db(write=True) as db:
        for number in range(2000):
            value = record(number)
            key = storage.PREFIX + value['session_id']
            db.execute('INSERT INTO settings(key,value) VALUES(?,?)', (key, json.dumps(value)))
        db.execute('DELETE FROM settings WHERE key=?', (storage.INDEX_MARKER,))
    store.initialize()
    original = json.loads
    decoded = []
    def loading(raw, *args, **kwargs):
        decoded.append(raw)
        return original(raw, *args, **kwargs)
    monkeypatch.setattr(json, 'loads', loading)
    assert sessions.listing('project', 'user') == {'items': []}
    assert decoded == []
    value = record(3000, project='project', creator='user', status='receiving')
    sessions._save(value)
    assert sessions.listing('project', 'user')['items'] == [sessions._view(value)]
    assert len(decoded) == 1


def test_terminal_compaction_preserves_status_and_offline_rollback(environment):
    store, _ = environment
    sessions = UploadSessions(store, {})
    value = record(1, project='project', creator='user')
    sessions._save(value)
    with store.db() as db:
        raw = db.execute('SELECT value FROM settings WHERE key=?', (storage.PREFIX + value['session_id'],)).fetchone()[0]
    assert isinstance(json.loads(raw)['received'], dict)
    assert sessions._load(value['session_id'], 'project', 'user') == value
    assert sessions.listing('project', 'user') == {'items': []}
    with store.db(write=True) as db:
        assert storage.restore_legacy(db) == 1
    with store.db() as db:
        assert json.loads(db.execute('SELECT value FROM settings WHERE key=?',
                          (storage.PREFIX + value['session_id'],)).fetchone()[0]) == value
    store.initialize()
    assert sessions._load(value['session_id'], 'project', 'user') == value


def test_index_migration_is_atomic_when_a_legacy_receipt_is_corrupt(environment):
    store, _ = environment
    with store.db(write=True) as db:
        db.execute('DELETE FROM settings WHERE key=?', (storage.INDEX_MARKER,))
        value = record(1)
        db.execute('INSERT INTO settings(key,value) VALUES(?,?)', (storage.PREFIX + value['session_id'], json.dumps(value)))
        db.execute('INSERT INTO settings(key,value) VALUES(?,?)', (storage.PREFIX + 'bad', '{broken'))
    with pytest.raises(ValueError, match='upload receipt index migration failed'):
        store.initialize()
    with store.db() as db:
        assert not db.execute('SELECT 1 FROM settings WHERE key=?', (storage.INDEX_MARKER,)).fetchone()
        assert json.loads(db.execute('SELECT value FROM settings WHERE key=?',
                          (storage.PREFIX + value['session_id'],)).fetchone()[0]) == value
