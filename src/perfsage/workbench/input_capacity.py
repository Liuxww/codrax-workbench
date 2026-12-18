"""Transactional input quota projection and durable byte reservations.

SQLite owns admission. Filesystem census is restricted to migration/recovery;
normal reserve/publish never scans the project's files or asset population.
"""
import os
from pathlib import Path
import stat
import shutil
import logging
from time import monotonic

from .contracts import WorkbenchError

GROWTH_BYTES=8*1024*1024
TABLES=('input_capacity_refs','input_capacity_reservations','input_capacity_paths','input_capacity_projects','input_capacity_dataset_state')
TRIGGERS=('icap_project','icap_path_insert','icap_path_update','icap_path_delete',
          'icap_reserve_insert','icap_reserve_update','icap_reserve_delete',
          'icap_ref_insert','icap_ref_update','icap_ref_delete',
          'icap_asset_insert','icap_asset_update','icap_asset_delete','icap_dataset_status','icap_dataset_insert','icap_dataset_request')


def key(path):
    value=str(Path(path))
    return value.casefold() if os.name=='nt' else value


def functions(db):
    # Triggers are used by every asset writer, not just UploadSink.
    db.create_function('codrax_path_key',1,key,deterministic=True)
    db.create_function('codrax_path_parent',1,lambda p:key(Path(p).parent),deterministic=True)
    def disk_bytes(path):
        try:
            info=Path(path).stat()
            return info.st_size if stat.S_ISREG(info.st_mode) else 0
        except FileNotFoundError:return 0
    db.create_function('codrax_disk_bytes',1,disk_bytes)


def _quote(db,value):return db.execute('SELECT quote(?)',(str(value),)).fetchone()[0]


def initialize(db,root,*,rebuild=False,physical_root=None):
    if not rebuild and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='input_capacity_projects'").fetchone():
        return
    started=monotonic()
    logging.getLogger(__name__).warning('stage=input_capacity_migration status=started rebuild=%s',rebuild)
    for name in TRIGGERS:db.execute('DROP TRIGGER IF EXISTS '+name)
    if rebuild:
        for name in TABLES:db.execute('DROP TABLE IF EXISTS '+name)
    db.execute('CREATE TABLE input_capacity_projects(project_id TEXT PRIMARY KEY REFERENCES projects(id),'
               'upload_dir TEXT NOT NULL,used_bytes INTEGER NOT NULL DEFAULT 0 CHECK(used_bytes>=0),'
               'reserved_bytes INTEGER NOT NULL DEFAULT 0 CHECK(reserved_bytes>=0),'
               'available_files INTEGER NOT NULL DEFAULT 0 CHECK(available_files>=0))')
    db.execute('CREATE TABLE input_capacity_dataset_state(dataset_id TEXT PRIMARY KEY REFERENCES datasets(id) ON DELETE CASCADE,'
               'missing_inputs INTEGER NOT NULL)')
    missing="COALESCE(json_array_length(json_extract(NEW.request,'$.input_reconciliation.missing_asset_ids')),0)>0"
    db.execute(f'CREATE TRIGGER icap_dataset_insert AFTER INSERT ON datasets BEGIN '
               f'INSERT INTO input_capacity_dataset_state VALUES(NEW.id,{missing}); END')
    db.execute(f'CREATE TRIGGER icap_dataset_request AFTER UPDATE OF request ON datasets WHEN NEW.request!=OLD.request BEGIN '
               f'UPDATE input_capacity_dataset_state SET missing_inputs={missing} WHERE dataset_id=NEW.id; END')
    db.execute("INSERT INTO input_capacity_dataset_state SELECT id,COALESCE(json_array_length(json_extract(request,'$.input_reconciliation.missing_asset_ids')),0)>0 FROM datasets")
    db.execute('CREATE TABLE input_capacity_paths(project_id TEXT NOT NULL,path TEXT NOT NULL,'
               'disk_bytes INTEGER NOT NULL DEFAULT 0 CHECK(disk_bytes>=0),'
               'asset_bytes INTEGER NOT NULL DEFAULT 0 CHECK(asset_bytes>=0),PRIMARY KEY(project_id,path))')
    db.execute('CREATE TABLE input_capacity_reservations(part_path TEXT PRIMARY KEY,project_id TEXT NOT NULL,'
               'destination TEXT,bytes INTEGER NOT NULL CHECK(bytes>=0),owner_pid INTEGER,owner_identity TEXT,'
               'persistent INTEGER NOT NULL DEFAULT 1,cleanup_path TEXT,cleanup_requested INTEGER NOT NULL DEFAULT 0,'
               'external_owner INTEGER NOT NULL DEFAULT 0,external_group INTEGER)')
    db.execute('CREATE INDEX input_capacity_path_name ON input_capacity_paths(path)')
    db.execute('CREATE INDEX input_capacity_reservation_project ON input_capacity_reservations(project_id)')
    db.execute('CREATE TABLE input_capacity_refs(asset_id TEXT PRIMARY KEY,dataset_id TEXT NOT NULL,'
               'project_id TEXT NOT NULL,path TEXT NOT NULL,size INTEGER NOT NULL,local INTEGER NOT NULL,'
               'managed INTEGER NOT NULL,available INTEGER NOT NULL,charged INTEGER NOT NULL)')
    db.execute('CREATE INDEX input_capacity_ref_path ON input_capacity_refs(project_id,path,charged DESC)')
    db.execute('CREATE INDEX input_capacity_ref_dataset ON input_capacity_refs(dataset_id)')
    db.execute('CREATE INDEX input_capacity_ref_name ON input_capacity_refs(path)')
    prefix=_quote(db,key(Path(root)/'projects')+os.sep);suffix=_quote(db,os.sep+'uploads')
    db.execute(f'''CREATE TRIGGER icap_project AFTER INSERT ON projects BEGIN
        INSERT INTO input_capacity_projects(project_id,upload_dir) VALUES(NEW.id,codrax_path_key({prefix}||NEW.id||{suffix})); END''')
    for event,body in (
        ('insert','used_bytes=used_bytes+MAX(NEW.disk_bytes,NEW.asset_bytes)'),
        ('update','used_bytes=used_bytes+MAX(NEW.disk_bytes,NEW.asset_bytes)-MAX(OLD.disk_bytes,OLD.asset_bytes)'),
        ('delete','used_bytes=used_bytes-MAX(OLD.disk_bytes,OLD.asset_bytes)')):
        ref='OLD' if event=='delete' else 'NEW'
        db.execute(f'CREATE TRIGGER icap_path_{event} AFTER {event.upper()} ON input_capacity_paths BEGIN '
                   f'UPDATE input_capacity_projects SET {body} WHERE project_id={ref}.project_id; END')
    for event,body in (('insert','reserved_bytes=reserved_bytes+NEW.bytes'),
                       ('update','reserved_bytes=reserved_bytes+NEW.bytes-OLD.bytes'),
                       ('delete','reserved_bytes=reserved_bytes-OLD.bytes')):
        ref='OLD' if event=='delete' else 'NEW'
        db.execute(f'CREATE TRIGGER icap_reserve_{event} AFTER {event.upper()} ON input_capacity_reservations BEGIN '
                   f'UPDATE input_capacity_projects SET {body} WHERE project_id={ref}.project_id; END')
    def refresh(ref):
        return f'''INSERT OR IGNORE INTO input_capacity_paths(project_id,path) VALUES({ref}.project_id,{ref}.path);
            UPDATE input_capacity_paths SET asset_bytes=COALESCE((SELECT charged FROM input_capacity_refs
            WHERE project_id={ref}.project_id AND path={ref}.path ORDER BY charged DESC LIMIT 1),0)
            WHERE project_id={ref}.project_id AND path={ref}.path;'''
    for event in ('insert','update','delete'):
        body=(refresh('OLD') if event in ('delete','update') else '')+(refresh('NEW') if event in ('insert','update') else '')
        db.execute(f'CREATE TRIGGER icap_ref_{event} AFTER {event.upper()} ON input_capacity_refs BEGIN {body} END')
    eligible="(NEW.available=1 OR d.status IN ('deleting','deletion_failed','cleanup_pending')) AND d.status!='cleaned'"
    managed='codrax_path_parent(NEW.storage_path)=p.upload_dir'
    def asset_body(*,updating=False):
        physical_change=' AND (OLD.storage_path!=NEW.storage_path OR OLD.size!=NEW.size)' if updating else ''
        return f'''INSERT OR IGNORE INTO input_capacity_paths(project_id,path) VALUES(NEW.project_id,codrax_path_key(NEW.storage_path));
            UPDATE input_capacity_paths SET disk_bytes=MAX(disk_bytes,NEW.size)
            WHERE project_id=NEW.project_id AND path=codrax_path_key(NEW.storage_path) AND NEW.root_id IS NULL
            AND codrax_path_parent(NEW.storage_path)=(SELECT upload_dir FROM input_capacity_projects WHERE project_id=NEW.project_id){physical_change};
            INSERT INTO input_capacity_refs(asset_id,dataset_id,project_id,path,size,local,managed,available,charged)
            SELECT NEW.id,NEW.dataset_id,NEW.project_id,codrax_path_key(NEW.storage_path),NEW.size,NEW.root_id IS NULL,
            {managed},NEW.available,CASE WHEN NEW.root_id IS NULL AND NOT ({managed}) AND {eligible} THEN NEW.size ELSE 0 END
            FROM datasets d JOIN input_capacity_projects p ON p.project_id=NEW.project_id WHERE d.id=NEW.dataset_id;'''
    db.execute('CREATE TRIGGER icap_asset_insert AFTER INSERT ON assets BEGIN '+asset_body()+
               'UPDATE input_capacity_projects SET available_files=available_files+(NEW.available=1) WHERE project_id=NEW.project_id; END')
    db.execute('CREATE TRIGGER icap_asset_update AFTER UPDATE OF storage_path,size,root_id,available,project_id,dataset_id ON assets BEGIN '
               'UPDATE input_capacity_paths SET disk_bytes=codrax_disk_bytes(OLD.storage_path) '
               'WHERE project_id=OLD.project_id AND path=codrax_path_key(OLD.storage_path) AND disk_bytes>0 '
               'AND OLD.storage_path!=NEW.storage_path; '
               'DELETE FROM input_capacity_refs WHERE asset_id=OLD.id; '+asset_body(updating=True)+
               'UPDATE input_capacity_paths SET disk_bytes=codrax_disk_bytes(NEW.storage_path) '
               'WHERE project_id=NEW.project_id AND path=codrax_path_key(NEW.storage_path) AND disk_bytes>0 '
               'AND (OLD.size!=NEW.size OR OLD.storage_path!=NEW.storage_path); '
               'UPDATE input_capacity_projects SET available_files=available_files-(OLD.available=1) WHERE project_id=OLD.project_id; '
               'UPDATE input_capacity_projects SET available_files=available_files+(NEW.available=1) WHERE project_id=NEW.project_id; END')
    db.execute('CREATE TRIGGER icap_asset_delete AFTER DELETE ON assets BEGIN '
               'DELETE FROM input_capacity_refs WHERE asset_id=OLD.id; '
               'UPDATE input_capacity_projects SET available_files=available_files-(OLD.available=1) WHERE project_id=OLD.project_id; END')
    db.execute('''CREATE TRIGGER icap_dataset_status AFTER UPDATE OF status ON datasets WHEN NEW.status!=OLD.status BEGIN
        UPDATE input_capacity_refs SET charged=CASE WHEN local=1 AND managed=0 AND NEW.status!='cleaned'
        AND (available=1 OR NEW.status IN ('deleting','deletion_failed','cleanup_pending')) THEN size ELSE 0 END
        WHERE dataset_id=NEW.id; END''')
    for project in db.execute('SELECT id FROM projects').fetchall():
        pid=project[0];directory=Path(root)/'projects'/pid/'uploads'
        db.execute('INSERT INTO input_capacity_projects(project_id,upload_dir,available_files) VALUES(?,?,?)',
                   (pid,key(directory),db.execute('SELECT COUNT(*) FROM assets WHERE project_id=? AND available=1',(pid,)).fetchone()[0]))
    # Backfill ref projections without inventing physical bytes for missing uploads.
    logging.getLogger(__name__).warning('stage=input_capacity_migration phase=asset_projection status=started')
    db.execute('''INSERT INTO input_capacity_refs
        SELECT a.id,a.dataset_id,a.project_id,codrax_path_key(a.storage_path),a.size,a.root_id IS NULL,
        codrax_path_parent(a.storage_path)=p.upload_dir,a.available,
        CASE WHEN a.root_id IS NULL AND codrax_path_parent(a.storage_path)!=p.upload_dir AND d.status!='cleaned'
        AND (a.available=1 OR d.status IN ('deleting','deletion_failed','cleanup_pending')) THEN a.size ELSE 0 END
        FROM assets a JOIN datasets d ON d.id=a.dataset_id JOIN input_capacity_projects p ON p.project_id=a.project_id''')
    logging.getLogger(__name__).warning('stage=input_capacity_migration phase=asset_projection status=completed elapsed_s=%.3f',monotonic()-started)
    source_root=Path(physical_root or root)
    for project in db.execute('SELECT project_id,upload_dir FROM input_capacity_projects').fetchall():
        directory=source_root/'projects'/project['project_id']/'uploads'
        if not directory.is_dir():continue
        files={entry.name:entry.stat() for entry in directory.iterdir() if entry.is_file()}
        for name,info in files.items():
            if name.endswith(('.capacity.json','.capacity.writing','.capacity.cancelled')):continue
            target=Path(root)/'projects'/project['project_id']/'uploads'/name
            sidecar=directory/(name+'.capacity.json')
            if name.endswith('.part') and sidecar.is_file():
                promised=int(sidecar.read_text(encoding='ascii'))
                if promised<1:raise ValueError('invalid legacy download capacity reservation: '+str(sidecar))
                db.execute('INSERT INTO input_capacity_reservations(part_path,project_id,bytes) VALUES(?,?,?)',
                           (key(target),project['project_id'],max(info.st_size,promised)))
            elif stat.S_ISREG(info.st_mode):
                db.execute('INSERT INTO input_capacity_paths(project_id,path,disk_bytes) VALUES(?,?,?) '
                           'ON CONFLICT(project_id,path) DO UPDATE SET disk_bytes=excluded.disk_bytes',
                           (project['project_id'],key(target),info.st_size))
        logging.getLogger(__name__).warning('stage=input_capacity_migration phase=filesystem_census project_id=%s scanned_files=%s elapsed_s=%.3f',
                                           project['project_id'],len(files),monotonic()-started)
    mismatch=db.execute('''SELECT p.project_id FROM input_capacity_projects p WHERE
        p.used_bytes!=COALESCE((SELECT SUM(MAX(disk_bytes,asset_bytes)) FROM input_capacity_paths WHERE project_id=p.project_id),0)
        OR p.reserved_bytes!=COALESCE((SELECT SUM(bytes) FROM input_capacity_reservations WHERE project_id=p.project_id),0)
        OR p.available_files!=(SELECT COUNT(*) FROM assets WHERE project_id=p.project_id AND available=1) LIMIT 1''').fetchone()
    if mismatch:raise ValueError('input capacity migration counter mismatch: '+mismatch[0])
    logging.getLogger(__name__).warning('stage=input_capacity_migration status=completed elapsed_s=%.3f',monotonic()-started)


def snapshot(db,project):
    row=db.execute('SELECT * FROM input_capacity_projects WHERE project_id=?',(project,)).fetchone()
    if row is None:raise WorkbenchError('resource_not_found',404)
    return row


def reserve(db,project,part,destination,amount,limit,*,owner_pid=None,owner_identity=None,persistent=False,cleanup_path=None):
    prior=db.execute('SELECT bytes,project_id FROM input_capacity_reservations WHERE part_path=?',(key(part),)).fetchone()
    if prior and prior['project_id']!=project:raise WorkbenchError('input_changed',409)
    old=prior['bytes'] if prior else 0
    amount=max(amount,old);delta=amount-old
    state=snapshot(db,project)
    if state['used_bytes']+state['reserved_bytes']+delta>limit:raise WorkbenchError('capacity_exceeded',507)
    db.execute('INSERT INTO input_capacity_reservations(part_path,project_id,destination,bytes,owner_pid,owner_identity,persistent,cleanup_path) VALUES(?,?,?,?,?,?,?,?) '
               'ON CONFLICT(part_path) DO UPDATE SET destination=excluded.destination,bytes=excluded.bytes,'
               'owner_pid=excluded.owner_pid,owner_identity=excluded.owner_identity,persistent=excluded.persistent,cleanup_path=excluded.cleanup_path',
               (key(part),project,key(destination),amount,owner_pid,owner_identity,int(persistent),key(cleanup_path) if cleanup_path else None))
    return amount


def check(db,project,limit,*,extra=0):
    state=snapshot(db,project)
    if state['used_bytes']+state['reserved_bytes']+extra>limit:raise WorkbenchError('capacity_exceeded',507)


def consume(db,part,minimum):
    changed=db.execute('DELETE FROM input_capacity_reservations WHERE part_path=? AND bytes>=? AND external_owner=0 AND cleanup_requested=0',
                       (key(part),minimum)).rowcount
    if changed!=1:raise WorkbenchError('input_changed',409)


def release(db,path):
    """Only after confirmed removal, including a bounded owned directory tree."""
    value=key(path);prefix=value+os.sep
    upper=prefix[:-1]+chr(ord(os.sep)+1)
    db.execute('UPDATE input_capacity_paths SET disk_bytes=0 WHERE path=? OR (path>=? AND path<?)',
               (value,prefix,upper))
    db.execute('DELETE FROM input_capacity_reservations WHERE part_path=? OR (part_path>=? AND part_path<?)',
               (value,prefix,upper))


def forget_removed(store,paths):
    paths=list(paths)
    if not paths:return
    with store.db(write=True) as db:
        for path in paths:release(db,path)


def request_cleanup(store,path):
    import sqlite3
    from .storage import is_write_admission_timeout
    marker_error=None
    try:mark_cancelled(path)
    except OSError as exc:marker_error=exc
    try:
        with store.db(write=True,write_wait_seconds=0) as db:
            db.execute('UPDATE input_capacity_reservations SET cleanup_requested=1 WHERE part_path=?',(key(path),))
    except sqlite3.OperationalError as exc:
        if not is_write_admission_timeout(exc):raise
        if marker_error is not None:raise marker_error from exc


def cancellation_marker(path):return Path(str(path)+'.capacity.cancelled')


def mark_cancelled(path):
    marker=cancellation_marker(path)
    try:
        with marker.open('xb'):pass
    except FileExistsError:
        info=marker.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size:raise WorkbenchError('input_changed',409)


def refund_removed_part(store,part):
    """Never make cancellation wait behind the writer it is cancelling.

    A zero-byte, owned marker proves the stream was closed if SQL is busy.
    Recovery applies the refund later; until then the promise remains charged.
    """
    import sqlite3
    from .storage import is_write_admission_timeout
    marker=cancellation_marker(part)
    with store.db() as db:
        if not db.execute('SELECT 1 FROM input_capacity_reservations WHERE part_path=?',(key(part),)).fetchone():
            marker.unlink(missing_ok=True)
            return
    mark_cancelled(part)
    try:
        with store.db(write=True,write_wait_seconds=0) as db:release(db,part)
    except sqlite3.OperationalError as exc:
        if not is_write_admission_timeout(exc):raise
        logging.getLogger(__name__).warning('stage=input_capacity_cleanup status=refund_pending part=%s',part)
        return
    marker.unlink(missing_ok=True)


def external_alive(row):
    from .processes import process_identity
    import psutil
    try:
        identity=process_identity(row['owner_pid']) if row['owner_pid'] else None
        if identity and (not row['owner_identity'] or identity==row['owner_identity']):return True
        if row['external_group'] and os.name!='nt':
            try:os.killpg(row['external_group'],0);return True
            except ProcessLookupError:pass
        return False
    except (OSError,psutil.Error):return True  # Unknown ownership cannot release bytes.


def recover_stopped_writers(store,project=None,*,maintenance=None):
    """Use the existing process identity; never expire live owners by age.

    Persistent HTTP/legacy promises survive restart. Ephemeral crashed download
    and ZIP owners are cleaned before their allocation is returned.
    """
    from .processes import process_alive
    import psutil
    from .inputs import resolve_relative
    with store.db() as db:
        rows=[dict(row) for row in db.execute('SELECT * FROM input_capacity_reservations'+(' WHERE project_id=?' if project else ''),
                                             (project,) if project else ())]
    for row in rows:
        directory=(store.root/'projects'/row['project_id']/'uploads').absolute()
        try:
            marker=cancellation_marker(row['part_path'])
            cancelled=marker.is_file() and marker.stat().st_size==0
            if maintenance and row['owner_pid'] and (not row['owner_identity'] or
                    process_alive(row['owner_pid'],row['owner_identity'])):
                maintenance.skip('uploads','live_writer')
                continue
            if row['persistent'] and not row['cleanup_requested'] and not cancelled and row['external_owner']!=2:
                if maintenance:maintenance.skip('uploads','resumable_upload')
                continue
            if row['external_owner']==2:
                if cancelled or not external_alive(row):
                    import logging
                    logging.getLogger(__name__).warning('stage=input_capacity_recovery status=external_owner_unconfirmed part=%s',row['part_path'])
                continue
            if row['external_owner'] and external_alive(row):continue
            if not row['cleanup_requested'] and not cancelled:
                if row['owner_pid'] and not row['owner_identity']:continue
                if process_alive(row['owner_pid'],row['owner_identity']):continue
            targets=[Path(p) for p in (row['part_path'],row['destination'],row['cleanup_path']) if p]
            for path in targets:
                if key(path.parent)!=key(directory):raise ValueError('capacity recovery target escaped upload directory')
                if path.exists():resolve_relative(directory,path.name)
            with store.db() as db:
                current=db.execute('SELECT * FROM input_capacity_reservations WHERE part_path=?',(row['part_path'],)).fetchone()
                if not current or dict(current)!=row:continue
                for path in targets:
                    if db.execute('SELECT 1 FROM input_capacity_refs WHERE path=? LIMIT 1',(key(path),)).fetchone():
                        raise ValueError('capacity recovery target is already registered')
                    if path.is_dir() and db.execute('SELECT 1 FROM input_capacity_refs WHERE path>=? AND path<? LIMIT 1',
                        (key(path)+os.sep,key(path)+chr(ord(os.sep)+1))).fetchone():
                        raise ValueError('capacity recovery tree contains registered assets')
            if maintenance:
                from ..result_retention import _owned_files
                files=[p for path in targets if path.exists() for p in _owned_files(directory,path) if p.is_file()]
                if not files or max(p.stat().st_mtime for p in files)>maintenance.now-86400:
                    maintenance.skip('uploads','recent_or_empty')
                    continue
                size=sum(p.stat().st_size for p in files)
                if not maintenance.plan('uploads',files):continue
            for path in targets:
                if row['cleanup_path'] and key(path)==row['cleanup_path']:
                    if not path.name.startswith('zip-'):raise ValueError('unowned capacity recovery tree')
                    if path.exists():shutil.rmtree(path)
                else:path.unlink(missing_ok=True)
            with store.db(write=True) as db:
                current=db.execute('SELECT * FROM input_capacity_reservations WHERE part_path=?',(row['part_path'],)).fetchone()
                if current and dict(current)==row:
                    release(db,row['part_path'])
                    for path in targets:release(db,path)
            marker.unlink(missing_ok=True)
            if maintenance:maintenance.done('uploads',len(files),size)
        except (OSError,ValueError,WorkbenchError,psutil.Error):
            import logging
            if maintenance:maintenance.errors['uploads']+=1
            logging.getLogger(__name__).exception('stage=input_capacity_recovery status=cleanup_pending part=%s',row['part_path'])


def restore_legacy(db):
    """Offline rollback to schema 7. Stop every writer before exporting promises."""
    version=db.execute('PRAGMA user_version').fetchone()[0]
    if version not in (8,9):raise ValueError('capacity rollback requires schema 8 or 9')
    for row in db.execute('SELECT * FROM input_capacity_reservations'):
        path=Path(row['part_path'])
        parent=snapshot(db,row['project_id'])['upload_dir']
        if key(path.parent)!=parent:raise ValueError('reservation escaped managed upload directory')
        from .deletion_safety import safe_target
        safe_target(path,Path(parent))
        if path.is_file() and row['bytes']>0:
            sidecar=safe_target(path.with_name(path.name+'.capacity.json'),Path(parent))
            sidecar.write_text(str(row['bytes']),encoding='ascii')
    for name in TRIGGERS:db.execute('DROP TRIGGER IF EXISTS '+name)
    for name in TABLES:db.execute('DROP TABLE '+name)
    if version==9:db.execute('DROP TABLE dataset_manifest_summaries')
    db.execute('PRAGMA user_version=7')
