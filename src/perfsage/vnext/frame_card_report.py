"""Publish final frame cards and counters without an analysis-result reducer."""
from collections import Counter,defaultdict
from collections import deque
import logging
import json
import zlib
from concurrent.futures import Future,ThreadPoolExecutor,wait
from contextlib import contextmanager,nullcontext
from threading import Event,Lock,local
from .frame_card_records import SCHEMA, project_card_ledgers
from .operation_coverage import execution_lookup, operation_execution_coverage, unbound_operation
from .operation_count_projection import application_aliases, operation_key
from .frame_problem_index import project_index, version_problem_groups
from .finding_evidence import with_supplemental_operations
from .platform_scope import application_display_name, frame_application_label
from .application_summary import ApplicationCounts, application_statistics
from .completed_reports import CompletedReportSource
from .external_rows import JsonRows
from perfsage.native_unit import NativeUnitRejected


_RENDER_CARD_BYTES=4*1024*1024


class CardRecords:
    """One checked SQLite row at a time; no temporary result stream."""
    def __init__(self,source):
        self.source=source
        self.baseline_summaries={}
        self.platform_units=None
    def __iter__(self):
        return self.publication_rows(None)

    def publication_rows(self,packed):
        """Keep only verified compressed cards for this publication's HTML pass."""
        remaining=_RENDER_CARD_BYTES
        position=0
        def retain(data,paths):
            nonlocal remaining
            if isinstance(data,bytes) and len(data)+256<=remaining:
                packed[position]=(data,paths)
                remaining-=len(data)+256
        options={'on_card':retain} if packed is not None else {}
        for index in range(len(self.source.references)):
            for row in self.source.iter_records(index,**options):
                if row.get('frame_card') is not None:
                    project_card_ledgers(row['frame_card'])
                    yield row
                    position+=1
    def close(self):self.source.__exit__(None,None,None)
    def summary_records(self,*,platform=None):
        """All finalized target/baseline records, excluding large Trace evidence."""
        indexes=range(len(self.source.references))
        if platform is not None and self.platform_units is not None:
            indexes=self.platform_units.get(platform,())
        count=selected=0
        for index in indexes:
            for row in self.source.iter_records(index,summary=True):
                count+=1
                if platform is None or (row.get('scope') or {}).get('report_platform')==platform:
                    selected+=1
                    yield row
        logging.getLogger(__name__).info('stage=summary_records platform=%s units=%d skipped_units=%d rows=%d selected=%d',
            platform,len(indexes),len(self.source.references)-len(indexes),count,selected)

    def frame_group_records(self):
        """Only the compact identity and operation fields are needed for dispatch."""
        for index in range(len(self.source.references)):
            # read_case returns a lazy cursor from the shared connection cache.
            with self.source.lock:
                _,rows=self.source.read_case(index,('frame_card_schema',))
                yield from rows


class PlatformFindings:
    """A view of the same checkpoint rows for platform-local summary generation."""
    def __init__(self,rows,platform):
        self.rows=rows
        self.platform=platform

    def _selected(self,rows):
        return (row for row in rows if (row.get('scope') or {}).get('report_platform')==self.platform)

    def __iter__(self):
        return self._selected(self.rows)

    def summary_records(self):
        if isinstance(self.rows,CardRecords):
            return self.rows.summary_records(platform=self.platform)
        read=getattr(self.rows,'summary_records',None)
        return self._selected(read() if read else self.rows)

    def frame_group_records(self):
        read=getattr(self.rows,'frame_group_records',None)
        return self._selected(read()) if read else self.summary_records()


class SavedFrameCards(JsonRows):
    """The existing renderer's read-only row protocol, backed by final output."""
    def __init__(self,reader,projection=None,*,positions,baseline_links=None,executions=None,packed=None,aliases=None):
        self.reader=reader
        self.aliases=aliases
        self.packed=packed
        self.projection=projection
        self.positions=positions
        self.baseline_links=baseline_links
        self.executions=executions
        self._summary=None
    def __len__(self):return len(self.positions)
    def __iter__(self):
        for index in range(len(self)):yield self[index]
    def __getitem__(self,index):
        if isinstance(index,slice):return [self[i] for i in range(*index.indices(len(self)))]
        position=self.positions[index]
        if self.packed and position in self.packed:
            data,paths=self.packed[position]
            row=json.loads(zlib.decompress(data))
            if paths is not None:row=paths.project(row)
            project_card_ledgers(row['frame_card'])
        else:
            row=self.reader.finding_at(position)
        card=dict(row['frame_card'],frame_count=row.get('count',1))
        if self.aliases:
            key=(card.get('app_name'),card.get('test_scene_name'),card.get('atom_scene_operation'))
            if key in self.aliases:card['app_name']=self.aliases[key][0]
        # Preserve the owning callback clock even for baseline-only and unpaired cards.
        # The analysis window may start on a different frame.
        from .frame_card_records import _callback_start
        scope=row.get('scope') or {}
        replay={'source_id':row.get('source_id'),'thread_id':row.get('thread_id')}
        start,end=scope.get('operation_start_us'),scope.get('operation_end_us')
        if start is not None and end is not None and start<end:
            replay.update(start_us=start,end_us=end)
        timestamp=_callback_start(row)
        if timestamp is not None:
            replay['callback_us']=timestamp//1000
        if (scope.get('detector')=='present_fence' and scope.get('presentation_status')=='observed'
                and scope.get('frame_association')=='unique_do_frame_ending_in_present_gap'):
            replay['display_gap_us']=[scope['previous_fence_signal_ns']//1000,scope['next_fence_signal_ns']//1000]
        card['replay_clock']=replay
        execution=self.executions.get((row['side'],row.get('source_id'))) if self.executions else None
        if execution:
            for field in ('display_execution_id','capture_label'):
                if execution.get(field) is not None:card[field]=execution[field]
        if self.executions is not None and card.get('atom_scene_operation') in (None,'','未提供操作'):
            if operation_key(row)[2]=='未提供操作':
                card['unbound_operation']=unbound_operation(row,execution)
        if self.baseline_links:
            card=self.baseline_links.project(card,row)
        return self._project(card)
    def _project(self,card):
        from .report_conclusions import project_saved_conclusions
        card=project_saved_conclusions(card)
        card.pop('oh_frame_diagnosis',None)
        return self.projection(card) if self.projection else card
    def close(self):pass
    def iter_encoded(self):
        import json
        for row in self:yield json.dumps(row,ensure_ascii=False,separators=(',',':'))
    append_row=reset_rows=JsonRows._readonly


def _baseline_jank(row):
    return row.get('side')=='baseline' and row.get('metric_kind')=='jank' and row.get('count',1)>0


def _project_case(source,index):
    from .phase_progress import PhaseProgress
    with PhaseProgress('frame_card_case',heartbeat_seconds=None,
            unit=source.references[index]['unit_identity'],phase='read_metadata',records=0) as progress:
        meta,records=source.read_case(index,['status','sources','overview_conclusion_basis','frame_card_schema',
            'frame_count_summary','detected_frame_counts_by_platform','android_comparison_groups','operation_startup_states','operation_frame_profiles',
            'operation_threshold_counts','operation_radar_threshold_counts','scenario_catalog','drawing_series','operation_alignment','user_operation_replays'])
        if meta.get('frame_card_schema')!=SCHEMA:
            raise NativeUnitRejected('committed case does not contain final frame-page records')
        progress.observe(dict(phase='read_records'))
        rows=[];baseline_summaries={}
        for row in records:
            summary=row.get('frame_card')
            if summary:
                # Keep the report projection identical to _frame_summary.
                summary['target'].pop('vsync_id',None)
                if _baseline_jank(row):baseline_summaries[row['observation_id']]=summary
                match=summary.get('baseline_match') or {}
                summary=dict(summary,baseline_match={key:match[key] for key in ('matched','comparison_exclusion') if key in match})
                row=dict(row,frame_card=summary)
            rows.append(row)
            if len(rows)%128==0:progress.observe(dict(phase='read_records',records=len(rows)))
        progress.update(records=len(rows))
    return meta,rows,baseline_summaries


@contextmanager
def _case_projections(source,references,workers,cancelled,validate=None,*,project=None,lease_reads=nullcontext):
    """Bound read/verification overlap; one SQLite cache per worker, ordered output."""
    from .execution_control import check_cancelled
    if type(workers) is not int or workers<1:raise ValueError('publication workers must be a positive integer')
    width=min(workers,len(references))
    if project is None:project=_project_case
    if width<2:
        def serial():
            for index,ref in enumerate(references):
                check_cancelled(cancelled)
                if validate:validate(ref)
                yield project(source,index)
        yield serial()
        return
    stop=Event();owned=[];guard=Lock();state=local()
    def stopped():return stop.is_set() or cancelled()
    def read(index):
        check_cancelled(stopped)
        if not hasattr(state,'source'):
            state.source=CompletedReportSource(references,stopped,max_connections=1)
            state.source.io_paths=source.io_paths
            with guard:owned.append(state.source)
        with lease_reads():return project(state.source,index)
    pool=ThreadPoolExecutor(max_workers=width,thread_name_prefix='frame-publication')
    pending=deque();cursor=0
    def submit():
        nonlocal cursor
        ref=references[cursor]
        try:
            check_cancelled(cancelled)
            if validate:validate(ref)
            future=pool.submit(read,cursor)
        except Exception as error:
            # Later validation must not outrank an earlier corrupt case.
            future=Future();future.set_exception(error)
        pending.append(future);cursor+=1
    def ordered():
        for _ in range(width):submit()
        while pending:
            check_cancelled(cancelled)
            future=pending.popleft()
            while not future.done():
                check_cancelled(cancelled)
                wait([future],timeout=.1)
            yield future.result()
            if cursor<len(references):submit()
    iterator=ordered()
    try:yield iterator
    finally:
        stop.set();iterator.close()
        for future in pending:future.cancel()
        pool.shutdown(wait=True)
        for reader in owned:reader.__exit__(None,None,None)


def compose(manifest,references,fingerprint,implementation,*,cancelled,excluded=(),workers=1,compute_admission=None,
            lease_reads=nullcontext):
    from perfsage.memory_observation import MemoryObservation
    from .problem_overview import aggregate,with_baseline_counts
    from .legacy_report_adapter import _assemble_report
    from .report_models import ReportTotals,GroupCases,FrameCauseSummary,ReportAccounting
    from .phase_progress import PhaseProgress
    from .execution_control import check_cancelled
    observation=MemoryObservation('frame_card_compose',manifest['run_id'],full=False,timing=True)
    observation.mark('start')
    source=CompletedReportSource(references,cancelled)
    records=CardRecords(source)
    try:
        if any(row.get('io_map_deferred') or row.get('io_map_prepared') for row in manifest.get('sources',[])):
            from .inode_paths import InodePaths
            paths=InodePaths(manifest['sources'],cancelled)
            with PhaseProgress('inode_path_prepare',heartbeat_seconds=None,run_id=manifest['run_id'],
                    phase='collect_requests',total_units=len(references),completed_units=0,records=0) as progress:
                def collect(reader,index):
                    ref=references[index]
                    with PhaseProgress('inode_path_collect',heartbeat_seconds=None,run_id=manifest['run_id'],
                            phase='collect_requests',unit=ref['unit_identity'],unit_index=index+1,
                            total_units=len(references),records=0) as unit_progress:
                        requests,count=reader.collect_inode_requests(index,unit_progress)
                        unit_progress.update(records=count,keys=sum(map(len,requests.values())))
                        return requests,count
                records_read=0
                with _case_projections(source,references,workers,cancelled,project=collect,lease_reads=lease_reads) as requests:
                    for index,(wanted,count) in enumerate(requests):
                        paths.merge_requests(wanted)
                        records_read+=count
                        progress.update(completed_units=index+1,records=records_read)
                progress.observe(dict(phase='load_paths',total_files=len(paths.wanted)))
                paths.load(run_id=manifest['run_id'])
            source.io_paths=paths
        observation.mark('prepare_paths')
        with PhaseProgress('frame_card_publication',heartbeat_seconds=None,run_id=manifest['run_id'],
                units=len(references),workers=workers,phase='read_cases',completed_units=0) as progress:
            expected={row['source_id']:row for row in manifest.get('sources',[])}
            problem_records=[]
            owned=set();claimed=set();units=set();sources=[];summaries=[];by_id={};counts=Counter();states=[]
            applications=defaultdict(lambda:[0,0])
            platform_counts=defaultdict(Counter)
            detected_platform_frames=Counter()
            android_groups=[]
            platform_apps=defaultdict(lambda:defaultdict(lambda:[0,0]))
            startup_states=[]
            scenario_catalogs=[]
            operation_profiles=[]
            user_replays=[]
            operation_alignment=[]
            drawing_series={}
            threshold_counts=[]
            guest_selection=manifest['config'].get('frame_platform')=='guest' and not manifest['config'].get('frame_platform_by_side')
            def count_jank(side,count,application,scope):
                column=0 if side=='target' else 1
                counts[side]+=count
                application=frame_application_label(scope,application)
                name=application if guest_selection else application_display_name(application,scope.get('application_environment'))
                applications[name][column]+=count
                if platform:=scope.get('report_platform'):
                    platform_counts[platform][side]+=count
                    platform_apps[platform][application][column]+=count

            def validate(ref):
                progress.observe(dict(phase='read_cases',submitted_unit=ref['unit_identity']))
                if ref.get('frame_card_schema')!=SCHEMA:raise NativeUnitRejected('report requires final frame-page checkpoints')
                if ref.get('implementation')!=implementation:raise NativeUnitRejected('frame-page kernel identity changed')
                if ref['unit_identity'] in units:raise NativeUnitRejected('duplicate frame-page unit identity')
                units.add(ref['unit_identity'])
                for item in ref.get('source_identities',[]):
                    if item['source_id'] in claimed:raise NativeUnitRejected('frame-page source belongs to multiple units')
                    claimed.add(item['source_id'])
                    original=expected.get(item['source_id'])
                    if original is None or item.get('sha256')!=original.get('sha256'):
                        raise NativeUnitRejected('frame-page source differs from frozen inputs')
            records.platform_units=defaultdict(list)
            with _case_projections(source,references,workers,cancelled,validate,lease_reads=lease_reads) as projections:
                for index,(meta,rows,baseline_summaries) in enumerate(projections):
                    # Use every committed observation, including baseline references
                    # with zero count. Source platform and jank census are not enough.
                    for platform in {(row.get('scope') or {}).get('report_platform') for row in rows}:
                        records.platform_units[platform].append(index)
                    detected_platform_frames.update(meta.get('detected_frame_counts_by_platform') or {})
                    android_groups.extend(meta.get('android_comparison_groups') or ())
                    records.baseline_summaries.update(baseline_summaries)
                    states.append(meta['status'])
                    if meta.get('scenario_catalog'):
                        scenario_catalogs.append(meta['scenario_catalog'])
                    startup_states.extend(meta.get('operation_startup_states') or [])
                    user_replays.extend(meta.get("user_operation_replays") or ())
                    operation_profiles.extend(meta.get('operation_frame_profiles') or [])
                    operation_alignment.extend(meta.get('operation_alignment') or [])
                    drawing_series.update(meta.get('drawing_series') or {})
                    threshold_counts.extend(meta.get('operation_threshold_counts') or
                                            meta.get('operation_radar_threshold_counts') or [])
                    for item in meta.get('sources',[]):
                        if item['source_id'] not in owned:sources.append(item);owned.add(item['source_id'])
                    census=meta.get('frame_count_summary')
                    if census is not None:
                        for item in census:
                            count_jank(item['side'],item['count'],item['application'],item)
                    for row in rows:
                        if '_problem_record' in row:
                            problem_records.append(row.pop('_problem_record'))
                        if row.get('metric_kind')=='jank' and census is None and row['observation_id'] not in by_id:
                            card=row.get('frame_card') or {}
                            scope=row.get('scope') or {}
                            count_jank(row['side'],row.get('count',1),card.get('app_name') or scope.get('application') or '',scope)
                        page=row.get('frame_card')
                        by_id[row['observation_id']]=row
                        if row.get('side')=='target' and page:summaries.append(page)
                    progress.observe(dict(phase='read_cases',completed_units=len(states),records=len(by_id)))
            progress.observe(dict(phase='frame_problem_index',observations=len(problem_records)))
            observation.mark('project_cases')
            problem_index=project_index(problem_records,manifest,cancelled,compute_admission)
            observation.mark('problem_index')
            del problem_records
            progress.observe(dict(phase='aggregate_overview'))
            for item in excluded:
                original=expected.get(item.get('source_id')) or item
                if original.get('source_id') not in owned:sources.append(dict(original,**item));owned.add(original.get('source_id'))
            has_baseline=any(row.get('side')=='baseline' for row in manifest.get('sources',[]))
            if scenario_catalogs:
                # Each unit receives the same frozen StepInfo array. Apply native
                # decisions once, before coverage, trace links and report projection.
                unbound,bound=set(),set()
                for catalog in scenario_catalogs:
                    unbound.update(catalog.get('unbound',()))
                    bound.update(set(catalog['removed']).difference(catalog.get('unbound',())))
                scopes=[]
                for i,row in enumerate(manifest.get('local_scopes',())):
                    if i in bound:continue
                    if i in unbound:
                        # The declared StepInfo times are evidence, not a Trace window.
                        identity={k:v for k,v in row.items() if k not in ('time_domain','start_us','end_us','start_ns','end_ns')}
                        row=dict(identity,operation_window_basis='stepinfo_unbound',marker_evidence=dict(step=row))
                    scopes.append(row)
                scopes.extend(row for catalog in scenario_catalogs for row in catalog['scopes'])
                manifest=dict(manifest,local_scopes=scopes)
            coverage=operation_execution_coverage(manifest.get('sources',()),manifest.get('local_scopes') or (),
                                                  include_sequences=True)
            executions=execution_lookup(coverage)
            profile=dict(pages=['overview','frame'],metric_kind='jank',metric_kinds=['jank'],has_baseline=has_baseline,
                report_name='codrax分析报告',report_subtitle='目标版本与基线版本对比' if has_baseline else '单组性能数据分析',
                target_metric_label='目标版本丢帧' if has_baseline else '丢帧总数',baseline_metric_label='基线版本丢帧',
                delta_metric_label='丢帧变化',metric_unit='',metric_digits=0,impact_unit='帧',impact_total=None,
                show_application_distribution=True,show_case_distribution=False,problem_overview_enabled=True,
                overview_conclusion_basis='displayed_first_conclusion')
            def assemble(by_id,summaries,counts,apps,platform=None):
                target,baseline=counts['target'],counts['baseline']
                core,distribution=aggregate(summaries,by_id,target,
                    displayed_first=profile['overview_conclusion_basis']=='displayed_first_conclusion',complete_counts=True,has_baseline=has_baseline)
                distribution=with_baseline_counts(distribution,by_id)
                app_rows=[dict(app_name=app,target_count=value[0],baseline_count=value[1])
                    for app,value in sorted(apps.items(),key=lambda item:(-item[1][0],item[0]))]
                from .report_issue_projection import issues_from_core,presentation_issues
                from .ledger_overview import VERSION
                ledger_report=any('ledger_heads' in card for card in summaries)
                issues=issues_from_core(core)
                if not ledger_report:issues+=presentation_issues(summaries,target,by_id)
                progress.observe(dict(phase='assemble_report'))
                data=_assemble_report(result=dict(jank_detection=manifest['config'].get('jank_detection') or {},
                    report_version_names=manifest['config'].get('report_version_names') or {}),
                    profile=profile,comparison_summary={},totals=ReportTotals(target,baseline,target,0),frames=summaries,
                    group_cases=GroupCases(issues,{}),roots=FrameCauseSummary(core,distribution),
                    accounting=ReportAccounting(app_rows))
                data['overview'].update(problem_aggregation_basis='displayed_first_conclusion' if
                    profile['overview_conclusion_basis']=='displayed_first_conclusion' else 'frame_primary_conclusion',
                    problem_aggregation_version=VERSION if ledger_report else 'supported-mechanism-overview/1')
                if has_baseline:data['overview']['root_cause_distribution_basis']='single_frame_first_conclusion'
                from .page_distribution import page_distribution
                progress.observe(dict(phase='page_distribution'))
                pages=page_distribution([],list(by_id.values()))
                if pages:
                    data['overview'].update(page_distribution=pages,page_coverage=dict(
                        target_count=sum(row['target_count'] for row in pages),
                        baseline_count=sum(row['baseline_count'] for row in pages)))
                from .application_checks import application_checks
                checks=application_checks(dict(frame_inventory=dict(source_counts=sources)))
                if checks:data['overview']['application_checks']=checks
                if any(row.get('side')=='baseline' and row.get('analysis_skipped') for row in sources):
                    data['overview']['version_comparison'].update(count_comparison_available=False,
                        baseline_statistics_complete=False,
                        baseline_analyzed=any(row.get('side')=='baseline' and row.get('status')=='observed' for row in sources),
                        frame_count_delta=None,frame_count_delta_ratio=None)
                from .operation_count_projection import business_step_key,business_step_keys,operation_comparison,numbered_step_aliases
                progress.observe(dict(phase='operation_comparison'))
                if executions:
                    data['overview']['operation_execution_coverage']=coverage
                profiles=[r for r in operation_profiles if platform is None or r['report_platform']==platform]
                business_only=bool(android_groups) and platform=='harmony'
                if android_groups:
                    selected=[]
                    for g in android_groups:
                        if platform is None:
                            if g['status']=='paired' or g['target_count'] or g['baseline_count']:selected.append(g)
                        elif g['status']=='paired':
                            if g['report_platform']==platform:selected.append(g)
                        else:
                            # Unpaired background callbacks with no jank do not
                            # participate in the comparison's observed counts.
                            android=platform=='unassigned'
                            n=g['android_count' if android else platform+'_count']
                            if not n:continue
                            target=(g['android_side']=='target')==android
                            selected.append(dict(g,target_count=n if target else 0,baseline_count=0 if target else n))
                    data['overview']['android_comparison_groups']=selected
                    # Keep observed counts and individual cards when the peer
                    # is absent. An unmatched population must not generate a
                    # delta, an operation ranking or a version regression.
                    unmatched=[g for g in selected if g['status']!='paired']
                    if unmatched:
                        data['overview']['version_comparison'].update(count_comparison_available=False,
                            frame_count_delta=None,frame_count_delta_ratio=None)
                    if (platform is None and not guest_selection) or len(unmatched)==len(selected):
                        # The combined view is an inventory. Each platform
                        # projects its own operation comparisons below.
                        if selected and platform:
                            android_side=selected[0]['android_side']
                            missing=android_side if platform!='unassigned' else (
                                'baseline' if android_side=='target' else 'target')
                            data['overview']['version_comparison']['unpaired_side']=missing
                        data['overview']['operation_comparison']=dict(status='unavailable',rows=[],
                            count_comparison_available=False)
                        return data
                    if unmatched:
                        paired={(source,g['application']) for g in selected if g['status']=='paired'
                                for source in g['source_ids']}
                        by_id={k:r for k,r in by_id.items() if (r['source_id'],r['scope'].get('application')) in paired}
                        profiles=[p for p in profiles if (p['source_id'],p['app_name']) in paired]
                if business_only:
                    profiles=[p for p in profiles if p.get('business_correspondence')=='same_execution_step_and_action']
                    steps=[{key:profile[key] for key in ('app_name','test_scene_name','execution_id',
                        'operation_index','atom_scene_operation','source_id','peer_source_id',
                        'peer_operation_index','peer_atom_scene_operation') if key in profile}
                        for profile in profiles if profile['side']=='target']
                    data['overview']['business_step_pairs']=steps
                    # Only observations of the two bound occurrences may enter
                    # an operation comparison. Keep every card in the census.
                    bound=business_step_keys(steps)
                    by_id={key:row for key,row in by_id.items() if business_step_key(row) in bound}
                else:
                    steps=[{key:p[key] for key in ('app_name','test_scene_name','execution_id','source_id',
                            'operation_index','atom_scene_operation','peer_source_id','peer_operation_index',
                            'peer_atom_scene_operation')} for p in profiles
                           if p['side']=='target' and 'peer_operation_index' in p] if platform is None else []
                    if steps:data['overview']['business_step_pairs']=steps
                comparison=data['overview']['operation_comparison']=operation_comparison(
                    by_id.values(),target,baseline,executions=executions,has_baseline=has_baseline,
                    numbered_steps=numbered_step_aliases(steps),
                    application_keys=((r['app_name'],r['test_scene_name'],r['atom_scene_operation']) for r in profiles),
                    alignment=() if business_only else (lane for lane in operation_alignment
                        if platform is None or lane.get('report_platform',lane['platform'])==platform),
                    complete=not excluded and
                    all(state in ('succeeded','completed','pass') for state in states) and
                    not any(row.get('analysis_skipped') or row.get('status')=='failed' for row in sources),
                    threshold_counts=() if business_only else (row for row in threshold_counts
                                      if platform is None or row['report_platform']==platform))
                if comparison['status']=='available' and app_rows and not business_only:
                    owners=ApplicationCounts(data['overview'],platform)
                    for observation in by_id.values():
                        owners.add(observation)
                    data['overview']['application_comparison']=owners.comparison(data['overview'],has_baseline)
                if manifest['config'].get('workbench_agent_policy') or manifest['config'].get('analysis_intent_id'):
                    data['overview']['version_problem_groups']=version_problem_groups(problem_index,by_id,comparison)
                active={(r['app_name'],r['test_scene_name'],r['atom_scene_operation']) for r in comparison['rows']}
                if profiles and active:
                    from .operation_validity import attach_screen
                    from perfsage import native_unit
                    permit=compute_admission.acquire(1,lambda:check_cancelled(cancelled)) if compute_admission else nullcontext()
                    with permit:
                        screen=native_unit.execute(dict(schema='native-operation-screen-request/1',
                            records=profiles),cancelled=cancelled)
                    attach_screen(comparison,screen['reviews'],by_id.values())
                if startup_states and active and not business_only:
                    progress.observe(dict(phase='startup_state_comparison'))
                    from perfsage import native_unit
                    aliases=application_aliases(comparison)
                    states_for_report=[]
                    for state in startup_states:
                        # Only Harmony main-thread records carry the lifecycle platform tag.
                        # Unbound unknowns have no thread and supply no startup marker.
                        if platform and state.get('main_thread_id') and (platform=='harmony')!=(state.get('platform')=='harmony'):
                            continue
                        _,case,name=operation_key({'scope':state['scope']})
                        key=(state['application'],case,name)
                        if key in aliases:
                            state=dict(state,application=aliases[key][0])
                        if (state['application'],case,name) not in active:continue
                        states_for_report.append(state)
                    if not states_for_report:return data
                    permit=compute_admission.acquire(1,lambda:check_cancelled(cancelled)) if compute_admission else nullcontext()
                    with permit:
                        startup=native_unit.execute(dict(schema='native-startup-state-comparison-request/1',
                            records=states_for_report),cancelled=cancelled)
                    by_operation={(row['app_name'],row['test_scene_name'],row['atom_scene_operation']):row
                        for row in startup['rows']}
                    for row in comparison['rows']:
                        startup_row=by_operation.get((row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
                        if startup_row:row['startup_state_comparison']=startup_row
                return data
            from .baseline_trace_links import save_source_operations
            save_source_operations(sources,manifest)
            data=assemble(by_id,summaries,counts,applications)
            platform_reports={}
            for platform in ('harmony','guest','unassigned'):
                if platform=='unassigned' and platform not in platform_counts:continue
                if platform not in platform_counts and not detected_platform_frames[platform]:continue
                rows={key:row for key,row in by_id.items() if (row.get('scope') or {}).get('report_platform')==platform}
                cards=[row['frame_card'] for row in rows.values() if row.get('side')=='target' and row.get('frame_card')]
                scoped=assemble(rows,cards,platform_counts[platform],platform_apps[platform],platform)
                platform_reports[platform]=dict(overview=scoped['overview'],frame_page_overview=scoped['frame']['overview'])
                if platform in detected_platform_frames:
                    platform_reports[platform]['detected_frame_count']=detected_platform_frames[platform]
            status='succeeded' if references and all(state in ('succeeded','completed','pass') for state in states) and not excluded else 'partial' if references else 'failed'
            observation.mark('assemble_overviews')
            return dict(schema='perfsage-vnext-analysis/1',frame_card_schema=SCHEMA,status=status,
                run_id=manifest['run_id'],analysis_fingerprint=fingerprint,sources=sources,
                **(dict(effective_operation_scopes=manifest['local_scopes'],
                        operation_marker_review={key:[item for c in scenario_catalogs for item in c[key]]
                                                 for key in ('incomplete','conflicts')}) if scenario_catalogs else {}),
                frame_problem_index=problem_index,
                **({'user_operation_replays':user_replays} if user_replays else {}),
                **({'drawing_series':drawing_series} if drawing_series else {}),
                coverage=dict(invalid_traces=sum(bool(row.get('skipped_invalid')) for row in sources)),
                report_layout=data['report_layout'],overview=data['overview'],frame_page_overview=data['frame']['overview'],
                baseline_frame_cards_available=True,
                **({'platform_reports':platform_reports} if platform_reports else {}),
                **({'inode_path_extraction':dict(source.io_paths.summary,failures=[dict(path=path,reason=reason)
                    for path,reason in source.io_paths.errors.items()])} if source.io_paths is not None else {}),
                findings=records,unit_count=len(references),analysis_mode='comparison' if has_baseline else 'single_dataset')
    except BaseException:
        records.close();raise


class FrameReportScan:
    """Collect the render inputs in the order findings are written."""
    def __init__(self,result,*,index_rows=False,packed=None,platform=None):
        from .report_conclusions import PreanalysisDetails
        self.packed={} if packed is None else packed
        self.platforms={platform:FrameReportScan({**result,**scoped,'platform_reports':{}},index_rows=index_rows,packed=self.packed,platform=platform)
            for platform,scoped in (result.get('platform_reports') or {}).items()}
        self.frame_offsets=[] if index_rows else None
        self.trace_members={}
        overview=with_supplemental_operations(result['overview'])
        self.application_counts=(ApplicationCounts(overview,platform) if not self.platforms
            and 'application_comparison' not in overview and overview.get('application_distribution')
            and (overview.get('operation_comparison') or {}).get('status')=='available' else None)
        self.evidence_details=PreanalysisDetails(overview)
        from .baseline_trace_links import BaselineTraceLinks
        self.baseline_links=BaselineTraceLinks(result)
        self.positions={'target':[],'baseline':[]}
        self.baseline_summaries={}
        from .summary_frame_review import candidate_frame_key, review_index
        self.candidates={}
        groups=[*((overview.get('operation_comparison') or {}).get('rows') or ()),
                *((overview.get('trace_frame_analysis') or {}).get('groups') or ())]
        for group in groups:
            for record in (group.get('agent_analysis') or {}).get('frame_comparisons') or ():
                if selection:=record.get('codrax_frame_selection'):
                    baseline=selection['baseline']
                    candidate=dict(baseline,frame_id=baseline['vsync_id'],status=None,codrax_selected=True)
                    key=(baseline['source_id'],baseline['thread_id'],baseline['vsync_id'],baseline['end_ns'])
                    self.candidates.setdefault(key,{})[candidate_frame_key(candidate)]=candidate
        for match in review_index(overview).values():
            if match and (candidates:=(match.get('operation_match') or {}).get('candidates')) and len(candidates)>1:
                for candidate in candidates:
                    if candidate.get('detail_key'):
                        key=(candidate['source_id'],candidate['thread_id'],candidate['frame_id'],candidate['end_ns'])
                        self.candidates.setdefault(key,{}).setdefault(candidate['detail_key'],candidate)
        self.candidate_positions={}
        from .ledger_overview import VERSION
        self.refresh_heads=overview.get('problem_aggregation_version')!=VERSION
        self.saved_targets={}
        self.include_baseline=self.refresh_heads and result.get('baseline_frame_cards_available')
        self.comparison=bool((result.get('report_layout') or {}).get('has_baseline'))
        records=result.get('findings')
        self.case_summaries=records.baseline_summaries if isinstance(records,CardRecords) else {}

    def add(self,index,row):
        if self.platforms:
            scoped=self.platforms.get((row.get('scope') or {}).get('report_platform'))
            if scoped:scoped.add(index,row)
            return
        if self.application_counts:
            self.application_counts.add(row)
        side=row.get('side')
        card=row.get('frame_card')
        if side in ('target','baseline'):
            key=self.baseline_links.key(row)
            self.baseline_links.add(key,row.get('source_id'))
            if self.frame_offsets is not None:self.trace_members[key,row.get('source_id')]=None
            if card and (sid:=self.baseline_links.aligned_source(card,row,key)):
                self.baseline_links.add(key,sid)
                if self.frame_offsets is not None:self.trace_members[key,sid]=None
        if self.frame_offsets is not None:
            pair=(card or {}).get('baseline')
            self.frame_offsets.append((index,(row.get('source_id'),row.get('thread_id'),row.get('end_ns')),
                (pair.get('source_id'),pair.get('thread_id'),pair.get('end_ns')) if pair else None))
        self._review(index,row)
        # Pair references may have count=1 for an already detected baseline
        # jank. Only the detected inventory belongs in the baseline list.
        if card is None or (side!='target' and not _baseline_jank(row)):return
        self.positions[side].append(index)
        if self.refresh_heads and 'ledger_heads' in card:
            card=card.copy()
            del card['ledger_heads']
        if side=='target' and self.refresh_heads:
            from .ledger_overview import project_heads
            project_heads((card,))
            if 'ledger_heads' in card or self.comparison:
                identity=row['observation_id']
                if 'ledger_heads' in card:
                    summary={k:card[k] for k in ('frame_key','ledger_heads','app_name','test_scene_name','atom_scene_operation') if k in card}
                else:
                    from .external_report import _frame_summary
                    from .report_conclusions import project_saved_conclusions
                    summary=_frame_summary(project_saved_conclusions(card))
                self.saved_targets[identity]=dict(observation_id=identity,count=row.get('count',1),
                                                  scope=row.get('scope'),frame_card=summary)
        if side=='baseline' and self.include_baseline:
            identity=row['observation_id']
            summary=self.case_summaries.get(identity) if card else None
            if summary is None:
                from .external_report import _frame_summary
                summary=_frame_summary(card)
            self.baseline_summaries[identity]=dict(observation_id=identity,side=side,
                metric_kind=row['metric_kind'],count=row.get('count',1),frame_card=summary)

    def _review(self,index,row):
        self.evidence_details.add(row)
        side=row.get('side')
        card=row.get('frame_card')
        if card and (original:=card.get('target' if side=='baseline' else 'baseline')):
            baseline_row = row if side=='baseline' else original
            key=(baseline_row.get('source_id'),baseline_row.get('thread_id'),original.get('vsync_id'),
                 baseline_row.get('end_ns'))
            for identity,candidate in self.candidates.get(key,{}).items():
                if baseline_row['start_ns']<=candidate['start_ns']<candidate['end_ns']:
                    priority = (side=='baseline', baseline_row['start_ns']==candidate['start_ns'], _baseline_jank(row))
                    if identity not in self.candidate_positions or priority>self.candidate_positions[identity][1]:
                        self.candidate_positions[identity]=(index,priority,'target' if side=='baseline' else 'baseline')

    def publication_index(self):
        """Retain no investigation answers or decoded cause graphs between revisions."""
        if self.platforms:
            return {key:scoped.publication_index() for key,scoped in self.platforms.items()}
        return self.positions,self.baseline_summaries,self.trace_members,self.frame_offsets,self.saved_targets

    def refresh(self,previous,reader,check):
        """Reuse static positions only. New comparisons and operation links belong to this revision."""
        if self.platforms:
            for key,scoped in self.platforms.items():
                scoped.refresh(previous[key],reader,check)
            return
        self.positions,self.baseline_summaries,self.trace_members,self.frame_offsets,self.saved_targets=previous
        for key,sid in self.trace_members:
            self.baseline_links.add(key,sid)
        # End time is the common lookup key. _review still verifies the exact
        # source, side, start, thread and candidate priority in publication order.
        requested={(sid,tid,end) for sid,_,tid,_,end in self.evidence_details.requested}
        requested.update((sid,tid,end) for sid,tid,_,end in self.candidates)
        if requested:
            for index,frame,pair in self.frame_offsets:
                if frame in requested or pair in requested:
                    check()
                    self._review(index,reader.finding_at(index))


    def candidate_details(self,reader,sources):
        from .legacy_report_adapter import _trace_url
        descriptions={row['source_id']:row for row in sources}
        details={}
        for candidates in self.candidates.values():
            for identity,candidate in candidates.items():
                start,end=candidate['start_ns'],candidate['end_ns']
                entry=dict(vsync_id=candidate['frame_id'],thread_id=candidate['thread_id'],
                           start_ns=start,end_ns=end,frame_duration_ms=(end-start)/1e6,
                           frame_status=candidate['status'])
                reference=descriptions.get(candidate['source_id']) or {}
                if path:=reference.get('path'):
                    entry['trace_url']=_trace_url(dict(evidence_refs=[path]))
                detail=dict(baseline=entry)
                if choice:=self.candidate_positions.get(identity):
                    page=reader.finding_at(choice[0])['frame_card']
                    field=choice[2]
                    detail['baseline']={**entry,**page[field]}
                    if not candidate.get('codrax_selected'):
                        detail['baseline']['frame_status']=candidate['status']
                    else:
                        detail['baseline']['duration_label']='整帧时长'
                    if trace:=(page.get('trace_evidence') or {}).get(field):
                        detail['trace_evidence']=dict(baseline=trace)
                    if field=='target' and page.get('key_evidence'):
                        detail['key_evidence']=page['key_evidence']
                if candidate.get('codrax_selected'):
                    baseline=detail['baseline']
                    baseline['duration_label']=baseline.get('duration_label') or 'doFrame 窗口时长'
                    baseline['codrax_window']={k:candidate[k] for k in ('thread_id','start_ns','end_ns')}
                    if identity not in self.candidate_positions:
                        baseline['measurement_note']='仅保存复核窗口，暂无该帧的预分析量测。'
                details[identity]=detail
        return details


REPORT_FIELDS=('report_layout','overview','frame_page_overview','baseline_frame_cards_available',
               'status','sources','platform_reports','effective_operation_scopes','drawing_series','user_operation_replays')


def render_chunks(path,transform=None,projection=None,*,gap_collection_status=None,frame_scan=None,run_dir=None):
    """Share the schema probe's pinned reader when publishing a saved result."""
    from .result_store import ResultReader
    reader=path if isinstance(path,ResultReader) else ResultReader(path)
    meta=reader.read(REPORT_FIELDS)
    if frame_scan is None:
        sources=meta.get('sources') or []
        missing_links=[s for s in sources if s.get('side') in ('target','baseline') and not s.get('report_operations')]
        coverage=meta['overview'].get('operation_execution_coverage') or {}
        executions=coverage.get('operation_index_coverage') or []
        need_sequences=not executions or 'display_execution_id' not in executions[0]
        manifest=(run_dir or reader.path.parent)/'import.json'
        if (missing_links or need_sequences) and manifest.is_file():
            from .run_store import read_json
            saved=read_json(manifest)
            if 'effective_operation_scopes' in meta:
                saved['local_scopes']=meta['effective_operation_scopes']
            if missing_links:
                from .baseline_trace_links import save_source_operations
                save_source_operations(missing_links,saved)
            if need_sequences and saved.get('local_scopes'):
                coverage=operation_execution_coverage(saved['sources'],saved['local_scopes'],include_sequences=True)
                for view in (meta,*(meta.get('platform_reports') or {}).values()):
                    view['overview']['operation_execution_coverage']=coverage
        frame_scan=FrameReportScan(meta)
        for index,row in enumerate(reader.iter_findings()):
            frame_scan.add(index,row)
    platforms=meta.get('platform_reports') or {}
    if platforms:
        from .summary_publication import empty_jank_scope
        ordered=[key for key in ('harmony','guest','unassigned') if key in platforms]
        counts={key:platforms[key]['overview']['version_comparison'] for key in ordered}
        for index,key in enumerate(ordered):
            view=dict(key=key,keys=ordered,first=index==0,last=index==len(ordered)-1)
            scope=platforms[key]
            if (meta.get('status','succeeded')=='succeeded' and counts[key].get('count_comparison_available',True)
                    and empty_jank_scope(meta['report_layout'],scope['overview'])):
                view['empty']=True
                view['other']=next((peer for peer,row in counts.items() if peer!=key and
                    (row.get('target_frame_count') or row.get('baseline_frame_count'))),None)
                # Keep the saved counts for report readers without projecting empty
                # operation tables, drawing series or frame evidence into the page.
                from .report import _render_projected
                data=dict(report_layout=meta['report_layout'],
                    overview=dict(version_comparison=counts[key]),
                    frame=dict(overview=scope['frame_page_overview'],items=[]))
                yield from _render_projected(projection(data) if projection else data,meta,transform,
                    scratch_dir=reader.path.parent,gap_collection_status=gap_collection_status,platform_view=view)
                continue
            yield from _render_scope(reader,{**meta,**scope},frame_scan.platforms[key],projection,
                transform,gap_collection_status,view)
    else:
        yield from _render_scope(reader,meta,frame_scan,projection,transform,gap_collection_status,None)


def _render_scope(reader,meta,frame_scan,projection,transform,gap_collection_status,platform_view):
    from .report import _render_projected
    positions=frame_scan.positions
    executions=execution_lookup(meta['overview'].get('operation_execution_coverage') or {})
    aliases=application_aliases(meta['overview'].get('operation_comparison'))
    frames=SavedFrameCards(reader,projection,positions=positions['target'],packed=frame_scan.packed,baseline_links=frame_scan.baseline_links,
                           executions=executions,aliases=aliases)
    data=dict(report_layout=meta['report_layout'],overview=with_supplemental_operations(meta['overview']),
        frame=dict(overview=meta['frame_page_overview'],items=[]))
    if meta.get('user_operation_replays'):
        data['frame']['user_operation_replays']=[r for r in meta['user_operation_replays']
            if platform_view is None or r['report_platform']==platform_view['key']]
    if meta.get('drawing_series'):data['frame']['drawing_series']=meta['drawing_series']
    if frame_scan.saved_targets:
        from .ledger_overview import VERSION
        from .problem_overview import aggregate
        from .report_issue_projection import issues_from_core
        total=data['overview']['version_comparison']['target_frame_count']
        targets=frame_scan.saved_targets
        core,distribution=aggregate((row['frame_card'] for row in targets.values()),targets,total,
            displayed_first=True,complete_counts=True,has_baseline=data['report_layout'].get('has_baseline'))
        data['overview']=dict(data['overview'],core_issues=core,issue_list=issues_from_core(core),
            problem_aggregation_version=VERSION,root_cause_distribution_basis='single_frame_first_conclusion',
            root_cause_distribution=distribution)
        for key in ('primary_core_issues','primary_root_cause_distribution'):
            data['overview'].pop(key,None)
    if data['report_layout'].get('has_baseline') and frame_scan.include_baseline:
        from .problem_overview import with_baseline_counts
        data['overview']=dict(data['overview'],root_cause_distribution=with_baseline_counts(
            data['overview'].get('root_cause_distribution') or [],frame_scan.baseline_summaries))
    if 'operation_comparison' not in data['overview']:
        from .operation_count_projection import operation_comparison
        totals=data['overview']['version_comparison']
        data['overview']=dict(data['overview'],operation_comparison=operation_comparison(
            reader.iter_findings(),totals['target_frame_count'],totals['baseline_frame_count'],executions=executions,
            has_baseline=data['report_layout'].get('has_baseline',False),
            complete=meta.get('status')=='succeeded' and totals.get('count_comparison_available',True)))
    if frame_scan.candidates:
        data['frame']['candidate_details']=frame_scan.candidate_details(reader,meta.get('sources') or [])
    if 'operation_comparison' in data['overview']:
        from .operation_count_projection import restore_count_deltas
        if frame_scan.application_counts:
            overview=data['overview']=dict(data['overview'])
            paired=data['report_layout']['has_baseline']
            apps=overview['application_comparison']=frame_scan.application_counts.comparison(overview,paired,rebuild=True)
            apps['rows'],_=application_statistics(overview,paired)
        data['overview']=dict(data['overview'],operation_comparison=restore_count_deltas(data['overview']['operation_comparison']))
        data['overview']=frame_scan.evidence_details.project(data['overview'],data['frame'].get('candidate_details'))
    if projection:
        data=projection(data)
    data['frame']['items']=frames
    if data['report_layout'].get('has_baseline'):
        data['frame']['baseline_items_available']=meta.get('baseline_frame_cards_available',False)
        if data['frame']['baseline_items_available']:
            data['frame']['baseline_items']=SavedFrameCards(reader,projection,positions=positions['baseline'],
                baseline_links=frame_scan.baseline_links,executions=executions,packed=frame_scan.packed,aliases=aliases)
    yield from _render_projected(data,meta,transform,scratch_dir=reader.path.parent,
        gap_collection_status=gap_collection_status,platform_view=platform_view)
