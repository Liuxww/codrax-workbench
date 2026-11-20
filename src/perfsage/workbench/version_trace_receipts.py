"""Indexed completion receipts for traces downloaded by the analysis lifecycle.

The frozen dataset request remains the selection, not an append-only journal.
Legacy completions remain readable until an explicit offline rollback/migration.
"""
import json


def initialize(db):
    db.execute('CREATE TABLE IF NOT EXISTS version_trace_receipts('
               'dataset_id TEXT NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,'
               'object_key TEXT NOT NULL,asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE,'
               'context_key TEXT,verification TEXT,PRIMARY KEY(dataset_id,object_key))')
    db.execute('CREATE INDEX IF NOT EXISTS version_trace_receipt_asset ON version_trace_receipts(asset_id)')


def find(db, dataset_id, key):
    return db.execute('SELECT a.* FROM version_trace_receipts r JOIN assets a ON a.id=r.asset_id '
                      'WHERE r.dataset_id=? AND r.object_key=?', (dataset_id,key)).fetchone()


def register(db, dataset_id, key, asset_id, context, verification):
    # Replacement is permitted only after the previous bytes became unavailable.
    prior=find(db,dataset_id,key)
    if prior and prior['available']:
        from .contracts import WorkbenchError
        raise WorkbenchError('input_changed',409,retryable=True)
    db.execute('INSERT INTO version_trace_receipts(dataset_id,object_key,asset_id,context_key,verification) '
               'VALUES(?,?,?,?,?) ON CONFLICT(dataset_id,object_key) DO UPDATE SET '
               'asset_id=excluded.asset_id,context_key=excluded.context_key,verification=excluded.verification',
               (dataset_id,key,asset_id,context,verification))


def restore_legacy(db):
    """Offline, transactional downgrade after stopping all service workers."""
    from .storage import encode
    if db.execute('PRAGMA user_version').fetchone()[0] in (8,9):
        from .input_capacity import restore_legacy as restore_capacity
        restore_capacity(db)
    if db.execute('PRAGMA user_version').fetchone()[0]!=7:
        raise ValueError('version trace receipt rollback requires service schema 7')
    count=0
    for row in db.execute('SELECT id,request FROM datasets WHERE id IN '
                          '(SELECT dataset_id FROM version_trace_receipts)'):
        request=json.loads(row['request'])
        receipts=list(db.execute('SELECT r.*,a.side,a.kind FROM version_trace_receipts r '
                                 'JOIN assets a ON a.id=r.asset_id WHERE r.dataset_id=? ORDER BY r.rowid', (row['id'],)))
        assets={receipt['asset_id'] for receipt in receipts}
        sources=[source for source in request.get('sources',[]) if source.get('asset_id') not in assets]
        for receipt in receipts:
            source=dict(asset_id=receipt['asset_id'],side=receipt['side'],kind=receipt['kind'])
            if receipt['context_key'] is not None:source['context_key']=receipt['context_key']
            sources.append(source)
            request.setdefault('version_completed',{})[receipt['object_key']]=receipt['asset_id']
            if receipt['verification'] is not None:
                request.setdefault('version_verification',{})[receipt['object_key']]=receipt['verification']
            count+=1
        request['sources']=sources
        db.execute('UPDATE datasets SET request=? WHERE id=?',(encode(request),row['id']))
    db.execute('DROP TABLE version_trace_receipts')
    db.execute('PRAGMA user_version=6')
    return count
