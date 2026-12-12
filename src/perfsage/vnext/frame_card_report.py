"""Publish final frame cards and counters without an analysis-result reducer."""
from collections import Counter,defaultdict
from collections import deque
from concurrent.futures import Future,ThreadPoolExecutor,wait
from contextlib import contextmanager
from threading import Event,Lock,local
from .frame_card_records import SCHEMA
from .platform_scope import application_display_name, frame_application_label
from .completed_reports import CompletedReportSource
from .external_rows import JsonRows
from perfsage.native_unit import NativeUnitRejected


class CardRecords:
    """One checked SQLite row at a time; no temporary result stream."""
    def __init__(self,source):
        self.source=source
        self.baseline_summaries={}
    def __iter__(self):
        for index in range(len(self.source.references)):
            for row in self.source.iter_records(index):
                if row.get('frame_card') is not None:yield row
    def close(self):self.source.__exit__(None,None,None)
    def summary_records(self):
        """All finalized target/baseline records, excluding large Trace evidence."""
        for index in range(len(self.source.references)):
            yield from self.source.iter_records(index,summary=True)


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
        read=getattr(self.rows,'summary_records',None)
        return self._selected(read() if read else self.rows)


class SavedFrameCards(JsonRows):
    """The existing renderer's read-only row protocol, backed by final output."""
    def __init__(self,reader,projection=None,*,positions,baseline_links=None):
        self.reader=reader
        self.projection=projection
        self.positions=positions
        self.baseline_links=baseline_links
        self._summary=None
    def __len__(self):return len(self.positions)
    def __iter__(self):
        for index in range(len(self)):yield self[index]
    def __getitem__(self,index):
        if isinstance(index,slice):return [self[i] for i in range(*index.indices(len(self)))]
        row=self.reader.finding_at(self.positions[index])
        card=dict(row['frame_card'],frame_count=row.get('count',1))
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
    from .external_report import _frame_summary
    from .phase_progress import PhaseProgress
    with PhaseProgress('frame_card_case',heartbeat_seconds=None,
            unit=source.references[index]['unit_identity'],phase='read_metadata',records=0) as progress:
        meta,records=source.read_case(index,['status','sources','overview_conclusion_basis','frame_card_schema',
            'frame_count_summary','detected_frame_counts_by_platform','operation_startup_states',
            'operation_threshold_counts','operation_radar_threshold_counts'])
        if meta.get('frame_card_schema')!=SCHEMA:
            raise NativeUnitRejected('committed case does not contain final frame-page records')
        progress.observe(dict(phase='read_records'))
        rows=[];baseline_summaries={}
        for row in records:
            page=row.get('frame_card')
            if page:
                summary=_frame_summary(page)
                if _baseline_jank(row):baseline_summaries[row['observation_id']]=summary
                summary=dict(summary,baseline_match={key:bool((page.get('baseline_match') or {}).get(key))
                    for key in ('matched','reference_only')})
                row=dict(row,frame_card=summary)
            rows.append(row)
            if len(rows)%128==0:progress.observe(dict(phase='read_records',records=len(rows)))
        progress.update(records=len(rows))
    return meta,rows,baseline_summaries


@contextmanager
def _case_projections(source,references,workers,cancelled,validate):
    """Bound read/verification overlap; one SQLite cache per worker, ordered output."""
    from .execution_control import check_cancelled
    if type(workers) is not int or workers<1:raise ValueError('publication workers must be a positive integer')
    width=min(workers,len(references))
    if width<2:
        def serial():
            for index,ref in enumerate(references):
                check_cancelled(cancelled);validate(ref)
                yield _project_case(source,index)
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
        return _project_case(state.source,index)
    pool=ThreadPoolExecutor(max_workers=width,thread_name_prefix='frame-publication')
    pending=deque();cursor=0
    def submit():
        nonlocal cursor
        ref=references[cursor]
        try:
            check_cancelled(cancelled);validate(ref)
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


def compose(manifest,references,fingerprint,implementation,*,cancelled,excluded=(),workers=1,compute_admission=None):
    from .problem_overview import aggregate,with_baseline_counts
    from .legacy_report_adapter import _assemble_report
    from .report_models import ReportTotals,GroupCases,FrameCauseSummary,ReportAccounting
    from .phase_progress import PhaseProgress
    from .execution_control import check_cancelled
    source=CompletedReportSource(references,cancelled)
    records=CardRecords(source)
    try:
        if any(row.get('io_map_deferred') or row.get('io_map_prepared') for row in manifest.get('sources',[])):
            from .inode_paths import InodePaths
            paths=InodePaths(manifest['sources'],cancelled)
            with PhaseProgress('inode_path_prepare',heartbeat_seconds=None,run_id=manifest['run_id'],
                    phase='collect_requests',total_units=len(references),completed_units=0,records=0) as progress:
                records_read=0
                for index,ref in enumerate(references):
                    with PhaseProgress('inode_path_collect',heartbeat_seconds=None,run_id=manifest['run_id'],
                            phase='collect_requests',unit=ref['unit_identity'],unit_index=index+1,
                            total_units=len(references),records=0) as unit_progress:
                        unit_records=0
                        for row in source.iter_records(index,summary=True,io_marks=True):
                            paths.collect_row(row)
                            records_read+=1;unit_records+=1
                            if unit_records%128==0:
                                unit_progress.observe(dict(phase='collect_requests',records=unit_records))
                        unit_progress.update(records=unit_records)
                    progress.update(completed_units=index+1,records=records_read)
                progress.observe(dict(phase='load_paths',total_files=len(paths.wanted)))
                paths.load(run_id=manifest['run_id'])
            source.io_paths=paths
        with PhaseProgress('frame_card_publication',heartbeat_seconds=None,run_id=manifest['run_id'],
                units=len(references),workers=workers,phase='read_cases',completed_units=0) as progress:
            expected={row['source_id']:row for row in manifest.get('sources',[])}
            owned=set();claimed=set();units=set();sources=[];summaries=[];by_id={};counts=Counter();states=[]
            applications=defaultdict(lambda:[0,0])
            platform_counts=defaultdict(Counter)
            detected_platform_frames=Counter()
            platform_apps=defaultdict(lambda:defaultdict(lambda:[0,0]))
            startup_states=[]
            threshold_counts=[]
            def count_jank(side,count,application,scope):
                column=0 if side=='target' else 1
                counts[side]+=count
                application=frame_application_label(scope,application)
                name=application_display_name(application,scope.get('application_environment'))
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
            with _case_projections(source,references,workers,cancelled,validate) as projections:
                for meta,rows,baseline_summaries in projections:
                    detected_platform_frames.update(meta.get('detected_frame_counts_by_platform') or {})
                    records.baseline_summaries.update(baseline_summaries)
                    states.append(meta['status'])
                    startup_states.extend(meta.get('operation_startup_states') or [])
                    threshold_counts.extend(meta.get('operation_threshold_counts') or
                                            meta.get('operation_radar_threshold_counts') or [])
                    for item in meta.get('sources',[]):
                        if item['source_id'] not in owned:sources.append(item);owned.add(item['source_id'])
                    census=meta.get('frame_count_summary')
                    if census is not None:
                        for item in census:
                            count_jank(item['side'],item['count'],item['application'],item)
                    for row in rows:
                        if row.get('metric_kind')=='jank' and census is None and row['observation_id'] not in by_id:
                            card=row.get('frame_card') or {}
                            scope=row.get('scope') or {}
                            count_jank(row['side'],row.get('count',1),card.get('app_name') or scope.get('application') or '',scope)
                        page=row.get('frame_card')
                        by_id[row['observation_id']]=row
                        if row.get('side')=='target' and page:summaries.append(page)
                    progress.observe(dict(phase='read_cases',completed_units=len(states),records=len(by_id)))
            progress.observe(dict(phase='aggregate_overview'))
            for item in excluded:
                original=expected.get(item.get('source_id')) or item
                if original.get('source_id') not in owned:sources.append(dict(original,**item));owned.add(original.get('source_id'))
            has_baseline=any(row.get('side')=='baseline' for row in manifest.get('sources',[]))
            profile=dict(pages=['overview','frame'],metric_kind='jank',metric_kinds=['jank'],has_baseline=has_baseline,
                report_name='codrax分析报告',report_subtitle='目标版本与基线版本对比' if has_baseline else '单组性能数据分析',
                target_metric_label='目标版本丢帧' if has_baseline else '丢帧总数',baseline_metric_label='基线版本丢帧',
                delta_metric_label='丢帧变化',metric_unit='',metric_digits=0,impact_unit='帧',impact_total=None,
                show_application_distribution=True,show_case_distribution=False,problem_overview_enabled=True,
                overview_conclusion_basis='displayed_first_conclusion')
            def assemble(by_id,summaries,counts,apps,platform=None):
                target,baseline=counts['target'],counts['baseline']
                core,distribution=aggregate(summaries,by_id,target,
                    displayed_first=profile['overview_conclusion_basis']=='displayed_first_conclusion',complete_counts=True)
                distribution=with_baseline_counts(distribution,by_id)
                app_rows=[dict(app_name=app,target_count=value[0],baseline_count=value[1])
                    for app,value in sorted(apps.items(),key=lambda item:(-item[1][0],item[0]))]
                from .report_issue_projection import issues_from_core,presentation_issues
                issues=issues_from_core(core)+presentation_issues(summaries,target,by_id)
                progress.observe(dict(phase='assemble_report'))
                data=_assemble_report(result=dict(jank_detection=manifest['config'].get('jank_detection') or {},
                    report_version_names=manifest['config'].get('report_version_names') or {}),
                    profile=profile,comparison_summary={},totals=ReportTotals(target,baseline,target,0),frames=summaries,
                    group_cases=GroupCases(issues,{}),roots=FrameCauseSummary(core,distribution),
                    accounting=ReportAccounting(app_rows))
                data['overview'].update(problem_aggregation_basis='displayed_first_conclusion' if
                    profile['overview_conclusion_basis']=='displayed_first_conclusion' else 'frame_primary_conclusion',
                    problem_aggregation_version='supported-mechanism-overview/1')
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
                from .operation_count_projection import operation_comparison
                progress.observe(dict(phase='operation_comparison'))
                data['overview']['operation_comparison']=operation_comparison(
                    by_id.values(),target,baseline,complete=not excluded and
                    all(state in ('succeeded','completed','pass') for state in states) and
                    not any(row.get('analysis_skipped') or row.get('status')=='failed' for row in sources),
                    threshold_counts=(row for row in threshold_counts
                                      if platform is None or row['report_platform']==platform))
                if startup_states:
                    progress.observe(dict(phase='startup_state_comparison'))
                    from perfsage import native_unit
                    from contextlib import nullcontext
                    permit=compute_admission.acquire(1,lambda:check_cancelled(cancelled)) if compute_admission else nullcontext()
                    with permit:
                        startup=native_unit.execute(dict(schema='native-startup-state-comparison-request/1',
                            records=startup_states),cancelled=cancelled)
                    by_operation={(row['app_name'],row['test_scene_name'],row['atom_scene_operation']):row
                        for row in startup['rows']}
                    for row in data['overview']['operation_comparison']['rows']:
                        comparison=by_operation.get((row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
                        if comparison:row['startup_state_comparison']=comparison
                return data
            from .baseline_trace_links import save_source_operations
            save_source_operations(sources,manifest)
            data=assemble(by_id,summaries,counts,applications)
            platform_reports={}
            for platform in ('harmony','guest'):
                if platform not in platform_counts and not detected_platform_frames[platform]:continue
                rows={key:row for key,row in by_id.items() if (row.get('scope') or {}).get('report_platform')==platform}
                cards=[row['frame_card'] for row in rows.values() if row.get('side')=='target' and row.get('frame_card')]
                scoped=assemble(rows,cards,platform_counts[platform],platform_apps[platform],platform)
                platform_reports[platform]=dict(overview=scoped['overview'],frame_page_overview=scoped['frame']['overview'])
                if platform in detected_platform_frames:
                    platform_reports[platform]['detected_frame_count']=detected_platform_frames[platform]
            status='succeeded' if references and all(state in ('succeeded','completed','pass') for state in states) and not excluded else 'partial' if references else 'failed'
            return dict(schema='perfsage-vnext-analysis/1',frame_card_schema=SCHEMA,status=status,
                run_id=manifest['run_id'],analysis_fingerprint=fingerprint,sources=sources,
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
    def __init__(self,result):
        from .report_conclusions import PreanalysisDetails
        self.platforms={platform:FrameReportScan({**result,**scoped,'platform_reports':{}})
            for platform,scoped in (result.get('platform_reports') or {}).items()}
        self.evidence_details=PreanalysisDetails(result['overview'])
        from .baseline_trace_links import BaselineTraceLinks
        self.baseline_links=BaselineTraceLinks(result)
        self.positions={'target':[],'baseline':[]}
        self.baseline_summaries={}
        from .summary_frame_review import candidate_frame_key, review_index
        self.candidates={}
        overview=result['overview']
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
        self.include_baseline=result.get('baseline_frame_cards_available')
        records=result.get('findings')
        self.case_summaries=records.baseline_summaries if isinstance(records,CardRecords) else {}

    def add(self,index,row):
        if self.platforms:
            scoped=self.platforms.get((row.get('scope') or {}).get('report_platform'))
            if scoped:scoped.add(index,row)
            return
        self.evidence_details.add(row)
        side=row.get('side')
        if side=='baseline':
            self.baseline_links.add(self.baseline_links.key(row),row.get('source_id'))
        # Pair references may have count=1 for an already detected baseline
        # jank. Only the detected inventory belongs in the baseline list.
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
        if card is None or (side!='target' and not _baseline_jank(row)):return
        self.positions[side].append(index)
        if side=='baseline' and self.include_baseline:
            identity=row['observation_id']
            summary=self.case_summaries.get(identity) if card else None
            if summary is None:
                from .external_report import _frame_summary
                summary=_frame_summary(card)
            self.baseline_summaries[identity]=dict(observation_id=identity,side=side,
                metric_kind=row['metric_kind'],count=row.get('count',1),frame_card=summary)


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


def render_chunks(path,transform=None,projection=None,*,gap_collection_status=None,frame_scan=None,run_dir=None):
    from .result_store import ResultReader
    reader=ResultReader(path)
    meta=reader.read(('report_layout','overview','frame_page_overview','baseline_frame_cards_available',
                      'status','sources','platform_reports'))
    if frame_scan is None:
        sources=meta.get('sources') or []
        if meta['report_layout'].get('has_baseline') and not any('report_operations' in s for s in sources):
            manifest=(run_dir or reader.path.parent)/'import.json'
            if manifest.is_file():
                from .baseline_trace_links import save_source_operations
                from .run_store import read_json
                save_source_operations(sources,read_json(manifest))
        frame_scan=FrameReportScan(meta)
        for index,row in enumerate(reader.iter_findings()):
            frame_scan.add(index,row)
    platforms=meta.get('platform_reports') or {}
    if platforms:
        ordered=[key for key in ('harmony','guest') if key in platforms]
        for index,key in enumerate(ordered):
            view=dict(key=key,keys=ordered,first=index==0,last=index==len(ordered)-1)
            yield from _render_scope(reader,{**meta,**platforms[key]},frame_scan.platforms[key],projection,
                transform,gap_collection_status,view)
    else:
        yield from _render_scope(reader,meta,frame_scan,projection,transform,gap_collection_status,None)


def _render_scope(reader,meta,frame_scan,projection,transform,gap_collection_status,platform_view):
    from .report import _render_projected
    positions=frame_scan.positions
    frames=SavedFrameCards(reader,projection,positions=positions['target'],baseline_links=frame_scan.baseline_links)
    data=dict(report_layout=meta['report_layout'],overview=meta['overview'],
        frame=dict(overview=meta['frame_page_overview'],items=[]))
    if data['report_layout'].get('has_baseline') and meta.get('baseline_frame_cards_available'):
        from .problem_overview import with_baseline_counts
        data['overview']=dict(data['overview'],root_cause_distribution=with_baseline_counts(
            data['overview'].get('root_cause_distribution') or [],frame_scan.baseline_summaries))
    if 'operation_comparison' not in data['overview']:
        from .operation_count_projection import operation_comparison
        totals=data['overview']['version_comparison']
        data['overview']=dict(data['overview'],operation_comparison=operation_comparison(
            reader.iter_findings(),totals['target_frame_count'],totals['baseline_frame_count'],
            complete=meta.get('status')=='succeeded' and totals.get('count_comparison_available',True)))
    if frame_scan.candidates:
        data['frame']['candidate_details']=frame_scan.candidate_details(reader,meta.get('sources') or [])
    if 'operation_comparison' in data['overview']:
        from .operation_count_projection import restore_count_deltas
        data['overview']=dict(data['overview'],operation_comparison=restore_count_deltas(data['overview']['operation_comparison']))
        data['overview']=frame_scan.evidence_details.project(data['overview'],data['frame'].get('candidate_details'))
    if projection:
        data=projection(data)
    data['frame']['items']=frames
    if data['report_layout'].get('has_baseline'):
        data['frame']['baseline_items_available']=meta.get('baseline_frame_cards_available',False)
        if data['frame']['baseline_items_available']:
            data['frame']['baseline_items']=SavedFrameCards(reader,projection,positions=positions['baseline'])
    yield from _render_projected(data,meta,transform,scratch_dir=reader.path.parent,
        gap_collection_status=gap_collection_status,platform_view=platform_view)
