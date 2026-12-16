"""Offline publication index over saved report text and saved observation headers.

SQLite owns ranking/filtering; the shared stdlib parser has bounded raw-text
buffering. No Trace or new analysis is involved.
"""
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time

from .contracts import WorkbenchError
from .report_answers import ReportExcerpts, is_summary_question

NAME = 'report-query.sqlite3'
SCHEMA = 'codrax-report-query/1'
FINDING_BASE = 1_000_000_000
FRAME_IDENTITY = 'trace-vsync/1'
FRAME_CARD_IDENTITY = 'saved-frame-card/1'


def saved_vsync(value):
    """Only canonical integer identities, never numbers mined from cause text."""
    if isinstance(value,str) and re.fullmatch(r'[0-9]{1,19}',value):value=int(value)
    return value if type(value) is int and 0<=value<2**63 else None


def file_identity(path, *, shared=False):
    stat = Path(path).stat()
    identity = [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns]
    # Adding or pruning a hard link can change ctime on POSIX.
    if not shared:identity.append(stat.st_ctime_ns)
    return identity


def initialize(db):
    # Additive service metadata; ownership follows the artifact's existing lifecycle.
    db.execute('CREATE TABLE IF NOT EXISTS report_indexes(artifact_id TEXT PRIMARY KEY '
               'REFERENCES artifacts(id) ON DELETE CASCADE, identities TEXT NOT NULL)')


def seal(paths):
    identities={name:file_identity(path) for name,path in paths.items()}
    if 'analysis.json' in paths:
        from ..vnext.result_store import ResultReader
        try:payload=ResultReader(paths['analysis.json']).frame_payload
        except ValueError as error:raise WorkbenchError('artifact_changed',409) from error
        if payload is not None:
            identities[payload.name]=file_identity(payload,shared=True)
    return identities


def build(paths, hashes, *, check=lambda: None,destination=None):
    """Build beside published artifacts, atomically, outside catalog transactions."""
    from ..memory_observation import MemoryObservation
    from .report_query_session import tokens
    from .artifacts import _digest
    from ..vnext.result_store import ResultReader
    from . import report_cause_index as causes
    started = time.monotonic()
    obs=MemoryObservation('report_query_index',Path(paths['report.html']).parent.name,full=False,timing=True)
    obs.mark('start')
    before = seal(paths)
    report=Path(paths['report.html'])
    target = Path(destination) if destination is not None else report.parent/(report.stem+'-query')/NAME
    target.parent.mkdir(parents=True,exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='report-query-', suffix='.tmp', dir=str(target.parent))
    os.close(fd)
    db = None
    phase='sqlite_schema'
    try:
        db = sqlite3.connect(temporary)
        db.execute('PRAGMA cache_size=-2048')
        db.execute('PRAGMA temp_store=FILE')
        db.execute('CREATE TABLE metadata(name TEXT PRIMARY KEY, value TEXT NOT NULL)')
        db.execute('CREATE TABLE entries(ordinal INTEGER PRIMARY KEY, text TEXT NOT NULL, anchor TEXT NOT NULL, '
                   'observation_id TEXT, thread_id INTEGER, side TEXT, start_ns INTEGER, end_ns INTEGER, source_id TEXT, '
                   'vsync_id INTEGER, application TEXT)')
        db.execute('CREATE TABLE source_catalog(source_id TEXT,side TEXT NOT NULL,sha256 TEXT,trace_name TEXT,identity_kind TEXT,ambiguous INTEGER NOT NULL,PRIMARY KEY(source_id,side))')
        db.execute("CREATE VIRTUAL TABLE search USING fts5(terms, content='')")
        causes.initialize(db)
        def collect(ordinal, text, anchor, observation=None, thread=None, side=None, start=None, end=None, source=None, vsync=None, application=None):
            check()
            if len(text) > 1600: text = text[:1600]
            db.execute('INSERT INTO entries VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                       (ordinal, text, anchor[:256], observation, thread, side, start, end, source, vsync, application))
            db.execute('INSERT INTO search(rowid,terms) VALUES(?,?)', (ordinal, tokens(text)))
        excerpts = ReportExcerpts('', collector=collect)
        phase='report_text'
        import codecs
        decoder=codecs.getincrementaldecoder('utf-8')('replace')
        digest = hashlib.sha256()
        with Path(paths['report.html']).open('rb') as stream:
            for chunk in iter(lambda: stream.read(65536), b''):
                check(); digest.update(chunk); excerpts.feed(decoder.decode(chunk))
        excerpts.feed(decoder.decode(b'',final=True));excerpts.close();excerpts.flush()
        if digest.hexdigest() != hashes['report.html']: raise WorkbenchError('artifact_changed', 409)
        for ordinal, text in enumerate(excerpts.overview, 1): collect(-ordinal, text, '')
        obs.mark('schema_and_report_text')
        result_name = next((name for name in ('analysis.json', 'result.json') if name in paths), None)
        if result_name:
            phase='saved_observations'
            from .statistics import finding_problem
            from ..vnext.legacy_report_adapter import _scope, _frame_vsync
            from ..vnext.frame_card_records import display_row
            reader = ResultReader(paths[result_name])
            from .agent_queries import MAX_REPORT_BYTES
            if reader.size>MAX_REPORT_BYTES:
                from .report_findings import compact_overview
                phase='compact_overview'
                payload=json.dumps(compact_overview(reader,check),ensure_ascii=False,separators=(',',':'))
                db.execute('CREATE TABLE report_overview(payload TEXT NOT NULL)')
                db.execute('INSERT INTO report_overview VALUES(?)',(payload,))
                db.execute("INSERT INTO metadata VALUES('report_overview','1')")
                phase='saved_observations'
            for source in reader.iter_source_headers():
                check()
                identity=source.get('source_id');digest=source.get('sha256')
                if not isinstance(identity,str) or not identity:continue
                digest=digest if isinstance(digest,str) and re.fullmatch(r'[a-f0-9]{64}',digest) else None
                name=re.split(r'[/\\]',str(source.get('path') or ''))[-1][:256]
                # Conflicting saved identities remain unknown, never last-write-wins.
                side=source.get('side') if source.get('side') in ('target','baseline') else ''
                immutable=source.get('file_identity')
                kind=immutable.get('kind') if isinstance(immutable,dict) else 'content_sha256' if immutable is None else None
                kind=kind if isinstance(kind,str) and 1<=len(kind)<=128 else None
                db.execute('INSERT INTO source_catalog VALUES(?,?,?,?,?,0) ON CONFLICT(source_id,side) DO UPDATE '
                           'SET ambiguous=ambiguous OR sha256 IS NOT excluded.sha256 OR identity_kind IS NOT excluded.identity_kind',
                           (identity,side,digest,name,kind))
            from ..vnext.supply_breakdown import collect_frame, report_lines
            supply={}
            fields=('status','process_name','thread_name','states_ns','unknown_ns')
            # Search, cause bindings and replay identities need the saved
            # conclusions and markers, but never hydrate the timeline charts.
            for position, row in enumerate(reader.iter_findings(result_fields=fields,include_frame_trace=False)):
                check()
                if position >= FINDING_BASE: raise WorkbenchError('report_index_too_large', 413)
                observation = row.get('observation_id')
                thread = row.get('thread_id')
                # Do not invent a frame ordinal or a thread when the saved result has none.
                if not isinstance(observation, str) or not observation: continue
                start, end = row.get('start_ns'), row.get('end_ns')
                start = start if type(start) is int and 0 <= start < 2**63 else None
                end = end if type(end) is int and 0 <= end < 2**63 else None
                thread = thread if type(thread) is int and 0 <= thread < 2**63 else None
                # Final frame-page records intentionally compact the header.
                # Use the renderer's existing saved-card identity projection.
                identity_row=display_row(dict(completed_result_payload=row)) if isinstance(row.get('frame_card'),dict) else row
                scope = _scope(identity_row)
                vsync=saved_vsync(_frame_vsync(identity_row))
                source=row.get('source_id') if isinstance(row.get('source_id'),str) else None
                facts=row.get('result') or {}
                text = json.dumps(dict(observation_id=observation, source_id=source, thread_id=thread,
                    side=row.get('side'), start_ns=start, end_ns=end, vsync_id=vsync, interval='half_open',
                    metric_kind=row.get('metric_kind'), scope=scope,
                    primary_cause=finding_problem(row)[0],
                    saved_thread={key:facts[key] for key in fields if key in facts}), ensure_ascii=False, separators=(',', ':'))
                # Reuse the same path redaction as published report excerpts.
                text = re.sub(r'https?://\S+|[A-Za-z]:[\\/]\S+|(?:/[^\s/]+){2,}', '[路径省略]', text)
                application=re.sub(r'https?://\S+|[A-Za-z]:[\\/]\S+|(?:/[^\s/]+){2,}', '[路径省略]',scope['app_name'])
                collect(FINDING_BASE + position, text, '', observation, thread, row.get('side'), start, end, source, vsync, application)
                causes.add(db,FINDING_BASE+position,row,collect)
                collect_frame(supply,row)
            db.execute('CREATE TABLE supply_summary(line TEXT NOT NULL)')
            db.executemany('INSERT INTO supply_summary VALUES(?)',((line,) for line in report_lines(supply)))
            db.execute("INSERT INTO metadata VALUES('supply_summary','1')")
            obs.mark('saved_observations')
            if _digest(Path(paths[result_name])) != hashes[result_name]: raise WorkbenchError('artifact_changed', 409)
            obs.mark('verify_result')
        phase='index_commit'
        db.execute('CREATE INDEX entries_observation ON entries(observation_id,ordinal)')
        db.execute('CREATE INDEX entries_thread ON entries(thread_id,side,start_ns,end_ns,ordinal)')
        db.execute('CREATE INDEX entries_window ON entries(start_ns,end_ns,ordinal)')
        db.execute('CREATE INDEX entries_source_thread ON entries(source_id,thread_id,ordinal)')
        db.execute('CREATE INDEX entries_vsync ON entries(vsync_id,source_id,side,ordinal)')
        db.executemany('INSERT INTO metadata VALUES(?,?)', [('schema', SCHEMA), ('hashes', json.dumps(hashes, sort_keys=True))])
        db.execute('INSERT INTO metadata VALUES(?,?)',('frame_identity',FRAME_IDENTITY))
        db.execute('INSERT INTO metadata VALUES(?,?)',('frame_card_identity',FRAME_CARD_IDENTITY))
        db.execute('INSERT INTO metadata VALUES(?,?)',('cause_selection',causes.CAPABILITY))
        db.execute('INSERT INTO metadata VALUES(?,?)',('cause_bindings',causes.BINDING_CAPABILITY))
        db.execute('INSERT INTO metadata VALUES(?,?)',('displayed_first','1'))
        db.execute('INSERT INTO metadata VALUES(?,?)',('streamed_overview','1'))
        db.commit(); db.close(); db = None
        obs.mark('index_commit')
        if seal(paths) != before: raise WorkbenchError('artifact_changed', 409)
        check(); os.replace(temporary, target)
        identities = seal(dict(paths, **{NAME: target}))
        logging.getLogger(__name__).info('stage=report_query_index status=ready elapsed_seconds=%.3f index_bytes=%s',
                                        time.monotonic()-started, target.stat().st_size)
        digest=_digest(target)
        if seal(dict(paths, **{NAME:target}))!=identities:raise WorkbenchError('artifact_changed',409)
        return target, digest, identities
    except (OSError,sqlite3.DatabaseError,ValueError) as error:
        logging.getLogger(__name__).error('stage=report_query_index status=failed phase=%s error_type=%s elapsed_seconds=%.3f',
                                         phase,type(error).__name__,time.monotonic()-started)
        raise WorkbenchError('report_index_build_failed',503,
            message='报告检索索引构建失败（步骤：%s，原因：%s）；原始原因见任务日志。'%(phase,type(error).__name__)) from error
    finally:
        if db is not None: db.close()
        Path(temporary).unlink(missing_ok=True)


def source_paths(rows):
    return {row['name']: Path(row['path']) for row in rows if row['name'] in ('report.html', 'analysis.json', 'result.json', NAME)}


def refresh_restored_seals(store):
    """Offline full-backup restoration: verify hashes before trusting new file IDs."""
    from .artifacts import _controlled,_digest
    from .storage import encode
    with store.db() as db:
        jobs=[row[0] for row in db.execute("SELECT job_id FROM artifacts WHERE name=? AND state='published'",(NAME,))]
    for job in jobs:
        with store.db() as db:
            rows=[dict(row) for row in db.execute("SELECT * FROM artifacts WHERE job_id=? ORDER BY name",(job,))
                  if row['name'] in (NAME,'report.html','analysis.json','result.json')]
        if any(row['state']!='published' for row in rows):continue
        paths={row['name']:_controlled(store,row['project_id'],row['path']) for row in rows}
        before=seal(paths)
        for row in rows:
            if _digest(paths[row['name']])!=row['sha256']:raise WorkbenchError('artifact_changed',409)
            if row['name']=='analysis.json':
                from ..vnext.result_store import ResultReader
                ResultReader(paths[row['name']]).verify_frame_payload()
        if seal(paths)!=before:raise WorkbenchError('artifact_changed',409)
        with store.db(write=True) as db:
            current=[dict(row) for row in db.execute("SELECT * FROM artifacts WHERE job_id=? ORDER BY name",(job,)) if row['name'] in paths]
            if current!=rows:raise WorkbenchError('artifact_changed',409)
            index=next(row for row in rows if row['name']==NAME)
            db.execute('INSERT OR REPLACE INTO report_indexes VALUES(?,?)',(index['id'],encode(before)))


def backfill(store, job_id, *, check=lambda: None):
    """Explicit offline upgrade for existing reports, with publication revalidation."""
    if not isinstance(job_id,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',job_id):
        raise WorkbenchError('invalid_job')
    from contextlib import ExitStack
    from ..vnext.task_publication import PublicationGate
    from .worker import execution_workspace
    with ExitStack() as gates:
        gates.enter_context(PublicationGate(store.root/'result-transfers',job_id).hold())
        with store.db() as db:job=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
        if job and job['engine_run_id']:
            # Retention owns this existing run gate too. Do not let its sweep
            # remove the not-yet-registered temporary index of a completed run.
            gates.enter_context(PublicationGate(execution_workspace(store,job),job['engine_run_id']).hold())
        return _backfill(store,job_id,check=check)


def _backfill(store,job_id,*,check):
    from .artifacts import _controlled
    from .storage import identity, encode
    with store.db() as db:
        rows = [dict(row) for row in db.execute("SELECT * FROM artifacts WHERE job_id=? AND state='published' ORDER BY name", (job_id,))]
    sources = [row for row in rows if row['name'] in ('report.html', 'analysis.json', 'result.json')]
    paths = {row['name']: _controlled(store, row['project_id'], row['path']) for row in sources}
    if 'report.html' not in paths: raise WorkbenchError('artifact_unavailable', 404)
    if 'analysis.json' in paths:
        from ..vnext.result_store import ResultReader
        ResultReader(paths['analysis.json']).verify_frame_payload()
    path, digest, identities = build(paths, {row['name']: row['sha256'] for row in sources}, check=check)
    with store.db(write=True) as db:
        current = [dict(row) for row in db.execute("SELECT * FROM artifacts WHERE job_id=? AND state='published' ORDER BY name", (job_id,))]
        if current != rows: raise WorkbenchError('artifact_changed', 409)
        artifact_id = next((row['id'] for row in rows if row['name'] == NAME), identity('art'))
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access,sha256) VALUES(?,?,?,?,?,?,?,?) '
                   'ON CONFLICT(job_id,name) DO UPDATE SET path=excluded.path,sha256=excluded.sha256',
                   (artifact_id, job_id, sources[0]['project_id'], NAME, str(path), 'application/vnd.sqlite3', 'internal', digest))
        db.execute('INSERT OR REPLACE INTO report_indexes VALUES(?,?)', (artifact_id, encode(identities)))
    return path


def validate_filters(value):
    if value is None:return None
    allowed={'observation_id','source_id','vsync_id','application','thread_id','side','start_ns','end_ns','after','cause','contains','replay_threshold_ns','sample_terms'}
    if not isinstance(value,dict) or not value or set(value)-allowed:
        raise WorkbenchError('invalid_agent_query')
    for key,item in value.items():
        if key in ('observation_id','source_id','application','cause','contains','sample_terms'):
            valid=isinstance(item,str) and 1<=len(item)<=(2048 if key=='cause' else 256)
        elif key=='side':valid=item in ('target','baseline')
        else:valid=type(item) is int and (0<=item<2**63 if key!='after' else -1<=item<FINDING_BASE)
        if not valid:raise WorkbenchError('invalid_agent_query')
    if ('start_ns' in value)!=('end_ns' in value) or 'start_ns' in value and value['end_ns']<=value['start_ns']:
        raise WorkbenchError('invalid_agent_query')
    if 'replay_threshold_ns' in value and (value['replay_threshold_ns']<=0 or set(value)-{'replay_threshold_ns','observation_id','start_ns','end_ns'}):
        raise WorkbenchError('invalid_agent_query')
    if 'sample_terms' in value and (value.get('after')!=-1 or set(value)-{'sample_terms','after','side','application','thread_id','source_id','start_ns','end_ns'}):
        raise WorkbenchError('invalid_agent_query')
    return value


def _source_binding(db, source_id, side):
    source=db.execute('SELECT sha256,trace_name,ambiguous,identity_kind FROM source_catalog WHERE source_id=? '
        'AND side IN (?,?) ORDER BY side=? DESC LIMIT 1',(source_id,side or '','',side or '')).fetchone()
    identity=dict(kind=source[3],key=source[0]) if source and not source[2] and source[0] and source[3] else None
    return dict(source_identity=identity,trace_name=source[1] if source else None,
                source_sha256=source[0] if identity and source[3]=='content_sha256' else None)


def _trace_scope(db, path, requested, cache, cancelled, charge_read):
    """Read only positions already delivered by this report session, including embedded normal controls."""
    from ..vnext.result_store import ResultReader, ResultReadBudgetExceeded
    from ..vnext.operation_count_projection import operation_key
    from ..vnext.operation_summary_saved_frames import lookup_measurements, saved_pair_grade
    from ..vnext.summary_frame_review import project_frame_review, review_index
    from ..vnext.workbench_frame_handoff import _frame_domain
    from .agent_queries import MAX_REPORT_BYTES

    if not path:
        return dict(status='missing_saved_frames')
    reader=ResultReader(path,max_indexed_bytes=MAX_REPORT_BYTES,charge_read=charge_read)
    frames=cache.setdefault('frames',{})
    for identity,ordinal in requested.items():
        if cancelled():raise WorkbenchError('cancelled',409)
        if identity in frames:continue
        entries=db.execute('SELECT ordinal,vsync_id,source_id,side,thread_id,start_ns,end_ns,application '
                           'FROM entries WHERE observation_id=? LIMIT 2',(identity,)).fetchall()
        if len(entries)!=1 or entries[0][0]!=ordinal:
            return dict(status='ambiguous_observation',observation_id=identity)
        if reader.index_start is None:
            _,vsync,sid,side,tid,lo,hi,app=entries[0]
            frames[identity]=dict(observation_id=identity,vsync_id=vsync,source_id=sid,side=side,thread_id=tid,
                start_ns=lo,end_ns=hi,application=app,test_case=None,operation=None,match=dict(grade='unconfirmed',
                reason='旧结果仅可读取独立窗口，未取得操作复核。'),**_source_binding(db,sid,side))
            continue
        row=reader.finding_at(ordinal-FINDING_BASE,result_fields=(),evidence_paths=())
        if row['observation_id']!=identity:raise WorkbenchError('artifact_changed',409)
        app,case,operation=operation_key(row)
        card=row.get('frame_card') or {}
        if 'headers' not in cache:
            cache['headers']={(h.get('source_id'),h.get('side')):h
                              for h in reader.iter_source_headers(include_frame_context=True)}
        def bind(record,side,vsync,detail):
            scope=record.get('scope') or {}
            sid=record.get('source_id')
            binding=_source_binding(db,sid,side)
            header=cache['headers'].get((sid,side),{})
            # Older reports retained the shared-file key in sha256 but omitted its kind.
            digest=binding['source_sha256']
            if digest and 'file_identity' not in header and header.get('sha256')==digest:
                kind=cache['shared_files'].get((side,digest,header.get('path')))
                if kind:
                    binding.update(source_identity=dict(kind=kind,key=digest),source_sha256=None)
            source={'frame_platform':header.get('application_environment') if header.get('android_runtime_observed') else None}
            domain=_frame_domain(dict(scope=dict(scope,platform=scope.get('platform') or detail.get('platform'))),source)
            return dict(application=app,test_case=case,operation=operation,side=side,vsync_id=vsync,
                source_id=sid,thread_id=record.get('thread_id'),start_ns=record.get('start_ns'),end_ns=record.get('end_ns'),
                execution=scope.get('test_case_execution_id') or header.get('test_case_execution_id'),platform=domain,
                marker_start=scope.get('do_frame_start_ns'),marker_end=scope.get('do_frame_end_ns'),
                measurements=lookup_measurements(detail.get('analysis_results') or record.get('native_frame_explanations') or (),{}),
                metric_kind=record.get('metric_kind') or record.get('frame_status'),**binding)
        frame=bind(row,row['side'],entries[0][1],card.get('target') or {})
        frame['observation_id']=identity
        if row['side']=='target' and card:
            if 'reviews' not in cache:
                try:
                    cache['reviews']=review_index(reader.read(('overview',)).get('overview') or {})
                except ResultReadBudgetExceeded:
                    # A review may have withdrawn the saved peer. Keep only the original target.
                    cache['reviews']=None
            if cache['reviews'] is None:
                frame['match']=dict(grade='unconfirmed',reason='操作复核超出报告读取预算，仅可查独立窗口。')
                frames[identity]=frame
                continue
            card=project_frame_review(card,cache['reviews'])
        if row['side']=='target':
            match=card.get('baseline_match') or {}
            peer=card.get('baseline') or {}
            review=card.get('operation_frame_match') or {}
            grade=saved_pair_grade(match)
            if peer.get('correspondence_use')=='reference_only':
                grade='reference_only'
            if grade=='confirmed':
                candidates=review.get('candidates') or []
                if len(candidates)>1:
                    grade='comparable_group'
                elif not peer or (candidates and candidates[0].get('source_id')!=peer.get('source_id')):
                    grade='unconfirmed'
                else:
                    frame['peer']=dict(bind(peer,'baseline',peer.get('vsync_id'),peer),observation_id=identity+'/baseline',
                        paired_target_id=identity,baseline_observation_id=peer.get('observation_id'))
            frame['match']=dict(grade=grade,basis=review.get('basis'),reason=(match.get('reason') or '')[:300])
        frames[identity]=frame
    return dict(status='ready',frames={i:frames[i] for i in requested})


def query_published(store, job, report, question, excerpt_id='', filters=None, cancelled=lambda:False, authorize=None,
                    resolve_path=None, charge_read=None, *, compact=False,trace_frames=None,frame_cache=None):
    """Use the sealed report index and bounded saved finding offsets for review requests."""
    from .artifacts import artifact_path_resolver
    from . import report_cause_index as causes, report_replay_index as replay
    from ..vnext.result_store import ResultReadBudgetExceeded, ResultReader
    filters=validate_filters(filters)
    eligible_sources=[]
    with store.db() as catalog:
        rows=[dict(row) for row in catalog.execute("SELECT * FROM artifacts WHERE job_id=? ORDER BY name",(job['id'],))
              if row['name'] in (NAME,'report.html','analysis.json','result.json')]
        index=next((row for row in rows if row['name']==NAME),None)
        receipt=catalog.execute('SELECT identities FROM report_indexes WHERE artifact_id=?',(index['id'],)).fetchone() if index else None
        if trace_frames is not None and 'shared_files' not in frame_cache:
            from .dataset_roles import apply_role
            from ..source_identity import KIND
            request=json.loads(job['request'])
            datasets=set(request.get('dataset_ids') or ())
            if job.get('dataset_id'):datasets.add(job['dataset_id'])
            shared={}
            for asset in catalog.execute("""
                SELECT d.id, e.value->>'$.side', e.value->>'$.sha256', e.value->>'$.path'
                FROM datasets d, json_each(d.manifest,'$.entries') e
                WHERE d.project_id=? AND d.id IN (SELECT value FROM json_each(?))
                  AND e.value->>'$.file_identity.kind'=? AND e.value->>'$.kind'='trace'
                  AND e.value->>'$.file_identity.key'=e.value->>'$.sha256'
                  AND e.value->>'$.file_identity.path'=e.value->>'$.path'
            """,(job['project_id'],json.dumps(sorted(datasets)),KIND)):
                shared[apply_role(dict(side=asset[1]),request,asset[0])['side'],asset[2],asset[3]]=KIND
            frame_cache['shared_files']=shared
        if authorize and filters and ('sample_terms' in filters or 'replay_threshold_ns' in filters and 'observation_id' not in filters):
            from .dataset_roles import apply_role
            authorize(job['project_id'],'raw_trace.read')
            request=json.loads(job['request'])
            datasets=set(request.get('dataset_ids') or ())
            if job.get('dataset_id'):
                datasets.add(job['dataset_id'])
            for asset in catalog.execute("SELECT DISTINCT dataset_id,side,sha256 FROM assets WHERE project_id=? "
                    "AND dataset_id IN (SELECT value FROM json_each(?)) AND kind='trace' AND available=1 AND sha256 IS NOT NULL",
                    (job['project_id'],json.dumps(sorted(datasets)))):
                side=apply_role(dict(side=asset['side']),request,asset['dataset_id'])['side']
                eligible_sources.append((asset['sha256'],side))
    if not index:return None
    if not receipt or any(row['state']!='published' for row in rows):
        return dict(status='index_unavailable',job_id=job['id'],excerpts=[],message='报告索引未就绪，请先离线补建或恢复结果。')
    if next((row for row in rows if row['name']=='report.html'),None)!=dict(report):
        raise WorkbenchError('artifact_changed',409)
    if resolve_path is None:
        resolve_path=artifact_path_resolver(store,job['project_id'])
    paths={row['name']:resolve_path(row['path']) for row in rows}
    identities=json.loads(receipt['identities'])
    try:
        if seal(paths)!=identities:raise WorkbenchError('artifact_changed',409)
    except FileNotFoundError:raise WorkbenchError('artifact_changed',409) from None
    db=sqlite3.connect(paths[NAME].resolve().as_uri()+'?mode=ro&immutable=1',uri=True)
    deadline=time.monotonic()+2
    db.set_progress_handler(lambda:int(cancelled() or time.monotonic()>deadline),1000)
    try:
        db.execute('PRAGMA temp_store=MEMORY');db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA cache_size=-2048')
        metadata=dict(db.execute('SELECT name,value FROM metadata'))
        expected={row['name']:row['sha256'] for row in rows if row['name']!=NAME}
        if metadata.get('schema')!=SCHEMA or json.loads(metadata['hashes'])!=expected:
            raise WorkbenchError('artifact_changed',409)
        if trace_frames is not None:
            result=_trace_scope(db,paths.get('analysis.json') or paths.get('result.json'),trace_frames,
                                frame_cache,cancelled,charge_read)
            if seal(paths)!=identities:raise WorkbenchError('artifact_changed',409)
            return result
        if compact=='supply':
            if metadata.get('supply_summary')!='1':return None
            lines=[r[0] for r in db.execute('SELECT line FROM supply_summary ORDER BY rowid')]
            if seal(paths)!=identities:raise WorkbenchError('artifact_changed',409)
            return dict(status='ready',lines=lines)
        if compact:
            if metadata.get('report_overview')!='1':return None
            from .agent_queries import MAX_REPORT_BYTES
            row=db.execute('SELECT payload FROM report_overview WHERE length(CAST(payload AS BLOB))<=?',
                           (MAX_REPORT_BYTES,)).fetchone()
            if seal(paths)!=identities:raise WorkbenchError('artifact_changed',409)
            if row is None:return None
            return dict(status='ready',overview_data=json.loads(row[0]))
        frame_identity=metadata.get('frame_identity')==FRAME_IDENTITY
        threshold=(filters or {}).get('replay_threshold_ns')
        bounds=(filters['start_ns'],filters['end_ns']) if threshold and 'start_ns' in filters else ()
        memory_selection=bool(threshold and metadata.get('replay_hints')!='1')
        selection_scope=''
        if memory_selection:
            if not frame_identity:
                return dict(status='unavailable',job_id=job['id'],excerpts=[],message='旧索引缺少可追溯的帧身份，本次未扫描报告或 Trace。')
            db.execute('PRAGMA query_only=OFF')  # main is mode=ro&immutable; writable tables are TEMP in RAM.
            def resume_sql():
                nonlocal deadline
                deadline=time.monotonic()+2
            seed,selection_scope=replay.prepare(db,paths.get('analysis.json') or paths.get('result.json'),filters,bounds,
                                        eligible_sources,FINDING_BASE,cancelled,charge_read,resume_sql)
            db.execute('PRAGMA query_only=ON')
            deadline=time.monotonic()+2
        cause_selection=None
        if filters and 'cause' in filters and (metadata.get('cause_selection')!=causes.CAPABILITY
                or metadata.get('cause_bindings')!=causes.BINDING_CAPABILITY):
            return dict(status='index_upgrade_required',job_id=job['id'],excerpts=[],message='旧索引未保存根因关联或事件绑定，请离线补建；未启动MCP。')
        if filters and ('vsync_id' in filters or 'application' in filters) and not frame_identity:
            return dict(status='index_upgrade_required',job_id=job['id'],excerpts=[],
                message='该报告旧索引尚未保存vsync ID，请离线补建索引；未读取或重新分析Trace。')
        clauses=[];arguments=[]
        if excerpt_id:
            clauses.append('e.ordinal=?');arguments.append(int(excerpt_id.split(':')[1]))
        if filters:
            clauses.append('e.ordinal>=?');arguments.append(FINDING_BASE)
            clauses.append('e.ordinal<?');arguments.append(causes.CAUSE_BASE)
            for key in ('observation_id','source_id','vsync_id','application','thread_id','side'):
                if key in filters:clauses.append('e.'+key+'=?');arguments.append(filters[key])
            if 'contains' in filters:
                clauses.append('instr(e.text,?)>0')
                arguments.append(filters['contains'])
            if threshold and 'observation_id' not in filters:
                clauses.append('e.ordinal=?');arguments.append(seed if memory_selection else replay.seed_ordinal(db,threshold,bounds,eligible_sources))
            if 'start_ns' in filters and not threshold:
                if 'sample_terms' in filters:
                    clauses.extend(('e.start_ns>=?','e.end_ns<=?'));arguments.extend((filters['start_ns'],filters['end_ns']))
                else:
                    clauses.extend(('e.start_ns<?','e.end_ns>?'));arguments.extend((filters['end_ns'],filters['start_ns']))
            if 'after' in filters:
                clauses.append('e.ordinal>?');arguments.append(FINDING_BASE+filters['after'])
            if 'cause' in filters:
                cause_selection,selected=causes.select(db,filters['cause'],question,clauses,arguments,
                    automatic=not {'vsync_id','observation_id','after'}.intersection(filters))
                if cause_selection.get('status')=='not_found' and 'after' in filters:
                    return dict(status='not_found',job_id=job['id'],excerpts=[],
                                message='未命中已绑定的根因。可用 filters.contains 在帧文本中检索线索，核实命中内容和范围。')
                if 'status' in cause_selection:return dict(cause_selection,job_id=job['id'])
                if 'after' in filters:
                    cause_selection['method']='saved_candidates'
                clauses.append('e.ordinal IN (SELECT frame_ordinal FROM causes WHERE cause_key=?)')
                arguments.append(cause_selection['cause_key'])
                if selected:clauses.append('e.ordinal=?');arguments.append(selected[0])
        columns='e.ordinal,e.text,e.anchor'
        sample_basis=None
        exploratory_frame=None
        if filters and 'sample_terms' in filters:
            if not frame_identity:
                return dict(status='index_upgrade_required',job_id=job['id'],excerpts=[],message='现有索引缺少可核验的帧身份。')
            clauses.extend(('e.vsync_id IS NOT NULL','e.thread_id IS NOT NULL','e.end_ns>e.start_ns',
                '(e.source_id,e.side) IN (SELECT s.source_id,s.side FROM source_catalog s JOIN json_each(?) a '
                "ON s.sha256=json_extract(a.value,'$[0]') AND s.side=json_extract(a.value,'$[1]') WHERE s.ambiguous=0)"))
            arguments.append(json.dumps(eligible_sources))
            where=' AND '.join(clauses)
            terms=sorted(ReportExcerpts(filters['sample_terms']).terms)
            match=' OR '.join('"'+term+'"' for term in terms)
            found=db.execute('SELECT '+columns+' FROM search JOIN entries e ON e.ordinal=search.rowid WHERE '+where+
                ' AND search MATCH ? ORDER BY rank,e.ordinal LIMIT 3',(*arguments,match)).fetchall() if match else []
            sample_basis='indexed_terms' if found else 'exploratory'
            if not found:
                sample=db.execute('SELECT '+columns+',e.observation_id,e.end_ns-e.start_ns FROM entries e WHERE '+where+
                                  ' ORDER BY e.ordinal LIMIT 3',arguments).fetchall()
                if sample:
                    # max retains the first ordinal when two sampled windows have equal duration.
                    _,_,_,observation_id,duration_ns=max(sample,key=lambda row:row[4])
                    exploratory_frame=dict(observation_id=observation_id,duration_ns=duration_ns)
                found=[row[:3] for row in sample]
        elif not excerpt_id and not filters:
            terms=sorted(ReportExcerpts(question).terms)[:64]
            match=' OR '.join('"'+term.replace('"','""')+'"' for term in terms)
            found=db.execute('SELECT '+columns+' FROM search JOIN entries e ON e.ordinal=search.rowid '
                'WHERE search MATCH ? ORDER BY rank LIMIT 25',(match,)).fetchall() if match else []
            overview=db.execute('SELECT '+columns+' FROM entries e WHERE ordinal<0 ORDER BY ordinal DESC LIMIT 12').fetchall()
            if is_summary_question(question):found=overview+found
            elif not found:
                return dict(status='no_match',job_id=job['id'],excerpts=[],message='精简索引未命中，可用 read_report 的 search 查报告原文。')
        else:
            found=db.execute('SELECT '+columns+' FROM entries e WHERE '+' AND '.join(clauses)+' ORDER BY e.ordinal LIMIT 25',arguments).fetchall()
        unique={row[0]:row for row in found}
        found=list(unique.values())
        if not found and filters and 'vsync_id' in filters and metadata.get('frame_card_identity')!=FRAME_CARD_IDENTITY:
            return dict(status='index_upgrade_required',job_id=job['id'],excerpts=[],
                message='该任务使用旧版帧身份索引，当前ID未命中。请维护人员用reindex-report仅升级此任务的查询索引；无需重新分析Trace。')
        page_size=12 if cause_selection and filters and 'after' in filters else 24
        frame_rows=found[:page_size]
        if cause_selection:
            extra=[]
            for ordinal,_,_ in frame_rows[:12]:
                extra.extend(db.execute('SELECT x.ordinal,x.text,x.anchor FROM causes c JOIN entries x ON x.ordinal=c.excerpt_ordinal '
                    'WHERE c.frame_ordinal=? AND c.cause_key=?',(ordinal,cause_selection['cause_key'])).fetchall())
            citation_rows=(frame_rows[:12]+extra)[:24]
        else:citation_rows=frame_rows
        excerpts=[dict(reference=i,text=text,anchor=anchor,excerpt_id=report['sha256']+':'+str(ordinal))
                  for i,(ordinal,text,anchor) in enumerate(citation_rows,1)]
        observations=[]
        # Page identities come from indexed columns, independently of the
        # bounded preview text (which may end in the middle of a JSON field).
        candidates = []
        if filters and 'after' in filters and frame_identity and frame_rows:
            ordinals = [row[0] for row in frame_rows]
            by_ordinal=dict(db.execute('SELECT ordinal,observation_id FROM entries WHERE ordinal IN ('
                                      + ','.join('?' for _ in ordinals) + ')',ordinals))
            candidates = [dict(observation_id=by_ordinal[ordinal],excerpt_id=report['sha256']+':'+str(ordinal))
                          for ordinal in ordinals if by_ordinal[ordinal]]
        include_observations=frame_identity and filters and ('vsync_id' in filters or 'observation_id' in filters or 'cause' in filters or threshold)
        replay_selection=None
        if threshold:
            replay_selection=replay.select(db,frame_rows[0][0],threshold,bounds) if len(frame_rows)==1 else dict(
                status='unavailable',frames=[],source_integrity_status=None,reason='已保存的回调中未能唯一定位具备充分调度线索的种子。')
            if selection_scope:
                replay_selection['selection_scope']=selection_scope
                if not frame_rows or replay_selection['status']!='ready':
                    return dict(status='unavailable',job_id=job['id'],excerpts=[],message=selection_scope+'已读取的种子线索不足。')
                if not replay_selection['frames']:
                    replay_selection['reason']=selection_scope+'已读取记录中缺少可比帧。'
        if include_observations:
            # Identity is separate from the bounded/truncated display excerpt.
            for ordinal,_,_ in frame_rows:
                row=db.execute('SELECT observation_id,vsync_id,source_id,thread_id,side,start_ns,end_ns,application '
                               'FROM entries WHERE ordinal=?',(ordinal,)).fetchone()
                observations.append(dict(zip(('observation_id','vsync_id','source_id','thread_id','side','start_ns','end_ns',
                    'application'),row),interval='half_open',timestamp_unit='ns',clock='original_trace',
                    excerpt_id=report['sha256']+':'+str(ordinal),**_source_binding(db,row[2],row[4])))
                if memory_selection or metadata.get('frame_callbacks')=='1':
                    callback=db.execute('SELECT start_ns,end_ns,platform,operation_start_us,operation_end_us FROM frame_callbacks WHERE ordinal=?',(ordinal,)).fetchone()
                    if callback:
                        observations[-1]['callback']=dict(zip(('start_ns','end_ns','platform','operation_start_us','operation_end_us'),callback))
                if metadata.get('cause_bindings')==causes.BINDING_CAPABILITY:
                    condition=' AND c.cause_key=?' if cause_selection else ''
                    parameters=(ordinal,cause_selection['cause_key']) if cause_selection else (ordinal,)
                    binding=db.execute('SELECT c.cause_key,c.title,c.label,b.roots,c.excerpt_ordinal,b.incomplete FROM causes c '
                        'JOIN cause_bindings b USING(frame_ordinal,cause_key) WHERE c.frame_ordinal=?'+condition+
                        ' ORDER BY c.excerpt_ordinal LIMIT 1',parameters).fetchone()
                    if binding:
                        observations[-1]['cause_scope']=dict(cause_key=binding[0],title=binding[1],label=binding[2],
                            event_roots=json.loads(binding[3]),roots_incomplete=bool(binding[5]),
                            excerpt_id=report['sha256']+':'+str(binding[4] if cause_selection else ordinal))
    except ResultReadBudgetExceeded as error:
        return dict(status='unavailable',job_id=job['id'],excerpts=[],message=str(error))
    except sqlite3.OperationalError as error:
        if 'interrupted' in str(error):
            if cancelled():raise WorkbenchError('cancelled',409) from error
            return dict(status='query_budget_exceeded',job_id=job['id'],excerpts=[],message='索引查询达到2秒预算，请指定帧、线程或更小时间窗。')
        raise WorkbenchError('report_index_unavailable',503,message='报告索引查询失败，请检查索引产物。') from error
    except (sqlite3.DatabaseError,ValueError,KeyError,TypeError) as error:
        raise WorkbenchError('report_index_invalid',503,message='报告索引格式或元数据无效，请离线核验索引产物。') from error
    finally:db.close()
    # Historical compact cards had a placeholder in their indexed preview.
    result_path=paths.get('analysis.json') or paths.get('result.json')
    if result_path and metadata.get('displayed_first')!='1':
        pending={ordinal:excerpt for (ordinal,text,_),excerpt in zip(citation_rows,excerpts)
                 if FINDING_BASE<=ordinal<causes.CAUSE_BASE and '"primary_cause":"原因待确认"' in text}
        if pending:
            from .statistics import finding_problem
            from .agent_queries import MAX_REPORT_BYTES
            try:
                reader=ResultReader(result_path,max_indexed_bytes=MAX_REPORT_BYTES,charge_read=charge_read)
                if reader.index_start is not None:
                    for ordinal,item in pending.items():
                        if cancelled():raise WorkbenchError('cancelled',409)
                        row=reader.finding_at(ordinal-FINDING_BASE,result_fields=(),evidence_paths=())
                        if row.get('frame_card'):
                            label=re.sub(r'https?://\S+|[A-Za-z]:[\\/]\S+|(?:/[^\s/]+){2,}', '[路径省略]',finding_problem(row)[0])
                            item['text']=item['text'].replace('"primary_cause":"原因待确认"',
                                '"primary_cause":'+json.dumps(label,ensure_ascii=False),1)[:1600]
            except ResultReadBudgetExceeded:
                return dict(status='budget_exceeded',job_id=job['id'],excerpts=[],message='帧卡读取达到预算，请缩小查询范围。')
    with store.db() as catalog:
        current=[dict(row) for row in catalog.execute("SELECT * FROM artifacts WHERE job_id=? ORDER BY name",(job['id'],))
                 if row['name'] in paths]
    if current!=rows or seal(paths)!=identities:raise WorkbenchError('artifact_changed',409)
    return dict(status='ready',job_id=job['id'],sha256=report['sha256'],excerpts=excerpts,question=question[-2048:],
        **({'overview_index_legacy':True} if metadata.get('streamed_overview')!='1' else {}),
        **({'observations':observations} if include_observations else {}),
        **({'replay_selection':replay_selection} if replay_selection is not None else {}),
        **({'frame_selection':cause_selection} if cause_selection else {}),
        **({'sample_basis':sample_basis} if sample_basis else {}),
        **({'exploratory_frame':exploratory_frame} if exploratory_frame else {}),
        **({'frame_candidates':candidates} if filters and 'after' in filters else {}),
        truncated=len(found)>page_size,next_after=frame_rows[-1][0]-FINDING_BASE if filters and len(found)>page_size else None,
        scope='Indexed published text and saved analyzed observations only. Half-open windows; stored order. '
              'Missing threads/frames are unknown; no new Trace analysis or aggregate recomputation.')
