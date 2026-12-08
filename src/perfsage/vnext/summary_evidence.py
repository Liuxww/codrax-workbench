"""Read-only saved facts plus delegation to one optional bounded native scan.

SQLite indexes identities and byte offsets. Large saved records stay in JSONL;
numerical projections use the existing native SavedStatistics implementation.
"""
import hashlib
import json
import sqlite3
import tempfile
from pathlib import Path
from perfsage.stage_cache_vnext import _native_path

from .summary_llm import _fragments, _json
from .summary_statistics import SavedStatistics, evidence_scope

PAGE_SIZE = 12
FACT_BYTES = 20000
MAX_SCAN_WINDOWS = 2


class SummaryEvidence:
    def __init__(self, path, packet, check,scans=None):
        self.path = Path(path)
        self.check = check
        self.statistics = SavedStatistics(check)
        self.known = {}
        self.read_parts = {}
        self.scans=scans
        self.scan_used=False
        self.scan_requests={}
        self.scan_observations={}
        self.captures={};self.executions={};self.application_views={};self.report_groups=set()
        self.missing_scope_identity=False
        self.header = {}
        self._temporary = tempfile.TemporaryDirectory(prefix='summary-index-', dir=self.path.parent)
        self.db = sqlite3.connect(_native_path(Path(self._temporary.name) / 'index.sqlite'))
        try:
            self.db.executescript('''
                CREATE TABLE facts(id TEXT PRIMARY KEY, position INTEGER, size INTEGER,
                    side TEXT, operation TEXT, source TEXT, start_ns INTEGER, end_ns INTEGER, search TEXT);
                CREATE TABLE roots(fact TEXT, root TEXT, group_ref TEXT);
                CREATE INDEX root_members ON roots(group_ref,fact);
            ''')
            checksum = hashlib.sha256()
            size = count = 0
            with self.path.open('rb') as stream:
                for line in stream:
                    check()
                    position = size
                    checksum.update(line)
                    size += len(line)
                    count += 1
                    row = json.loads(line)
                    if count == 1:
                        self.header = row
                        continue
                    identity = row.get('observation_id')
                    if not identity:
                        continue
                    # A repeated identity must not silently replace a different fact.
                    previous = self.db.execute('SELECT position,size FROM facts WHERE id=?', (identity,)).fetchone()
                    if previous:
                        with self.path.open('rb') as saved:
                            saved.seek(previous[0])
                            if json.loads(saved.read(previous[1])) != row:
                                raise ValueError('summary duplicate observation has conflicting facts: ' + identity)
                        continue
                    self.statistics.add(row)
                    self._register_scope(row)
                    operation = row.get('operation_id') or _json([row.get('application'), row.get('test_case'), row.get('operation')])
                    self.db.execute('INSERT INTO facts VALUES(?,?,?,?,?,?,?,?,?)', (
                        identity, position, len(line), row.get('side'), operation, row.get('source_id'),
                        row.get('start_ns'), row.get('end_ns'), _json(row)))
                    for root in row.get('conclusions') or []:
                        self.db.execute('INSERT INTO roots VALUES(?,?,?)',
                            (identity, root['root_cause_ref'], root['root_group_ref']))
            for key, actual in dict(input_sha256=checksum.hexdigest(), input_bytes=size, input_record_count=count).items():
                if packet[key] != actual:
                    raise ValueError('summary fact integrity failed: ' + key)
            if packet.get('operation', {}).get('has_baseline', True) and packet.get('operation'):
                self.statistics.set_baseline_scope(packet['operation'])
            elif packet.get('has_baseline'):
                count=(packet.get('version_overview') or {}).get('version_comparison') or {}
                self.statistics.set_baseline_scope(dict(baseline_count=count.get('baseline_frame_count')))
            self.db.commit()
        except BaseException:
            self.close()
            raise

    def close(self):
        self.db.close()
        self._temporary.cleanup()

    def _register_scope(self,row):
        """Saved identities only; application report groups are not captures/actions."""
        source=row.get('source_id');scope=row.get('scope') or {}
        if not source:self.missing_scope_identity=True;return
        self.captures.setdefault(source,dict(source_id=source,side=row.get('side'),trace_name=row.get('trace_name')))
        fields=('test_case_execution_id','operation_index','operation_start_us','operation_end_us')
        if (isinstance(scope.get('test_case_execution_id'),str) and scope['test_case_execution_id'].strip()
                and type(scope.get('operation_index')) is int and scope['operation_index']>=0
                and type(scope.get('operation_start_us')) is int and type(scope.get('operation_end_us')) is int
                and scope['operation_end_us']>scope['operation_start_us']):
            key=(source,*(scope[field] for field in fields))
            self.executions.setdefault(key,dict(source_id=source,operation=row.get('operation'),
                **{field:scope[field] for field in fields}))
        else:self.missing_scope_identity=True
        self.application_views.setdefault((source,row.get('application'),row.get('thread_id')),
            dict(source_id=source,application=row.get('application'),thread_id=row.get('thread_id')))
        self.report_groups.add((row.get('application'),row.get('test_case'),row.get('operation')))

    def scope_overview(self):
        return dict(capture_count=len(self.captures),saved_execution_window_count=len(self.executions),
            application_thread_view_count=len(self.application_views),report_group_count=len(self.report_groups),
            captures=list(self.captures.values())[:16],capture_preview_truncated=len(self.captures)>16,
            identity_incomplete=self.missing_scope_identity,
            scope='saved frame records only; zero-jank captures may be absent',
            definitions=dict(capture='source_id identifies one capture; it can contain multiple application/thread views',
                execution='same source + execution id + operation index + saved bounds identifies one saved operation window; application is not part of this identity',
                report_group='application + case + operation label is the report aggregation group, not an execution or capture count',
                application_view='application/thread label inside a capture; no process-instance count inferred without pid identity'))

    def scan_frames(self,observation_id,offset_ms=0,duration_ms=0,after=0):
        self.check()
        if observation_id not in self.known:
            raise ValueError('read the complete saved frame before scanning its operation')
        if type(after) is not int or after<0:raise ValueError('invalid frame scan cursor')
        if any(type(v) is not int or v<0 for v in (offset_ms,duration_ms)) or duration_ms>30000:
            raise ValueError('offset_ms is relative to the operation start, not the anchor; use nonnegative milliseconds and duration <=30000')
        if self.scans is None:return dict(status='unavailable',reason='native scan source context unavailable')
        row=self.db.execute('SELECT search FROM facts WHERE id=?',(observation_id,)).fetchone()
        frame=json.loads(row[0]);scope=frame.get('scope') or {}
        key=(frame.get('source_id'),frame.get('thread_id'),scope.get('operation_start_us'),
            scope.get('operation_end_us'),offset_ms,duration_ms)
        if getattr(self.scans,'admitted_ranges',None) is not None:
            stage=self.scans.admitted_stage(frame)
            if stage is None:
                return dict(status='unavailable',reason='saved frame is outside admitted operation stages')
            key+=stage
        if key not in self.scan_requests:
            if len(self.scan_requests)>=MAX_SCAN_WINDOWS:
                return dict(status='budget_exhausted',reason='at most two light-scan windows per summary; reuse returned observations and saved facts')
            self.scan_requests[key]=None
        elif self.scan_requests[key] is not None:return self.scan_requests[key]
        self.scan_used=True
        from perfsage import native_unit
        try:result=self.scans.scan(frame,self.check,offset_ms,duration_ms)
        except (OSError,native_unit.NativeUnitUnavailable) as error:
            result=dict(status='unavailable',reason='native operation frame scan failed: '+str(error))
        except ValueError as error:
            result=dict(status='unavailable',reason=str(error))
        if result.get('status')=='unavailable':
            self.scan_requests[key]=result
            return result
        frames=result['frames']
        if after>len(frames):raise ValueError('frame scan cursor out of range')
        observation=dict(anchor=observation_id,source_id=frame.get('source_id'),side=frame.get('side'),
            application=frame.get('application'),operation=frame.get('operation'),thread_id=frame.get('thread_id'),
            counts=result.get('counts'),distribution=result.get('distribution'),
            selected_thread_coverage=result.get('selected_thread_coverage'),truncated=result.get('truncated'),
            trace_integrity=result.get('trace_integrity'),source_read_status=result.get('source_read_status'),
            start_ns=result.get('start_ns'),end_ns=result.get('end_ns'))
        physical=(frame.get('source_id'),frame.get('thread_id'),result.get('start_ns'),result.get('end_ns'))
        self.scan_observations[physical if result.get('end_ns') is not None else key]=observation
        return dict({key:value for key,value in result.items() if key not in ('frames','frame_coverage')},
            anchor=observation_id,frames=frames[after:after+32],
            next_after=after+32 if after+32<len(frames) else None,
            scope_note='Counts/distribution cover the whole scanned window (truncated is explicit); only frames is paged. Coverage refers to this selected thread, not other threads. Describe observed jank separation/runs even when physical screen coverage is unproven; do not infer idle or causality. Original root/impact statistics unchanged.')

    def reuse_summary(self,summary):
        """Admit only identities already validated by a completed operation summary."""
        refs=set(summary.get('summary_evidence_refs') or [])
        for item in summary.get('highlights') or []:refs.update(item.get('evidence_refs') or [])
        for issue in summary.get('issues') or []:
            refs.update(issue.get('evidence_refs') or [])
            for pattern in issue.get('patterns') or []:
                refs.update(pattern.get('evidence_refs') or [])
                refs.update(pattern.get('counterevidence_refs') or [])
        if any(ref not in self.statistics.known for ref in refs):
            raise ValueError('operation summary refers outside frozen version facts')
        for ref in refs:self.known[ref]=dict(self.statistics.known[ref])

    def reuse_operation_result(self,summary):
        """Admit delivered Codrax results, without claiming full native facts were read."""
        if summary.get('status') not in ('succeeded','partial'):return []
        admitted={}
        gaps=[]
        for result in summary.get('frame_results') or []:
            self.check()
            if (result.get('status') not in ('succeeded','partial') or result.get('frame_binding_error')
                    or not isinstance(result.get('answer_markdown'),str) or not result['answer_markdown'].strip()):
                continue
            frame_gaps=(result.get('investigation_json') or {}).get('frame_evidence_gaps') or {}
            baselines=() if 'comparison' in frame_gaps else result.get('baseline_frames') or ()
            frames=[('target',result.get('target_frame')),*[('baseline',frame) for frame in baselines]]
            for side,frame in frames:
                if not isinstance(frame,dict):
                    gaps.append(dict(side=side,reason='frame_identity_missing'))
                    continue
                identity=frame.get('observation_id')
                location=self.db.execute('SELECT position,size FROM facts WHERE id=?',(identity,)).fetchone()
                if not location:
                    gaps.append(dict(side=side,observation_id=identity,reason='observation_unavailable'))
                    continue
                with self.path.open('rb') as stream:
                    stream.seek(location[0]);saved=json.loads(stream.read(location[1]))
                fields=('source_id','side','thread_id','start_ns','end_ns','operation_id')
                if (frame.get('side')!=side or any(frame.get(key) is None or frame[key]!=saved.get(key) for key in fields)
                        or frame['operation_id']!=summary.get('operation_id')
                        or type(frame['start_ns']) is not int or type(frame['end_ns']) is not int
                        or frame['start_ns']>=frame['end_ns']):
                    gaps.append(dict(side=side,observation_id=identity,reason='frame_scope_mismatch'))
                    continue
                admitted[identity]=dict(evidence_scope(saved),**{key:saved[key] for key in fields},
                    fact_view='saved_operation_result')
        for finding in summary.get('operation_findings') or ():
            for identity in finding['frame_refs']:
                self.check()
                location=self.db.execute('SELECT position,size FROM facts WHERE id=?',(identity,)).fetchone()
                if not location:
                    continue
                with self.path.open('rb') as stream:
                    stream.seek(location[0]);saved=json.loads(stream.read(location[1]))
                if saved.get('operation_id')!=summary['operation_id']:
                    continue
                fields=('source_id','side','thread_id','start_ns','end_ns','operation_id')
                admitted[identity]=dict(evidence_scope(saved),**{key:saved[key] for key in fields},
                                        fact_view='saved_operation_result')
        # A prior full read or explicit core view retains its stronger receipt.
        for identity,scope in admitted.items():self.known.setdefault(identity,scope)
        return gaps

    def read_memberships(self):
        """Project saved membership of already fully read frames for final review."""
        rows=[]
        for identity in self.known:
            self.check()
            frame=self.db.execute('SELECT side,operation FROM facts WHERE id=?',(identity,)).fetchone()
            roots=self.db.execute('SELECT root FROM roots WHERE fact=?',(identity,)).fetchall()
            rows.append(dict(observation_id=identity,side=frame[0],operation_identity=frame[1],
                **(dict(fact_view=self.known[identity]['fact_view']) if 'fact_view' in self.known[identity] else {}),
                roots=[dict(ref=ref,name=self.statistics.roots[ref]['name'],
                    group_ref=self.statistics.roots[ref]['group_ref'],
                    function=self.statistics.roots[ref]['function']) for ref, in roots]))
        return rows

    def operations(self, after=0):
        """Bounded discovery counters; execution details have a lossless reader."""
        self.check()
        if type(after) is not int or after < 0:
            raise ValueError('invalid operation cursor')
        rows = self.header.get('operations')
        if rows is None:
            operation=self.header.get('operation')
            rows=[operation] if isinstance(operation,dict) and operation else []
        output=[]
        def page():
            end=after+len(output)
            return dict(operations=output,identity_kind='application_operation_report_group',
                next_after=end if end<len(rows) else None,total_operations=len(rows))
        for row in rows[after:after+PAGE_SIZE]:
            item={key:row[key] for key in ('operation_id','app_name','test_scene_name',
                'atom_scene_operation','target_count','baseline_count','frame_count_delta') if key in row}
            startup=row.get('startup_state_comparison')
            if isinstance(startup,dict):
                item['startup_state_comparison']={key:value for key,value in startup.items() if key!='executions'}
                item['execution_details_available']=bool(startup.get('executions'))
            output.append(item)
            if len(_json(page()).encode('utf-8'))>FACT_BYTES:
                output.pop()
                if not output:raise ValueError('operation inventory too large; use read_operation with its operation_id')
                break
        return page()

    def operation(self, operation_id, part=0):
        """Read the original operation, including every saved startup execution."""
        self.check()
        if type(part) is not int or part<0:raise ValueError('invalid operation fragment cursor')
        rows=self.header.get('operations')
        if rows is None:rows=[self.header.get('operation') or {}]
        row=next((row for row in rows if row.get('operation_id')==operation_id),None)
        if row is None:raise ValueError('summary operation unavailable')
        fragments=list(_fragments(row,FACT_BYTES,self.check))
        if part>=len(fragments):raise ValueError('operation fragment out of range')
        return dict(operation=fragments[part],operation_id=operation_id,
            next_part=part+1 if part+1<len(fragments) else None)

    def metadata(self, part=0):
        """Lossless header paging; operation inventory has its own list tool."""
        self.check()
        if type(part) is not int or part < 0:
            raise ValueError('invalid metadata cursor')
        header={key:value for key,value in self.header.items() if key!='operations'}
        header['scope_catalogue']=dict(captures=list(self.captures.values()),
            execution_windows=list(self.executions.values()),application_thread_views=list(self.application_views.values()),
            overview=self.scope_overview())
        parts=list(_fragments(dict(record_kind='summary_metadata',header=header),FACT_BYTES,self.check))
        if part>=len(parts):raise ValueError('metadata fragment out of range')
        return dict(metadata=parts[part],next_part=part+1 if part+1<len(parts) else None)

    def groups(self, after=0):
        """Page the full saved cause inventory, including baseline-only causes."""
        self.check()
        if type(after) is not int or after < 0:
            raise ValueError('invalid group cursor')
        keys = list(self.statistics.roots)
        output = []
        for ref in keys[after:after + PAGE_SIZE]:
            root = self.statistics.roots[ref]
            output.append(dict(group_ref=root['group_ref'], root_cause_refs=[ref],
                root_names=[root['name']], functions=[root['function']] if root['function'] else [],
                statistics=self.statistics.statistics([ref]),
                group_statistics=self.statistics.statistics(self.statistics.groups[root['group_ref']])))
        return dict(groups=output, next_after=after + len(output) if after + len(output) < len(keys) else None,
            page_reaches_end=after + len(output) >= len(keys), total_root_variants=len(keys))

    def query(self, text='', group_ref='', side='', operation_id='', after=''):
        """Discover fact identities; results are locators, not fully read facts."""
        self.check()
        clauses = ['f.id>?']
        arguments = [after]
        for column, value in (('side', side), ('operation', operation_id)):
            if value:
                clauses.append('f.' + column + '=?')
                arguments.append(value)
        if side and side not in ('target', 'baseline'):
            raise ValueError('invalid summary side')
        if group_ref:
            clauses.append('EXISTS(SELECT 1 FROM roots r WHERE r.fact=f.id AND r.group_ref=?)')
            arguments.append(group_ref)
        if text:
            if len(text) > 256:
                raise ValueError('summary search text exceeds limit')
            clauses.append("instr(lower(f.search),lower(?))>0")
            arguments.append(text)
        rows = self.db.execute('SELECT id,side,operation,source,start_ns,end_ns FROM facts f WHERE ' +
            ' AND '.join(clauses) + ' ORDER BY id LIMIT ?', (*arguments, PAGE_SIZE + 1)).fetchall()
        return dict(facts=[dict(zip(('observation_id', 'side', 'operation_id', 'source_id', 'start_ns', 'end_ns'), row))
            for row in rows[:PAGE_SIZE]], next_after=rows[PAGE_SIZE-1][0] if len(rows) > PAGE_SIZE else None,
            scope='saved_records_only; absence is not Trace-wide absence')

    def read(self, observation_id, part=0):
        """Read full saved facts through lossless bounded fragments, including context."""
        self.check()
        if type(part) is not int or part < 0:
            raise ValueError('invalid fact fragment cursor')
        location = self.db.execute('SELECT position,size FROM facts WHERE id=?', (observation_id,)).fetchone()
        if not location:
            raise ValueError('summary observation unavailable')
        with self.path.open('rb') as stream:
            stream.seek(location[0])
            row = json.loads(stream.read(location[1]))
        fragments = _fragments(row, FACT_BYTES, self.check)
        selected = None
        total = 0
        for total, fragment in enumerate(fragments, 1):
            if total == part + 1:
                selected = fragment
        if selected is None:
            raise ValueError('summary fact fragment out of range')
        seen = self.read_parts.setdefault(observation_id, set())
        seen.add(part)
        complete = len(seen) == total
        if complete:
            self.known[observation_id] = dict(evidence_scope(row), **{key:row[key] for key in
                ('source_id', 'start_ns', 'end_ns') if key in row})
        return dict(fact=selected, part=part, total_parts=total,
            next_part=part + 1 if part + 1 < total else None, fully_read=complete,
            context_boundary='Marker starts in the saved same-thread half-open window only. Input capture coverage is unknown unless explicitly established. No marker does not prove idle.')

    def read_core(self, observation_id, part=0):
        """Explicit compact saved-field view, never the complete event inventory."""
        self.check()
        if part!=0:raise ValueError('core saved facts have one page; full evidence uses the original read API')
        location=self.db.execute('SELECT position,size FROM facts WHERE id=?',(observation_id,)).fetchone()
        if not location:raise ValueError('summary observation unavailable')
        with self.path.open('rb') as stream:
            stream.seek(location[0]);row=json.loads(stream.read(location[1]))
        keys=('observation_id','source_id','side','thread_id','start_ns','end_ns','count','metric_kind',
            'application','test_case','trace_name','operation','operation_id','scope','comparison')
        core={key:row[key] for key in keys if key in row}
        metrics=row.get('frame_metrics') or {}
        core['frame_metrics']={key:metrics[key] for key in ('vsync_id','frame_duration_ms','scheduler_states',
            'scheduler_accounting','scheduler_threads','function_name') if key in metrics}
        cause_keys=('root_cause','root_cause_id','rank','status','evidence','impact_duration_ns',
            'scheduler_state','impact_admission','primary_function','thread_id','thread_role',
            'root_cause_thread_id','root_cause_scope','function','root_cause_ref','root_group_ref')
        core['conclusions']=[{key:value for key,value in cause.items() if key in cause_keys and
            (not isinstance(value,str) or len(value)<=2000)} for cause in row.get('conclusions',[])]
        baseline=row.get('baseline') or {}
        core['baseline']={key:baseline[key] for key in keys+('vsync_id','frame_status','frame_duration_ms',
            'scheduler_states','scheduler_accounting','function_name') if key in baseline}
        core['input_coverage']=(row.get('summary_context') or {}).get('input_coverage','unknown')
        self.known[observation_id]=dict(evidence_scope(row),**{key:row[key] for key in
            ('source_id','start_ns','end_ns') if key in row},fact_view='saved_core_fields')
        return dict(fact=core,next_part=None,fully_read=True,fact_view='saved_core_fields',
            omitted='Detailed events, raw Trace, large evidence text and difference payloads were not delivered. '
                    'Only the displayed saved fields may support interpretation. Missing fields are not zero or absent events.')
