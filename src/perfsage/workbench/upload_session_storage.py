"""Indexed upload receipt storage; HTTP views and byte publication stay separate."""
import json

PREFIX = 'http-upload:'
INDEX_MARKER = 'http-upload-scope-index/1'
DEFAULT_CHUNK_SIZE = 4 * 1024 * 1024


def compact(value, chunk_size=DEFAULT_CHUNK_SIZE):
    """Keep terminal idempotency metadata without a full consecutive chunk list."""
    received = value.get('received')
    if value.get('status') != 'completed' or not isinstance(received, list):
        return value
    count = (value['size'] + chunk_size - 1) // chunk_size
    if len(received) != count or any(type(item) is not int or item != i for i, item in enumerate(received)):
        return value
    return dict(value, received=dict(schema='complete-chunks/1', count=count, chunk_size=chunk_size))


def expand(value):
    received = value.get('received')
    if isinstance(received, list):
        return value
    if (not isinstance(received, dict) or set(received) != {'schema', 'count', 'chunk_size'}
            or received['schema'] != 'complete-chunks/1' or value.get('status') != 'completed'):
        raise ValueError('unsupported upload chunk receipt encoding')
    count, size = received['count'], received['chunk_size']
    if (type(count) is not int or type(size) is not int or size <= 0 or count < 0
            or count != (value['size'] + size - 1) // size):
        raise ValueError('invalid completed upload chunk count')
    return dict(value, received=list(range(count)))


def index_receipt(db, key, value):
    db.execute('INSERT OR REPLACE INTO http_upload_sessions(session_id,project_id,creator,status) VALUES(?,?,?,?)',
               (key[len(PREFIX):], value['project_id'], value['creator'], value['status']))


def initialize(db):
    """Run once before service admission, inside Store's durable transaction."""
    db.execute('CREATE TABLE IF NOT EXISTS http_upload_sessions('
               'session_id TEXT PRIMARY KEY,project_id TEXT NOT NULL,creator TEXT NOT NULL,status TEXT NOT NULL)')
    db.execute('CREATE INDEX IF NOT EXISTS http_upload_scope ON http_upload_sessions(project_id,status,creator)')
    if db.execute('SELECT 1 FROM settings WHERE key=?', (INDEX_MARKER,)).fetchone():
        return
    # Streaming backfill: never retain the historical JSON population in RAM.
    for key, payload in db.execute("SELECT key,value FROM settings WHERE key LIKE 'http-upload:%'"):
        try:
            value = json.loads(payload)
            index_receipt(db, key, value)
            packed = compact(value)
            if packed is not value:
                db.execute('UPDATE settings SET value=? WHERE key=?',
                           (json.dumps(packed, ensure_ascii=False, separators=(',', ':'), allow_nan=False), key))
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError('upload receipt index migration failed for ' + key) from error
    db.execute('INSERT INTO settings(key,value) VALUES(?,?)', (INDEX_MARKER, '1'))


def restore_legacy(db):
    """Offline rollback: restore old receipt views before starting old code."""
    if db.execute('PRAGMA user_version').fetchone()[0] in (7,8,9):
        from .version_trace_receipts import restore_legacy as restore_version_traces
        restore_version_traces(db)
    if db.execute('PRAGMA user_version').fetchone()[0] != 6:
        raise ValueError('upload receipt rollback requires service schema 6')
    restored = 0
    for key, payload in db.execute("SELECT key,value FROM settings WHERE key LIKE 'http-upload:%'"):
        value = json.loads(payload)
        if isinstance(value.get('received'), dict):
            value = expand(value)
            db.execute('UPDATE settings SET value=? WHERE key=?',
                       (json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False), key))
            restored += 1
    db.execute('DELETE FROM settings WHERE key=?', (INDEX_MARKER,))
    db.execute('DELETE FROM http_upload_sessions')
    db.execute('PRAGMA user_version=5')
    return restored
