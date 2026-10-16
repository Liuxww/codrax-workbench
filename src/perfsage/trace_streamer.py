"""Official SYS parsing and a bounded SQLite fact-index adapter.

No analysis decisions live here. SQLite row IDs are evidence references, not
physical source-line numbers. Missing exported event payloads stay unavailable.
"""
import hashlib
from collections import defaultdict
from functools import lru_cache
from contextlib import closing
from bisect import bisect_right
import json
import math
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import uuid
from .parse_admission import admit as admit_parser, settings as parser_admission_settings


VERSION = 'official-sqlite/3-async-span-provenance'


def _function_name(name):
    from .sys_trace import _semantic_marker
    marker=_semantic_marker('print','B|0|'+name)
    return marker['name'] if marker else name


def _has_exported_events(database):
    tables={row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for table in ('thread_state','callstack','instant','sched_slice','measure'):
        if table in tables and database.execute('SELECT 1 FROM '+table+' LIMIT 1').fetchone():return True
    return False


class TraceStreamerError(ValueError):
    """Official execution/export failure eligible for the native reader."""


def _execution_error(message,log,command,started,stage,exception):
    """Carry bounded diagnostics into the retained task log before cache cleanup."""
    try:
        with log.open('rb') as stream:
            stream.seek(max(0,log.stat().st_size-16384))
            tail=stream.read(16384).decode('utf-8','replace').replace('\r','\n')
        lines=[line.strip() for line in tail.splitlines() if line.strip() and not line.startswith('LoadingFile:')]
        output='\n'.join(lines)[-4096:]
    except OSError:output=''
    diagnostic=dict(stage=stage,error_type=type(exception).__name__,
        error_message=str(exception)[:1024],
        exit_code=getattr(exception,'returncode',None),errno=getattr(exception,'errno',None),
        elapsed_seconds=round(time.monotonic()-started,3),command=command,
        cwd=str(Path(command[0]).parent),output_tail=output)
    error=TraceStreamerError(message+'; diagnostics='+json.dumps(diagnostic,ensure_ascii=True)+'; log: '+str(log))
    error.diagnostic=diagnostic
    return error


def validate_config(config=None):
    value=dict(config or {})
    value.setdefault('enabled', bool(value.get('executable')))
    if not isinstance(value['enabled'],bool):
        raise ValueError('trace_streamer.enabled must be boolean')
    threads=value.get('parser_threads',1);timeout=value.get('timeout_seconds',1800)
    if isinstance(threads,bool) or not isinstance(threads,int) or not 1<=threads<=16:
        raise ValueError('trace_streamer.parser_threads must be between 1 and 16')
    if isinstance(timeout,bool) or not isinstance(timeout,(float,int)) or not math.isfinite(timeout) or timeout<=0:
        raise ValueError('trace_streamer.timeout_seconds must be positive and finite')
    executable(value)
    return value


def executable(config=None):
    config = config or {}
    if not config.get('enabled', bool(config.get('executable'))):
        return None
    configured = config.get('executable') or os.environ.get('PERFSAGE_TRACE_STREAMER')
    if configured:
        path = Path(configured).expanduser().resolve()
        if not path.is_file():
            raise ValueError('trace_streamer executable does not exist: '+str(path))
        return path
    name = ('trace_streamer_windows.exe' if sys.platform == 'win32' else
            'trace_streamer_mac' if sys.platform == 'darwin' else 'trace_streamer_linux')
    path = Path(__file__).resolve().parents[2]/'tools'/'trace_streamer'/name
    return path if path.is_file() else None


def identity(config=None):
    tool = executable(config)
    if tool is None:
        return None
    adjacent=tool.parent/'config'/'config.json'
    stat=tool.stat(); config_stat=adjacent.stat() if adjacent.is_file() else None
    return _tool_identity(str(tool),stat.st_size,stat.st_mtime_ns,
                          (config_stat.st_size,config_stat.st_mtime_ns) if config_stat else None)


@lru_cache(maxsize=8)
def _tool_identity(path, size, modified, configuration_stat):
    tool=Path(path);digest = hashlib.sha256()
    with tool.open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            digest.update(block)
    # The official tool loads its adjacent parsing configuration.
    adjacent = tool.parent/'config'/'config.json'
    if adjacent.is_file():
        digest.update(adjacent.read_bytes())
    return [VERSION, str(tool), digest.hexdigest()]


def prepare(source, digest, directory, config=None, max_bytes=None):
    """Serialize equal exports even when frame/startup cache keys differ."""
    from .stage_cache_vnext import StageCache
    config=validate_config(config)
    source=Path(source).resolve()
    if max_bytes is not None and source.stat().st_size>max_bytes:
        raise ValueError('trace byte budget exceeded')
    directory=Path(directory).resolve();directory.mkdir(parents=True,exist_ok=True)
    def valid(value):
        try:
            stat=Path(value['path']).stat()
            if [stat.st_size,stat.st_mtime_ns]!=value['identity']:return False
            with closing(sqlite3.connect(Path(value['path']).as_uri()+'?mode=ro',uri=True)) as db:
                return _has_exported_events(db)
        except (OSError,KeyError,TypeError,sqlite3.Error):return False
    def export():
        path=_export(source,digest,directory,config,max_bytes)
        stat=path.stat()
        return dict(path=str(path),identity=[stat.st_size,stat.st_mtime_ns])
    timeout=float(config.get('timeout_seconds',1800))
    cache=StageCache(directory/'exports.sqlite',value_validator=valid,
                     lease_wait_seconds=timeout+120,lease_stale_seconds=timeout+120)
    from .sys_filemap import identity as filemap_identity
    result=cache.run('official_export',VERSION,dict(source=digest,tool=identity(config),filemap=filemap_identity()),export)
    return Path(result.value['path'])


def _export(source, digest, directory, config=None, max_bytes=None):
    policy=parser_admission_settings(directory,config)
    if policy.get('_held'):return _export_admitted(source,digest,directory,config,max_bytes)
    with admit_parser(source,policy):
        return _export_admitted(source,digest,directory,config,max_bytes)


def _export_admitted(source, digest, directory, config=None, max_bytes=None):
    from .vnext.phase_progress import PhaseProgress
    config = config or {}
    tool = executable(config)
    if tool is None:
        raise ValueError('official Trace Streamer is not installed')
    source = Path(source).resolve()
    before = source.stat()
    if max_bytes is not None and before.st_size > max_bytes:
        raise ValueError('trace byte budget exceeded')
    threads = int(config.get('parser_threads', 1))
    timeout = float(config.get('timeout_seconds', 1800))
    if not 1 <= threads <= 16 or timeout <= 0:
        raise ValueError('invalid trace_streamer parser_threads or timeout_seconds')
    from .sys_filemap import identity as filemap_identity
    key = hashlib.sha256(json.dumps([digest, identity(config),filemap_identity()], sort_keys=True).encode()).hexdigest()
    directory = Path(directory).resolve(); directory.mkdir(parents=True, exist_ok=True)
    path = directory/(key+'.db')
    temporary = directory/(key+'.'+uuid.uuid4().hex+'.tmp.db')
    log = directory/(key+'.log')
    # Some Windows builds reject deep backslash-form task paths as missing
    # while accepting the same file with forward slashes. Avoid the tool's
    # path escaping/length limitation at the subprocess boundary. Keep POSIX paths
    # unchanged (a backslash can be a literal filename character there).
    source_argument=source.as_posix() if sys.platform=='win32' else str(source)
    output_argument=temporary.as_posix() if sys.platform=='win32' else str(temporary)
    command=[str(tool),source_argument,'-e',output_argument]
    # The distributed Linux tool does not accept the Windows -tn option.
    # Batch concurrency is still controlled by PerfSage's Trace workers.
    if sys.platform=='win32':command.extend(['-tn',str(threads)])
    # The official executable disables diagnostic messages by default. This is
    # logging only: parser options, budgets and facts remain unchanged.
    command.extend(['-l','E'])
    started=time.monotonic()
    try:
        with log.open('wb') as output:
            try:
                with PhaseProgress('official_execute',current_file=source.name,worker_pid=os.getpid(),
                                   timeout_seconds=timeout):
                    subprocess.run(command,
                                   cwd=str(tool.parent), stdout=output, stderr=subprocess.STDOUT,
                                   timeout=timeout, check=True)
            except subprocess.CalledProcessError as exc:
                output.flush()
                raise _execution_error('Trace Streamer failed (exit %s)'%exc.returncode,log,command,started,'execute',exc) from exc
            except (subprocess.TimeoutExpired, OSError) as exc:
                output.flush()
                raise _execution_error('Trace Streamer execution failed',log,command,started,'execute',exc) from exc
        after = source.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise ValueError('Trace changed during official parsing')
        try:
            with PhaseProgress('official_validate',current_file=source.name,worker_pid=os.getpid()):
                with TraceStreamerIndex(temporary):
                    pass
        except (ValueError, sqlite3.Error) as exc:
            raise _execution_error('Trace Streamer export is invalid',log,command,started,'validate_export',exc) from exc
        # Derived indexes only; official rows and identifiers remain untouched.
        with PhaseProgress('official_index',current_file=source.name,worker_pid=os.getpid()) as progress, closing(sqlite3.connect(str(temporary))) as database:
            database.execute('BEGIN')
            for statement in (
                'CREATE INDEX ps_callstack_time ON callstack(ts)',
                'CREATE INDEX ps_callstack_name ON callstack(name)',
                'CREATE INDEX ps_callstack_id ON callstack(id)',
                'CREATE INDEX ps_state_time ON thread_state(ts)',
                'CREATE INDEX ps_state_tid_time ON thread_state(tid,ts,id)',
                'CREATE INDEX ps_args_set ON args(argset)',
                'CREATE INDEX ps_instant_time ON instant(ts)',
                'CREATE INDEX ps_thread_itid ON thread(itid)'):
                progress.update(index=statement.split()[2])
                database.execute(statement)
            database.commit()
        # Supplement only payloads the official export omits. This private
        # transaction never contends with task/progress database writers.
        from .sys_filemap import supplement_database
        with PhaseProgress('native_filemap',current_file=source.name,worker_pid=os.getpid()) as progress, closing(sqlite3.connect(str(temporary))) as database:
            progress.update(**supplement_database(source,database))
            database.commit()
        after=source.stat()
        if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
            raise ValueError('Trace changed during official filemap supplementation')
        os.replace(str(temporary), str(path))
        return path
    finally:
        if temporary.exists():
            temporary.unlink()
        sidecar=Path(str(temporary)+'.ohos.ts')
        if sidecar.exists():sidecar.unlink()


def open_fact_index(raw, windows=None, *, text_index_factory=None, reuse_supply=False):
    if raw.get('_fact_index_kind') == 'trace_streamer':
        if not cached_snapshot_valid(raw):
            raise ValueError('official SQLite dependency is missing or changed')
        columns=None
        if reuse_supply:
            path=Path(raw['_compact_index_path']).resolve();stat=path.stat()
            identity=(str(path),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns)
            cached=raw.get('_official_supply_columns')
            if cached is None or cached[0]!=identity:
                cached=(identity,{})
                raw['_official_supply_columns']=cached
            columns=cached[1]
        return TraceStreamerIndex(raw['_compact_index_path'], windows,supply_columns=columns)
    from .native_trace import CompactTraceIndex
    return (text_index_factory or CompactTraceIndex)(raw['_compact_index_path'])


def cached_snapshot_valid(raw):
    if isinstance(raw,dict) and raw.get('_native_fact_path'):
        try:
            stat=Path(raw['_native_fact_path']).stat()
            return [stat.st_size,stat.st_mtime_ns]==raw.get('_native_fact_identity')
        except OSError:return False
    if not isinstance(raw,dict) or raw.get('_fact_index_kind')!='trace_streamer':
        return True
    try:
        stat=Path(raw['_compact_index_path']).stat()
        if [stat.st_size,stat.st_mtime_ns]!=raw.get('_fact_index_identity'):return False
        return _valid_export_cached(str(Path(raw['_compact_index_path']).resolve()),stat.st_size,stat.st_mtime_ns)
    except (OSError,KeyError,sqlite3.Error):
        return False


@lru_cache(maxsize=128)
def _valid_export_cached(path,size,modified):
    with closing(sqlite3.connect(Path(path).as_uri()+'?mode=ro',uri=True)) as db:
        return _has_exported_events(db)


class TraceStreamerIndex:
    """Narrow index contract shared with the compact text reader."""
    def __init__(self, path, windows=None, *, supply_columns=None):
        self.path = Path(path).resolve()
        self.windows = windows
        self._window_union_input = None
        self._window_union = ()
        self._supply_columns={} if supply_columns is None else supply_columns
        self._owns_supply_columns=supply_columns is None
        self._closed=False
        self._supply_queries={}
        # Names repeat across slices and queries, but dynamic names must not
        # grow a cache proportional to the entire Trace.
        self._semantic_name = lru_cache(maxsize=4096)(_function_name)
        self.db = sqlite3.connect(self.path.as_uri()+'?mode=ro', uri=True)
        try:
            tables = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {'thread', 'process', 'thread_state', 'callstack', 'trace_range'} <= tables:
                raise ValueError('unsupported Trace Streamer database schema')
            self.tables = tables
            self._threads = list(self.db.execute('SELECT itid,tid,name,ipid FROM thread'))
            self._processes = dict(self.db.execute('SELECT ipid,pid FROM process'))
            self._process_names={}
            if 'name' in {row[1] for row in self.db.execute('PRAGMA table_info(process)')}:
                recorded=defaultdict(set)
                for pid,name in self.db.execute('SELECT pid,name FROM process'):
                    if name and str(name).strip():recorded[str(pid)].add(str(name).strip())
                self._process_names={pid:next(iter(names)) if len(names)==1 else ''
                                     for pid,names in recorded.items()}
            self.parsed_events = (self.db.execute("SELECT coalesce(sum(count),0) FROM stat WHERE stat_type='received'").fetchone()[0]
                                  if 'stat' in tables else 0)
            self.parsed_lines = 0
            self.quality_issues = (self.db.execute("SELECT coalesce(sum(count),0) FROM stat WHERE stat_type IN ('data_lost','invalid_data')").fetchone()[0]
                                   if 'stat' in tables else 0)
            self.bounds = self.db.execute('SELECT start_ts,end_ts FROM trace_range LIMIT 1').fetchone()
            if not self.bounds or self.bounds[1] <= self.bounds[0]:
                raise ValueError('invalid official Trace time range')
            if not _has_exported_events(self.db):
                raise TraceStreamerError('Trace Streamer exported no usable events')
        except Exception:
            self.db.close(); raise

    def __enter__(self): return self
    def __exit__(self, *args): self.close()
    def close(self):
        self.db.close()
        self._closed=True
        if self._owns_supply_columns:self._supply_columns.clear()
    def thread_names(self): return {str(tid): (name or '').strip() for _,tid,name,_ in self._threads}
    def thread_process_ids(self):
        return {str(tid): self._processes.get(ipid) for _,tid,_,ipid in self._threads}

    def process_names(self):return dict(self._process_names)

    def thread_process_candidates(self):
        """Retain recorded compatibility identities instead of losing duplicate TIDs."""
        from collections import defaultdict
        identities=defaultdict(set)
        for _,tid,_,ipid in self._threads:
            pid=self._processes.get(ipid)
            if pid is not None:identities[str(tid)].add(int(pid))
        return {tid:sorted(pids) for tid,pids in identities.items() if len(pids)>1}

    def _range(self, ts='ts', dur='dur'):
        if not self.windows: return '', []
        windows=tuple((left,right) for left,right in self.windows)
        if windows!=self._window_union_input:
            merged=[]
            for left,right in sorted(windows):
                if right<=left:raise ValueError('query intervals must have positive duration')
                if merged and left<=merged[-1][1]:
                    merged[-1]=(merged[-1][0],max(right,merged[-1][1]))
                else:merged.append((left,right))
            self._window_union_input=windows
            self._window_union=tuple(merged)
        conditions=[]; values=[]
        for left,right in self._window_union:
            conditions.append('('+ts+' < ? AND '+ts+' + '+dur+' > ?)')
            values.extend((right,left))
        # Avoid SQLite expression-depth limits for population query unions.
        # The common semantic projector still filters the exact window union.
        if len(conditions)>64:
            return ' AND '+ts+' < ? AND '+ts+' + '+dur+' > ?', [self._window_union[-1][1],self._window_union[0][0]]
        return ' AND ('+' OR '.join(conditions)+')', values

    def function_catalog(self):
        return [dict(name_offset=name,name=name,count=count,total_duration_ns=total,
                     max_duration_ns=maximum,first_start_ns=first,last_end_ns=last)
                for name,count,total,maximum,first,last in self.db.execute(
                    'SELECT name,count(*),sum(dur),max(dur),min(ts),max(ts+dur) FROM callstack '
                    'WHERE dur>0 AND dur<9223372036854775807 GROUP BY name')]

    def _functions(self, names=None, limit=None, *, selector=None):
        clause, values = self._range('c.ts','c.dur')
        if names is not None:
            if not names: return
            clause += ' AND c.name IN ('+','.join('?' for _ in names)+')'; values.extend(names)
        if selector:clause+=' AND c.name IN (SELECT name FROM temp.'+selector+')'
        query = ('SELECT c.id,c.parent_id,c.name,c.ts,c.dur,t.tid,c.cookie,t.ipid FROM callstack c '+
                 'JOIN thread t ON t.itid=c.callid WHERE c.dur>0 AND c.dur<9223372036854775807'+
                 clause+' ORDER BY c.ts,c.id')
        if limit is not None: query += ' LIMIT '+str(int(limit))
        for row_id,parent,name,start,duration,tid,cookie,ipid in self.db.execute(query,values):
            yield dict(id=row_id,parent_id=None if cookie is not None or parent in (None,4294967295) else parent,
                       function_name=self._semantic_name(name),start_ns=start,end_ns=start+duration,
                       owner_tid=tid,finish_tid=None if cookie is not None else tid,
                       begin_line=row_id,end_line=row_id,async_marker=cookie is not None,
                       cookie=cookie,async_source_kind='official_callstack_materialized_span' if cookie is not None else None,
                       async_exact_name=name if cookie is not None else None,
                       source_ref_kind='sqlite_callstack_row_id',
                       process_id=self._processes.get(ipid))

    def select_functions(self, names, fallback_limit=0):
        names = sorted(names)
        if not names: return list(self._functions(limit=fallback_limit)) if fallback_limit else []
        if len(names)<=400:return list(self._functions(names))
        legacy_keys=any(not isinstance(name,str) for name in names) or len(set(names))!=len(names)
        indexed=False
        if not legacy_keys:
            plan=list(self.db.execute('EXPLAIN QUERY PLAN SELECT id FROM callstack WHERE dur>0 AND dur<9223372036854775807 AND name=?',(names[0],)))
            indexed=any('SEARCH' in row[3].upper() and 'NAME=?' in row[3].upper() for row in plan)
            if not indexed:
                schema=self.db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='callstack'").fetchone()
                legacy_keys=bool(schema and 'COLLATE' in str(schema[0]).upper())
        if indexed or legacy_keys:
            # Indexed exports already avoid full scans. Preserve their faster
            # grouped lookup rather than paying for another selector table.
            return sorted([row for offset in range(0,len(names),400)
                           for row in self._functions(names[offset:offset+400])],
                          key=lambda row:(row['start_ns'],row['id']))
        # The exported DB stays read-only. A private selector in this connection
        # removes repeated full scans and SQLite's parameter-count limit.
        # Repeated input keys retain the original IN-bucket semantics above.
        selector='perfsage_functions_'+uuid.uuid4().hex
        self.db.execute('SAVEPOINT '+selector)
        try:
            self.db.execute('CREATE TEMP TABLE '+selector+'(name PRIMARY KEY) WITHOUT ROWID')
            self.db.executemany('INSERT INTO temp.'+selector+' VALUES(?)',((name,) for name in names))
            rows=list(self._functions(selector=selector))
            self.db.execute('DROP TABLE temp.'+selector)
            return rows
        except BaseException:
            self.db.execute('ROLLBACK TO '+selector)
            raise
        finally:self.db.execute('RELEASE '+selector)
    def iter_functions(self): return self._functions()

    def iter_state_records(self):
        """Stream ordered, disjoint states per TID without duplicating CPU time.

        Equal state/CPU overlaps form a union. For conflicting overlaps the
        earlier (ts, id) record owns the covered time; clip the later record.
        Preserve adjacent records and gaps rather than inventing transitions.
        """
        clause,values=self._range()
        codes={'Running':1,'R':2,'R+':2,'S':3,'D':4,'D-NIO':4,'D-IO':5,'X':6,'x':6}
        pending=None
        for row_id,start,duration,tid,cpu,state in self.db.execute(
                'SELECT id,ts,dur,tid,cpu,state FROM thread_state WHERE dur>0 AND dur<9223372036854775807'+clause+' ORDER BY tid,ts,id',values):
            current=(start,start+duration,tid,-1 if cpu is None else cpu,codes.get(state,0),row_id,row_id)
            if pending is not None:
                if tid==pending[2] and start<pending[1]:
                    if current[3:5]==pending[3:5]:
                        if current[1]>pending[1]:
                            pending=(pending[0],current[1],*pending[2:6],row_id)
                        continue
                    start=pending[1]
                    if start>=current[1]:continue
                    current=(start,*current[1:])
                yield pending
            pending=current
        if pending is not None:yield pending

    @staticmethod
    def state_name(code):
        return {1:'running',2:'runnable',3:'sleep',4:'d',5:'io',6:'exited'}.get(code,'unknown')

    def iter_wakes(self):
        if 'instant' not in self.tables: return
        clause,values=self._range('i.ts','1')
        lookup={itid:tid for itid,tid,_,_ in self._threads}
        # A wake at the left boundary can close a preceding blocked episode.
        original=self.windows
        try:
            self.windows=[(a-1,b) for a,b in original] if original else None
            state_clause,state_values=self._range()
        finally:
            self.windows=original
        prior_by_end={(tid,start+duration):(row_id,start,state)
                      for row_id,start,duration,tid,state in self.db.execute(
                          "SELECT id,ts,dur,tid,state FROM thread_state WHERE dur>0 AND state IN ('S','D','D-IO','D-NIO')"+state_clause,state_values)}
        for stamp,wakee,waker in self.db.execute(
                "SELECT i.ts,i.ref,i.wakeup_from FROM instant i WHERE i.name='sched_wakeup' AND i.ref_type='itid'"+clause+' ORDER BY i.ts',values):
            tid=lookup.get(wakee); origin=lookup.get(waker)
            if tid is None or origin is None: continue
            prior=prior_by_end.get((tid,stamp))
            yield dict(timestamp_ns=stamp,waker_tid=origin,wakee_tid=tid,
                       wait_start_ns=prior[1] if prior else None,exited_state=('sleep' if prior and prior[2]=='S' else 'io' if prior and prior[2]=='D-IO' else 'd' if prior else 'unknown'),
                       source_line=prior[0] if prior else 0,wait_start_line=prior[0] if prior else None,
                       event_kind='sched_wakeup',emitter_context='task_or_interrupt_unresolved',causal_claim=False)

    def _supply_query(self,query,values=()):
        """Avoid building a full measure auto-index for sparse supply filters.

        Only replace the known outer-filter/automatic-measure layout. Restore
        its source tie order explicitly; other layouts keep their own ordering.
        The small filter table, not the whole measure table, gets an auto-index.
        """
        key=(query,tuple(values))
        if key in self._supply_queries:return self._supply_queries[key]
        result=query
        plan=[row[3] for row in self.db.execute('EXPLAIN QUERY PLAN '+query,values)]
        measure=any(('SEARCH m USING AUTOMATIC COVERING INDEX' in row or
                     'SEARCH TABLE measure AS m USING AUTOMATIC COVERING INDEX' in row)
                    and '(filter_id=?)' in row for row in plan)
        filters=any(row=='SCAN f' or row=='SCAN TABLE cpu_measure_filter AS f' for row in plan)
        if measure and filters:
            columns={str(row[1]).lower() for table in ('cpu_measure_filter','measure')
                     for row in self.db.execute('PRAGMA table_info('+table+')')}
            if not columns.intersection(('rowid','_rowid_','oid')):
                try:self.db.execute('SELECT rowid FROM cpu_measure_filter LIMIT 0')
                except sqlite3.OperationalError:pass  # WITHOUT ROWID is not this layout.
                else:
                    result=query.replace('FROM measure m','FROM measure m NOT INDEXED')
                    result+=',f.rowid' if 'm.rowid' in query.split('ORDER BY')[-1] else ',f.rowid,m.value,m.rowid'
        self._supply_queries[key]=result
        return result

    def _supply_rows(self,kind):
        """Immutable numeric rows scoped to this open official database only."""
        if 'measure' not in self.tables or 'cpu_measure_filter' not in self.tables:return
        cached=self._supply_columns.get(kind)
        if cached is not None:
            self.db.execute('SELECT 1')  # Keep SQLite owner/thread validation.
            for row in cached:
                if self._closed:raise sqlite3.ProgrammingError('Cannot operate on a closed database.')
                yield row
            return
        rows=[]
        def formatted_integer(value):
            # Match the public %d event serializer, including float truncation
            # and rejection of text/NULL, rather than accepting numeric strings.
            return int(value) if isinstance(value,(int,float)) else int('%d'%value)
        if kind=='cpu_frequency':
            query="SELECT m.rowid,m.ts,f.cpu,m.value FROM measure m JOIN cpu_measure_filter f ON f.id=m.filter_id WHERE f.name=? ORDER BY m.ts"
            for row_id,stamp,cpu,value in self.db.execute(self._supply_query(query,(kind,)),(kind,)):
                row=(row_id,stamp,cpu,formatted_integer(cpu),formatted_integer(value))
                rows.append(row);yield row
        else:
            limits={}
            query=("SELECT m.rowid,m.ts,f.cpu,f.name,m.value FROM measure m JOIN cpu_measure_filter f ON f.id=m.filter_id "
                   "WHERE f.name IN ('cpu_frequency_limits_max','cpu_frequency_limits_min') ORDER BY m.ts,m.rowid")
            for row_id,stamp,cpu,label,value in self.db.execute(self._supply_query(query)):
                current=limits.setdefault(cpu,{})
                current['max' if label.endswith('_max') else 'min']=int(value)
                if len(current)==2:
                    row=(row_id,stamp,cpu,formatted_integer(cpu),current['min'],current['max'])
                    rows.append(row);yield row
        # A stopped or failed generator never publishes partial source columns.
        self._supply_columns[kind]=tuple(rows)

    def iter_fact_events(self,kinds=None):
        """Internal typed payloads; public raw event bodies remain unchanged."""
        return self.iter_resource_events(kinds,_typed_supply=True)

    def iter_resource_events(self, kinds=None, *, _typed_supply=False):
        allowed=lambda kind: kinds is None or kind in kinds
        def event(row_id,stamp,tid,cpu,kind,body):
            return dict(source_line=row_id,timestamp_ns=stamp,emitter_tid=tid,cpu=cpu,event=kind,body=body)
        if _typed_supply and allowed('__filemap'):
            from .sys_filemap import events as filemap_events
            yield from filemap_events(self)
        if _typed_supply and allowed('__file_io'):
            from .trace_streamer_io import events
            for row in events(self):
                yield dict(source_line=row['source_line'],timestamp_ns=row['timestamp_ns'],
                    emitter_tid=row['issuer_tid'],cpu=-1,event='__file_io',_file_io_row=row)
        if allowed('__sched_priority'):
            clause,values=self._range('s.ts','s.dur')
            for row_id,stamp,tid,cpu,priority in self.db.execute(
                    'SELECT s.id,s.ts,t.tid,s.cpu,s.priority FROM sched_slice s JOIN thread t ON s.itid=t.itid WHERE s.dur>0'+clause+' ORDER BY s.ts',values):
                yield event(row_id,stamp,tid,cpu,'__sched_priority','priority='+str(priority))
        if allowed('sched_blocked_reason'):
            clause,values=self._range('s.ts','s.dur')
            for row_id,stamp,tid,state,caller in self.db.execute(
                    "SELECT s.id,s.ts,s.tid,s.state,d.data FROM thread_state s JOIN args a ON a.argset=s.arg_setid "
                    "JOIN data_dict k ON k.id=a.key JOIN data_dict d ON d.id=a.value "
                    "WHERE k.data='caller' AND a.datatype=1 AND s.dur>0 AND s.state IN ('D','D-IO','D-NIO')"+clause+' ORDER BY s.ts',values):
                yield event(row_id,stamp,tid,-1,'sched_blocked_reason','pid=%d iowait=%d caller=%s'%(tid,state=='D-IO',caller))
        for kind in ('cpu_frequency','cpu_frequency_limits'):
            if not allowed(kind):continue
            for row in self._supply_rows(kind):
                row_id,stamp,cpu=row[:3]
                if _typed_supply:
                    yield dict(source_line=row_id,timestamp_ns=stamp,emitter_tid=0,cpu=cpu,
                        event=kind,_supply_row=row[3:])
                else:
                    body=('cpu_id=%d state=%d'%row[3:] if kind=='cpu_frequency' else
                          'cpu_id=%d min=%d max=%d'%row[3:])
                    yield event(row_id,stamp,0,cpu,kind,body)
        if allowed('binder_transaction') or allowed('binder_transaction_received'):
            clause,values=self._range('c.ts','CASE WHEN c.dur>0 THEN c.dur ELSE 1 END')
            query=("SELECT c.id,c.ts,t.tid,c.name,k.data,a.datatype,a.value,d.data,receiver.id,receiver.ts,rt.tid FROM callstack c "
                   "JOIN thread t ON t.itid=c.callid JOIN args a ON a.argset=c.argsetid "
                   "JOIN data_dict k ON k.id=a.key LEFT JOIN data_dict d ON d.id=a.value AND a.datatype=1 "
                   "LEFT JOIN args da ON da.argset=c.argsetid AND da.key=(SELECT id FROM data_dict WHERE data='destination slice id' LIMIT 1) "
                   "LEFT JOIN callstack receiver ON receiver.id=da.value LEFT JOIN thread rt ON rt.itid=receiver.callid "
                   "WHERE c.cat='binder' AND c.name IN ('binder transaction','binder transaction async')"+clause+' ORDER BY c.ts,c.id')
            previous=None; attributes={}; current=None
            def binder(row,attrs):
                row_id,stamp,tid,name,receiver_id,received,receiver_tid=row
                transaction=attrs.get('transaction id')
                if transaction is None: return []
                body='transaction=%d'%int(transaction)
                for key,field in [('destination process','dest_proc'),('destination thread','dest_thread'),('reply transaction?','reply')]:
                    if key in attrs: body+=' %s=%d'%(field,int(attrs[key]))
                flags=attrs.get('flags')
                if flags is not None:
                    token=str(flags).split()[0]
                    try:body+=' flags=%d'%int(token,0)
                    except ValueError:pass
                results=[]
                if allowed('binder_transaction'):
                    results.append(event(row_id,stamp,tid,-1,'binder_transaction',body))
                # A destination slice is an explicit official endpoint link.
                # A "binder reply" span begins at request receipt, not reply send.
                if receiver_tid is not None and received is not None and received>=stamp and allowed('binder_transaction_received'):
                    results.append(event(receiver_id,received,receiver_tid,-1,'binder_transaction_received','transaction=%d'%int(transaction)))
                return results
            for row_id,stamp,tid,name,key,datatype,value,string,receiver_id,received,receiver_tid in self.db.execute(query,values):
                if previous is not None and row_id!=previous:
                    yield from binder(current,attributes)
                    attributes={}
                previous=row_id;current=(row_id,stamp,tid,name,receiver_id,received,receiver_tid)
                attributes[key]=string if datatype==1 else value
            if current:
                yield from binder(current,attributes)

    def global_summary(self):
        names=self.thread_names(); rows=[]
        for tid,running,runnable,sleep,d,count in self.db.execute(
                "SELECT tid,sum(CASE WHEN state='Running' THEN dur ELSE 0 END),"
                "sum(CASE WHEN state IN ('R','R+') THEN dur ELSE 0 END),sum(CASE WHEN state='S' THEN dur ELSE 0 END),"
                "sum(CASE WHEN state IN ('D','D-IO','D-NIO') THEN dur ELSE 0 END),count(*) "
                "FROM thread_state WHERE dur>0 AND dur<9223372036854775807 GROUP BY tid"):
            rows.append(dict(thread_id=tid,thread_name=names.get(str(tid),''),running_time_ms=running/1e6,
                             runnable_time_ms=runnable/1e6,sleep_time_ms=sleep/1e6,
                             uninterruptible_sleep_time_ms=d/1e6,interval_count=count))
        return dict(thread_states=rows,resource_event_counts={})

    def supply_context(self):
        """Carry forward frequency state; point samples are not duration spans."""
        frequency={}; limits={}
        for kind,mapping in (('cpu_frequency',frequency),('cpu_frequency_limits',limits)):
            for row in self._supply_rows(kind):
                mapping.setdefault(str(row[3]),[]).append((row[1],*row[4:],row[0]))
        def retained(rows):
            if not self.windows:return rows
            stamps=[r[0] for r in rows];selected=set()
            for a,b in self.windows:
                first=max(0,bisect_right(stamps,a)-1);last=bisect_right(stamps,b-1)
                selected.update(range(first,last))
            return [rows[i] for i in sorted(selected)]
        return {k:retained(v) for k,v in frequency.items()},{k:retained(v) for k,v in limits.items()}


def discovery(path, candidate_policy=None):
    from .trace_pipeline_vnext import compact_discovery_snapshot
    with TraceStreamerIndex(path) as index:
        raw=compact_discovery_snapshot(index,source_format='openharmony_sys',candidate_policy=candidate_policy)
        raw['_thread_process_aliases']=index.thread_process_candidates()
        raw['process_names']=index.process_names()
        raw.update(first_ns=index.bounds[0],last_ns=index.bounds[1])
        from .trace_streamer_io import capabilities
        file_io_capabilities=capabilities(index)
        filemap_available='perfsage_filemap' in index.tables
        filemap_diagnostics=dict(index.db.execute('SELECT key,value FROM perfsage_filemap_meta')) if 'perfsage_filemap_meta' in index.tables else {}
    raw.update(_fact_index_kind='trace_streamer',extractor_backend='official_trace_streamer',
               scheduler_backend='official_sqlite_windowed',marker_backend='official_sqlite_windowed')
    stat=Path(path).stat();raw['_fact_index_identity']=[stat.st_size,stat.st_mtime_ns]
    raw['adapter_caveats'].extend(['evidence_references_are_sqlite_row_ids_not_source_lines',
                                  'native_filemap_references_are_sys_byte_offsets' if filemap_available else 'filemap_payload_unavailable_in_official_export',
                                  'event_budget_uses_official_received_event_count'])
    raw['fact_capabilities']=dict(scheduler='available',functions='available',wakeup='available',
                                 blocked_caller='available_when_exported',binder='available_when_exported',
                                 filemap='available_when_recorded' if filemap_available else 'unavailable',interrupt_payload='unavailable',
                                 async_finish_thread='unavailable',async_raw_endpoints='unavailable_from_callstack')
    raw['filemap_diagnostics']=filemap_diagnostics
    if int(filemap_diagnostics.get('malformed_events','0')):
        raw['adapter_caveats'].append('native_filemap_malformed_records_skipped')
    raw['fact_capabilities'].update(file_io_capabilities)
    return raw
