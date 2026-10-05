"""Opt-in task-graph case analysis: observations, whole-scope facts and durable plans.

This module does not replace FrameReportService or trust pre-analysis labels as causes.
"""
from collections import defaultdict
from dataclasses import asdict
import logging
from .case_pipeline import CasePreparation, CasePopulation, CaseInvestigation, CaseResolution
from .active_diagnosis import ActiveDiagnosisOrchestrator
from .analysis_state import fingerprint
from .analysis_task_graph import AnalysisNode, AnalysisTaskGraph
from .problem_impact import estimate_impact
from .jank_delta import reconcile_jank_delta
from .case_scope_scan import scoped_scan, scan_reusable
from .analysis_fact_access import PreferredFactProvider
from .analysis_directions import DirectionPolicy
from .feature_verification import verify_features
from .wait_change import enrich_wait_findings
from .finding_links import link_findings, aggregate_cross_execution_clues
from .evidence_followup import follow_up_functions
from .thread_work_followup import inspect_thread_work
from .single_dataset_findings import enrich_single_dataset
from .investigation_strategy import assess_evidence,InvestigationStrategy
from .analysis_review import build_review
from .interval_findings import aggregate_interval_findings
from .function_statistics import FunctionStatisticsReader
from .blocking_statistics import BlockingStatisticsReader
from .analysis_focus import FocusPolicy, select_branches, deferred_branch_findings, partition_small_features
from .operation_investigation import representatives, resource_steps


def _public_scopes(scopes):
    """Drop per-frame working indexes after findings have been derived."""
    output=[]
    for scope in scopes:
        item={'scope':scope['scope']}
        if 'comparison' in scope: item['comparison']=scope['comparison']
        if 'distribution_comparison' in scope: item['distribution_comparison']=scope['distribution_comparison']
        for side in ('target','baseline'):
            item[side]={key:value for key,value in scope.get(side,{}).items()
                        if key not in {'frame_locations','interval_diagnostics'}}
        output.append(item)
    return output


def _alignment_audit(alignments):
    """Persist alignment coverage, not thousands of already-consumed pairs."""
    output=[]
    for bundle in alignments:
        alignment=bundle.get('alignment',{})
        matches=alignment.get('matches',[])
        quality=defaultdict(int)
        for match in matches: quality[match.get('quality','unknown')]+=1
        output.append(dict(operation_key=bundle.get('operation_key'),alignment=dict(
            schema_version=alignment.get('schema_version'),
            target_frame_count=alignment.get('target_frame_count',0),
            baseline_frame_count=alignment.get('baseline_frame_count',0),
            matched_frame_count=len(matches),quality_counts=dict(quality),
            unmatched_target_frame_count=len(alignment.get('unmatched_target_frame_keys',[])),
            unmatched_baseline_frame_count=len(alignment.get('unmatched_baseline_frame_keys',[])),
            algorithm=alignment.get('algorithm',{}))))
    return output


class PersistentFactAnalyzer(ActiveDiagnosisOrchestrator):
    def __init__(self, provider, state, fact_version, saved_fact_provider=None, function_statistics_provider=None, blocking_statistics_provider=None, **kwargs):
        # No hypothesis-exploration budget truncates whole-scope verification.
        super().__init__(PreferredFactProvider(provider, saved_fact_provider), max_trace_queries=2**63-1, **kwargs)
        self.state, self.fact_version = state, fact_version
        self.function_statistics=FunctionStatisticsReader(function_statistics_provider,state,fact_version) if function_statistics_provider is not None else None
        self.blocking_statistics=BlockingStatisticsReader(blocking_statistics_provider,state,fact_version) if blocking_statistics_provider is not None else None

    def _measure(self, key, fact_type, data):
        if not data.get('operation_first'):
            return super()._measure(key,fact_type,data)
        if (key,fact_type) in getattr(self,'statistics_closed_requests',set()):
            # Statistics explain this direction, but do not prove a raw tree path
            # discovered elsewhere. Keep that path's membership unknown, not false.
            return {},False
        record=self._query('target',key,fact_type,data)
        if record.get('status')=='empty':
            return {},bool(record.get('complete'))
        if record.get('status')!='available':
            return {},False
        return {s:v[0] for s,v in self._features(record).items()
            if (s[0]=='call' and ((v[1]>=3 and v[0]>=1000) or v[0]>=16667))
            or (s[0]=='wait' and v[0]>=2000)},bool(record.get('complete'))

    def _measure_many(self, keys, fact_type, data):
        if not data.get('operation_first'):
            return super()._measure_many(keys,fact_type,data)
        keys=list(dict.fromkeys(keys))
        self._query_many([('target',key,fact_type) for key in keys
                          if (key,fact_type) not in getattr(self,'statistics_closed_requests',set())],data)
        return {key:self._measure(key,fact_type,data) for key in keys}

    def _query(self, side, key, fact_type, data):
        identity=(side,key,fact_type)
        if identity in getattr(self,'_cache',{}): return self._cache[identity]
        row=data[side+'_by_key'][key]
        statistic={'trace_path_id':str(row['trace_path_id']),'function_name':str(row['function_name'])}
        if fact_type=='frame_wakeup_tree' and self.blocking_statistics is not None and (side,key) not in self.blocking_statistics.results:
            self.blocking_statistics.read(side,statistic,row)
        if fact_type=='frame_call_tree' and self.function_statistics is not None and (side,key) not in self.function_statistics.results:
            self.function_statistics.read(side,statistic,row)
        cache_key=fingerprint(['trace_fact_raw_v2',self.fact_version,side,row,fact_type])
        result=self.state.get(cache_key)
        if result is not None:
            if hasattr(self,'_cache'): self._cache[identity]=result
            return result
        result=super()._query(side,key,fact_type,data)
        original=self.trace_provider.last.pop(identity,None) if self.trace_provider is not None and hasattr(self.trace_provider,'last') else None
        if original is not None and result.get('status') in {'available','empty'}:
            result['raw_facts']=original.facts; result['source']=dict(original.source)
        if result.get('status') in {'available','empty'}: self.state.put(cache_key,result)
        return result

    def _query_many(self, requests, data):
        requests=list(requests); cache_keys={}; missing=[]
        statistic_groups=defaultdict(list)
        for side,key,fact_type in requests:
            identity=(side,key,fact_type)
            if identity in getattr(self,'_cache',{}): continue
            row=data[side+'_by_key'][key]
            statistic={'trace_path_id':str(row['trace_path_id']),'function_name':str(row['function_name'])}
            if fact_type=='frame_wakeup_tree' and self.blocking_statistics is not None and (side,key) not in self.blocking_statistics.results:
                statistic_groups[(side,'blocking')].append((statistic,row))
            if fact_type=='frame_call_tree' and self.function_statistics is not None and (side,key) not in self.function_statistics.results:
                statistic_groups[(side,'function')].append((statistic,row))
            cache_key=fingerprint(['trace_fact_raw_v2',self.fact_version,side,row,fact_type])
            cache_keys[identity]=cache_key
        for (side,kind),items in statistic_groups.items():
            reader=self.blocking_statistics if kind=='blocking' else self.function_statistics
            reader.read_many(side,items)
        cached=self.state.get_many(cache_keys.values())
        for identity,cache_key in cache_keys.items():
            if cache_key in cached: self._cache[identity]=cached[cache_key]
            else: missing.append(identity)
        if missing:
            ActiveDiagnosisOrchestrator._query_many(self,missing,data)
            writes={}
            for identity in missing:
                result=self._cache[identity]
                original=self.trace_provider.last.pop(identity,None)
                if original is not None and result.get('status') in {'available','empty'}:
                    result['raw_facts']=original.facts; result['source']=dict(original.source)
                if result.get('status') in {'available','empty'}:
                    writes[cache_keys[identity]]=result
            self.state.put_many(writes)
        return [self._cache[(side,key,fact_type)] for side,key,fact_type in requests]


class UnifiedCaseAnalyzer:
    """Consumes one already loaded case; database/download adapters remain external."""
    def __init__(self, state, trace_provider=None, *, mode='difference', fact_version='1',
                 interaction_matching=False, selector=None, saved_fact_provider=None, direction_policy=None,
                 scan_executor=None, history_reference=None, function_statistics_provider=None, blocking_statistics_provider=None,
                 problem_history=None, focus_policy=None):
        self.state = state
        self.mode = mode
        self.selector = selector
        self.direction_policy = direction_policy or DirectionPolicy()
        self.scan_executor = scan_executor
        self.history_reference = history_reference
        self.problem_history = problem_history
        self.focus_policy = focus_policy if isinstance(focus_policy, FocusPolicy) else FocusPolicy(**(focus_policy or {}))
        self.reader = PersistentFactAnalyzer(trace_provider, state, fact_version, saved_fact_provider,
            function_statistics_provider=function_statistics_provider,
            blocking_statistics_provider=blocking_statistics_provider,
            analysis_mode=mode, interaction_matching=interaction_matching)

    def run(self, context, *, checkpoint=None):
        """Compose preparation, statistics, evidence resolution and public report projection."""
        from .diagnosis_orchestrator import _frame_key
        preparation = self._prepare_case_population(context)
        population = self._scan_case_statistics(preparation)
        hypotheses = self._merge_case_plans(population.hypotheses, preparation.prepared,
            population.scan, preparation.selection, checkpoint)
        jank_keys = {_frame_key(row) for row in preparation.prepared['target_jank']}
        investigation = self._investigate_case_population(hypotheses, preparation.prepared,
            preparation.source, population.statistics_events, jank_keys)
        resolution = self._resolve_case_evidence(preparation, population, investigation, jank_keys)
        return self._assemble_case_report(preparation, population, investigation, resolution, jank_keys)

    def _prepare_case_population(self, context):
        """Prepare caller-isolated rows, reader state, branch selection and cache identity."""
        context = dict(context)
        for side in ('target', 'baseline'):
            context[side] = {name: rows.to_dict('records') if hasattr(rows, 'to_dict') else rows
                             for name, rows in context.get(side, {}).items()}
            # Legacy preparation annotates frame rows with priors. Keep caller tables untouched.
            context[side]['frames'] = [dict(r) for r in context[side].get('frames', [])]
        reader = self.reader
        reader._cache, reader._events = {}, []
        reader._query_count, reader._timeline = 0, None
        reader.statistics_closed_requests = set()
        if reader.function_statistics is not None: reader.function_statistics.results={}
        if reader.blocking_statistics is not None: reader.blocking_statistics.results={}
        reader._capabilities, reader._retrieval = None, None
        history_token = self.problem_history.prepare(context) if self.problem_history else None
        prepared = reader._prepare(context, align=False)
        prepared['operation_first'] = True
        prepared['matching_requested_keys'] = []
        # Per-frame converted load/priority/IO/caller facts are deliberately
        # kept outside the large frame rows.  Make them available to the
        # second-hop wait diagnosis so a scheduler state is not presented as
        # the final cause.
        prepared['system_observations'] = list(context.get('system_observations', []))
        history_operations = [p['predicate']['operation'] for archive in (history_token or {}).get('archives',[])
                              if archive.get('scope') == prepared['scope']
                              for p in archive['problems'] if p.get('predicate')]
        selection = select_branches(prepared, self.focus_policy, history_operations)
        from .distribution_analysis import backend_identity, ALGORITHM_VERSION
        statistics_backend=backend_identity() if self.mode=='difference' else {'status':'not_applicable'}
        source = fingerprint(['operation_population_identity_v14_state_remainders',ALGORITHM_VERSION,statistics_backend,context, self.mode, reader.fact_version, asdict(self.direction_policy),
                              asdict(self.focus_policy), selection['selected_frame_keys']])
        selected_keys = set(selection['selected_frame_keys'])
        deferred_keys = set(selection['deferred_frame_keys'])
        return CasePreparation(context, prepared, history_token, selection, source,
                               selected_keys, deferred_keys, statistics_backend)

    def _scan_case_statistics(self, preparation):
        """Scan selected scopes and close branches already explained by existing statistics."""
        reader = self.reader
        context = preparation.context
        prepared = preparation.prepared
        source = preparation.source
        selected_keys = preparation.selected_keys
        deferred_keys = preparation.deferred_keys
        selection = preparation.selection
        # Raw light data are scanned, rather than injecting prebuilt problem results.
        scan_key = fingerprint(['unified_operation_scan_v1', source])
        scan = self.state.get(scan_key)
        if not scan_reusable(scan):
            reader._trace(reader._events, 'macro_scan', '扫描用例基础事实',
                '按执行和操作隔离，先观察帧量、送显与节奏，再定位异常帧集合。', next_step='对定位范围按需取证')
            # The scan is CPU-bound Python work.  Threading operation scopes is
            # slower under the GIL, while this whole result already has a
            # durable case-level cache immediately above.
            scan = scoped_scan(reader, prepared, self.direction_policy)
            if scan_reusable(scan):
                self.state.put(scan_key, scan)
        hypotheses = list(scan['hypotheses'])
        resource_audit=[]
        if self.mode=='difference':
            resource_plans,resource_audit=resource_steps(context.get('system_observations',[]),prepared)
            hypotheses.extend(resource_plans)
            reader._trace(reader._events,'resource_scan','检查资源差异并安排取证',
                '按同操作同次执行比较已有资源观测值；缺数据不补零，变化仅作为调查线索。',
                planned_steps=len(resource_plans),unknown_checks=sum(r['status']=='unknown' for r in resource_audit),
                next_step='按方向检查代表丢帧')
        # Stop low-impact scope branches before prefetch. Restrict both candidate
        # and query membership; the unmatched-target fallback must obey this too.
        selected_hypotheses = []
        for hypothesis in hypotheses:
            members = [k for k in hypothesis['impact_candidate_frame_keys'] if k in selected_keys]
            if members:
                selected_hypotheses.append(dict(hypothesis,impact_candidate_frame_keys=members,
                    query_frame_keys=[k for k in hypothesis.get('query_frame_keys',[]) if k in selected_keys]))
        hypotheses = selected_hypotheses
        from .statistics_first import load_statistics, assess_statistics
        def load_existing(ctx):
            load_statistics(ctx['hypotheses'],reader,prepared)
            return dict(context=ctx,cacheable=False)
        def assess_existing(ctx):
            assessment=assess_statistics(ctx['hypotheses'],reader,prepared,self.mode,
                                         self.direction_policy.minimum_work_ms)
            return dict(context=dict(ctx,statistics_assessment=assessment),cacheable=False)
        statistics_graph=AnalysisTaskGraph([
            AnalysisNode('load_existing_statistics','读取异常范围已有函数和阻塞统计，不提取Trace',load_existing,verification=True),
            AnalysisNode('assess_existing_statistics','判断已有证据是否已回答当前异常方向，仅保留未解释分支',assess_existing,verification=True),
        ],self.state,routes={'load_existing_statistics':('assess_existing_statistics',)})
        statistics_result=statistics_graph.run(fingerprint(['statistics_first',source]),'load_existing_statistics',
            dict(source=source,scope=prepared['scope'],hypotheses=hypotheses))
        statistics=statistics_result['context'].get('statistics_assessment',
            dict(hypotheses=hypotheses,findings=[],decisions=[],closed_requests=[]))
        hypotheses=statistics['hypotheses']
        reader.statistics_closed_requests={tuple(r) for r in statistics['closed_requests']}
        logging.getLogger('perfsage.pipeline').info(
            'stage=statistics_assessment event=completed findings=%d explained_branches=%d '
            'needs_trace_branches=%d avoided_tree_requests=%d',len(statistics['findings']),
            sum(d['status']=='explained' for d in statistics['decisions']),
            sum(d['status']=='needs_trace' for d in statistics['decisions']),len(statistics['closed_requests']))
        logging.getLogger('perfsage.pipeline').info(
            'stage=analysis_focus event=completed status=completed selected_frames=%d total_frames=%d '
            'deferred_frames=%d selected_branches=%d total_branches=%d',
            len(selected_keys),len(selected_keys)+len(deferred_keys),len(deferred_keys),
            sum(b['status']=='selected' for b in selection['branches']),len(selection['branches']))
        return CasePopulation(scan,resource_audit,statistics,statistics_result['events'],hypotheses)

    def _merge_case_plans(self, hypotheses, prepared, scan, selection, checkpoint):
        """Coalesce identical scope/location/fact requests, retaining original fallback observations."""
        reader = self.reader
        # Several light observations in the same scope frequently request the
        # same call/wakeup tree.  Acquire and aggregate that fact once, then keep
        # the original observations only as fallback descriptions when the fact
        # does not explain them.  This is evidence-plan reuse, not dropped scope.
        direct=[]; merged={}
        for hypothesis in hypotheses:
            fact_type=hypothesis.get('evidence_plan',{}).get('fact_type')
            if not fact_type:
                direct.append(hypothesis); continue
            key=fingerprint([hypothesis.get('scope'),hypothesis.get('location',{}),fact_type])
            bucket=merged.setdefault(key,dict(hypothesis,
                hypothesis_id=fingerprint(['shared_evidence_plan',key]),
                kind='shared_evidence_plan',statement='核查该范围内的%s证据' % fact_type,
                impact_candidate_frame_keys=[],query_frame_keys=[],merged_hypotheses=[],
                resource_evidence=[]))
            bucket['impact_candidate_frame_keys'].extend(hypothesis.get('impact_candidate_frame_keys',[]))
            bucket['query_frame_keys'].extend(hypothesis.get('query_frame_keys',[]))
            bucket['merged_hypotheses'].append(hypothesis)
            bucket['resource_evidence'].extend(hypothesis.get('resource_evidence') or [])
        for bucket in merged.values():
            bucket['impact_candidate_frame_keys']=sorted(set(bucket['impact_candidate_frame_keys']))
            bucket['query_frame_keys']=representatives(bucket['query_frame_keys'],prepared['target_by_key'])
        hypotheses=direct+list(merged.values())
        logging.getLogger('perfsage.pipeline').info(
            'stage=operation_investigation event=completed operations=%d target_janks=%d '
            'discovery_requests=%d full_frame_matching=disabled',len(scan['scopes']),len(prepared['target_jank_keys']),
            sum(len(h.get('query_frame_keys',[])) for h in hypotheses if h.get('evidence_plan',{}).get('fact_type')))
        reader._trace(reader._events,'evidence_plan_merge','合并重复取证计划',
            '同一范围内相同事实只提取和聚合一次，原始现象保留用于无法解释时回退。',
            next_step='执行去重后的取证任务',direct_plans=len(direct),shared_plans=len(merged),status='completed')
        if checkpoint is not None:
            checkpoint('scan', dict(schema_version='unified_case_scan/0.1', scope=prepared['scope'],
                mode=self.mode, macro_scopes=_public_scopes(scan['scopes']),
                target_jank_count=len(prepared['target_jank_keys']),
                analysis_status='scan_completed', root_causes_confirmed=False, analysis_focus=selection))
        for scope in scan['scopes']:
            active = [dict(metric=d['metric'], affected_frames=len(d['measurements']), fact_type=d['fact_type'])
                      for d in scope['directions'] if d['measurements']]
            reader._trace(reader._events, 'direction_scan', '判断已有事实指向的方向',
                '分别观察各项指标；多个方向可同时探查，未发现可执行方向时保留现象。',
                next_step='按实际命中帧选取事实类型', scope=scope['scope'], directions=active, status='completed')
        return hypotheses

    def _investigate_case_population(self, hypotheses, prepared, source, statistics_events, jank_keys):
        """Prefetch the fact union and execute the existing evidence graph."""
        reader = self.reader
        problems, traces, investigations = [], list(statistics_events), []
        measured_cache={}
        # Every remaining plan is deterministic at this point.  Prefetch the
        # union once per fact type so the bridge can group all frames by Trace;
        # per-plan execution below then reads only the in-memory measurement
        # cache.  This changes transport shape, not evidence coverage.
        prefetch=defaultdict(set)
        for hypothesis in hypotheses:
            fact_type=hypothesis.get('evidence_plan',{}).get('fact_type')
            if fact_type:
                prefetch[fact_type].update(hypothesis.get('query_frame_keys',[]))
        for fact_type,keys in sorted(prefetch.items()):
            for key,result in reader._measure_many(sorted(keys),fact_type,prepared).items():
                measured_cache[(key,fact_type)]=result
        reader._trace(reader._events,'evidence_prefetch','批量提取已确定的证据',
            '按事实类型合并全部已确定查询，并由数据接口按Trace复用解析。',
            next_step='使用内存事实执行各范围验证',
            fact_types={kind:len(keys) for kind,keys in prefetch.items()},status='completed')
        def inspect(ctx):
            hypothesis = ctx['hypothesis']
            fact_type = ctx['fact_type']
            values_by_frame, complete_by_frame = {}, {}
            missing=[key for key in hypothesis['query_frame_keys'] if (key,fact_type) not in measured_cache]
            if missing:
                for key,result in reader._measure_many(missing,fact_type,prepared).items():
                    measured_cache[(key,fact_type)]=result
            for key in hypothesis['query_frame_keys']:
                values, complete = measured_cache[(key,fact_type)]
                values_by_frame[key] = [dict(signature=list(sig), value_us=value) for sig, value in values.items()]
                complete_by_frame[key] = complete
            for key in hypothesis['impact_candidate_frame_keys']:
                complete_by_frame.setdefault(key, False)
            # Keep facts separate from the causal claim. Differences are observations.
            evidence = {'fact_type': fact_type, 'values_by_frame': values_by_frame,
                        'complete_by_frame': complete_by_frame}
            result = dict(ctx, evidence=evidence)
            return dict(context=result, cacheable=all(complete_by_frame.values()))

        def aggregate(ctx):
            grouped = defaultdict(list)
            evidence = ctx['evidence']
            for key, values in evidence['values_by_frame'].items():
                for value in values:
                    grouped[fingerprint(value['signature'])].append(dict(value, frame_key=key))
            findings = []
            for feature, measurements in grouped.items():
                members = sorted({m['frame_key'] for m in measurements})
                if not set(members) & jank_keys:
                    continue
                signature = measurements[0]['signature']
                text = (' → '.join(signature[2]) if signature[0] == 'call'
                        else '%s等待%s' % (signature[1], signature[2]))
                unknown = [k for k, complete in evidence['complete_by_frame'].items()
                           if not complete and k not in members]
                findings.append(dict(problem_id=fingerprint([ctx['scope'],ctx['hypothesis'].get('location'),feature]),
                    scope=ctx['scope'], location=ctx['hypothesis'].get('location', {}), result_type='phenomenon', title=text,
                    description='目标丢帧中存在重复调用或较长等待', evidence_basis='target_feature',
                    evidence=measurements, unknown_frame_keys=unknown,
                    investigation_origin=ctx['hypothesis']['kind'],
                    resource_evidence=ctx['hypothesis'].get('resource_evidence'),
                    affected_jank_frames=len(set(members) & jank_keys),
                    impact=estimate_impact(members, [], self.mode), root_causes=[],
                    action=('核查%s的重复调用是否使用相同输入、结果是否可复用。' % text if signature[0]=='call'
                            else '核查%s提交的具体任务及返回值使用位置，确认是否必须同步等待。' % text)))
            return dict(context=dict(ctx, findings=findings))

        def explain_wait(ctx):
            """Second-hop diagnosis: scheduler state is a route, not a cause."""
            findings=enrich_wait_findings(ctx.get('findings',[]),reader,prepared,'target')
            explained=sum(p.get('diagnosis_status')=='explained' for p in findings)
            unresolved=sum(p.get('diagnosis_status')=='needs_more_evidence' for p in findings)
            reader._trace(reader._events,'wait_cause_resolution','下钻等待状态的直接原因',
                'Runnable继续核查优先级和同帧竞争线程；Sleep沿阻塞树查找直接上游线程及其调度状态。',
                next_step='按需提取阻塞线程实际执行函数',explained=explained,
                unresolved=unresolved,status='completed')
            return dict(context=dict(ctx,findings=findings,
                wait_cause_resolution={'explained':explained,'unresolved':unresolved}))

        nodes = [AnalysisNode('inspect','按定位范围核查具体函数或等待事实',inspect,
                              version='7', verification=True),
                 AnalysisNode('assess','区分已发现特征、证据未命中与资料不足',assess_evidence,version='1',verification=True),
                 AnalysisNode('aggregate','按实际特征组织现象，未知收益不填零',aggregate,version='6',verification=True),
                 AnalysisNode('explain_wait','沿阻塞树或调度竞争事实解释等待原因',explain_wait,
                              version='1',verification=True)]
        graph = AnalysisTaskGraph(nodes,self.state,self.selector, routes=InvestigationStrategy())
        for h in hypotheses:
            fact_type = h['evidence_plan'].get('fact_type')
            if not fact_type:
                # A light observation without a concrete investigation path stays an observation.
                problems.append(dict(problem_id=h['hypothesis_id'], result_type='phenomenon',
                    scope=h['scope'], location=h.get('location', {}),
                    title=h['statement'], impact=estimate_impact(h['impact_candidate_frame_keys'], [], self.mode),
                    root_causes=[], evidence=[], direction_evidence=h.get('direction_evidence'),
                    action=None, observation_kind=h.get('kind'),
                    stop_reason='no_concrete_investigation_step'))
                continue
            outcome = graph.run(h['hypothesis_id'],'inspect',
                dict(source=source,scope=h['scope'],hypothesis=h,fact_type=fact_type,evidence={}))
            traces.extend(outcome['events'])
            assessment=outcome['context'].get('assessment',{'status':'execution_incomplete'})
            investigations.append(dict(hypothesis_id=h['hypothesis_id'],statement=h['statement'],
                scope=h['scope'],fact_type=fact_type,assessment=assessment,stop_reason=outcome['stop_reason'],
                origin=h.get('kind'),resource_evidence=h.get('resource_evidence')))
            reader._trace(reader._events,'investigation_assessment','完成本轮证据核查',
                {'feature_observed':'发现具体特征，继续核查同类操作的影响范围。',
                 'feature_not_observed':'完整资料未命中当前探查特征，保留原始现象，不升级为根因。',
                 'facts_incomplete':'所需事实不完整，保留未知，不当作已排除。'}.get(assessment['status'],'当前取证步骤未完成，保留已有结果。'),
                next_step='核查影响范围' if assessment['status']=='feature_observed' else '保留现象并结束当前探查路径',
                hypothesis_id=h['hypothesis_id'],assessment=assessment,status='completed')
            findings = outcome['context'].get('findings', [])
            if findings:
                problems.extend(findings)
            else:
                for original in h.get('merged_hypotheses',[h]):
                    # The original interval observation is appended once from the
                    # scope scan below.  Its call-tree and wakeup-tree investigation
                    # routes are alternative probes, not two additional problems.
                    if original.get('kind') == 'interval_investigation':
                        continue
                    problems.append(dict(problem_id=original['hypothesis_id'],result_type='phenomenon',title=original['statement'],
                        scope=original['scope'], location=original.get('location', {}),
                        impact=estimate_impact(original['impact_candidate_frame_keys'],[],self.mode),root_causes=[],evidence=[],
                        direction_evidence=original.get('direction_evidence'),
                        observation_kind=original.get('kind'),stop_reason=outcome['stop_reason'],action=None))
        return CaseInvestigation(problems,traces,investigations,measured_cache,explain_wait)

    def _resolve_case_evidence(self, preparation, population, investigation, jank_keys):
        """Resolve features through the ordered verification/dependency graph."""
        reader = self.reader
        prepared = preparation.prepared
        source = preparation.source
        selection = preparation.selection
        scan = population.scan
        statistics = population.statistics
        problems = investigation.problems
        measured_cache = investigation.measured_cache
        explain_wait = investigation.explain_wait
        # A signature groups observations, never promotes them to an established cause.
        unique = {}
        for p in problems:
            previous = unique.get(p['problem_id'])
            if previous and p.get('evidence') and previous.get('evidence'):
                measurements = {m['frame_key']: m for m in previous['evidence'] + p['evidence']}
                p['evidence'] = list(measurements.values())
                p['impact'] = estimate_impact(sorted(measurements), [], self.mode)
                p['affected_jank_frames'] = len(set(measurements) & jank_keys)
                p['unknown_frame_keys'] = sorted((set(previous['unknown_frame_keys']) |
                    set(p['unknown_frame_keys'])) - set(measurements))
            unique[p['problem_id']] = p
        retained, deferred_features = partition_small_features(list(unique.values()),prepared,measured_cache,self.focus_policy)
        selection['deferred_feature_count'] = len(deferred_features)
        if deferred_features:
            logging.getLogger('perfsage.pipeline').info(
                'stage=analysis_focus event=completed status=completed level=feature retained=%d deferred=%d',
                len(retained),len(deferred_features))
        # Expand raw features before classifying causes. A representative owner
        # must never be extrapolated to other executions with the same symptom.
        def verify_scope(ctx):
            return dict(context=dict(ctx,findings=verify_features(ctx['findings'],prepared,reader,'optimization')),cacheable=False)
        def supplement(ctx):
            return dict(context=dict(ctx,followups=follow_up_functions(ctx['findings'],reader,prepared,'optimization')),cacheable=False)
        def explain_functions(ctx):
            calls=[p for p in ctx['findings'] if p.get('evidence') and p['evidence'][0]['signature'][0]=='call']
            others=[p for p in ctx['findings'] if not p.get('evidence') or p['evidence'][0]['signature'][0]!='call']
            return dict(context=dict(ctx,findings=others+enrich_single_dataset(calls,reader,prepared)),cacheable=False)
        def inspect_work(ctx):
            return dict(context=dict(ctx,findings=inspect_thread_work(ctx['findings'],reader,prepared)),cacheable=False)
        def match_frames(ctx):
            from .operation_reference import match_target_janks
            audit=match_target_janks(prepared) if self.mode=='difference' else {'status':'not_applicable'}
            return dict(context=dict(ctx,frame_matching=audit),cacheable=False)
        def inspect_intervals(ctx):
            from .interval_investigation import investigate_intervals
            findings,audit=investigate_intervals(ctx['findings'],reader,prepared) if self.mode=='difference' else (ctx['findings'],{'status':'not_applicable'})
            return dict(context=dict(ctx,findings=findings,interval_investigation=audit),cacheable=False)
        def resolve_function_dependencies(ctx):
            from .function_wait_links import resolve_function_waits
            findings,audit=resolve_function_waits(ctx['findings'],reader,prepared)
            # Only newly associated function waits need the second work pass.
            fresh=[dict(p,evidence=[]) for p in findings if p.get('function_wait_evidence')]
            inspected=inspect_thread_work(fresh,reader,prepared)
            by_id={p['problem_id']:p for p in inspected}
            for p in findings:
                update=by_id.get(p['problem_id'])
                if update and update.get('thread_work_evidence'):
                    p['thread_work_evidence']=p.get('thread_work_evidence',[])+update['thread_work_evidence']
                    p['action']=update.get('action')
            return dict(context=dict(ctx,findings=findings,function_wait_resolution=audit),cacheable=False)
        def compare_operation(ctx):
            from .operation_comparison import compare_operations
            findings=ctx['findings']+statistics['findings']
            if self.mode=='difference':
                findings=compare_operations(findings,reader,prepared,scan['scopes'])
            return dict(context=dict(ctx,findings=findings),cacheable=False)
        resolution = AnalysisTaskGraph([
            AnalysisNode('verify_scope','逐帧核查同类操作，保留未命中与未知',verify_scope,verification=True),
            AnalysisNode('supplement','按函数等待证据补充阻塞关系',supplement,verification=True),
            AnalysisNode('explain_functions','拆分函数次数、单次耗时和调度状态变化',explain_functions,verification=True),
            AnalysisNode('explain_wait','逐帧区分阻塞方与调度原因',explain_wait,version='3',verification=True),
            AnalysisNode('inspect_thread_work','提取实际阻塞区间的线程函数，定位执行内容',inspect_work,verification=True),
            AnalysisNode('compare_operation','对比同操作及对应区间的基线证据，不依赖逐帧匹配',compare_operation,verification=True),
            AnalysisNode('inspect_intervals','限量核查重点丢帧区间及持续耗时风险',inspect_intervals,verification=True),
            AnalysisNode('resolve_function_dependencies','关联函数Sleep区间与阻塞树并补查上游执行',resolve_function_dependencies,verification=True),
            AnalysisNode('match_target_janks','独立帧视角：为全部目标丢帧匹配基线，不提取Trace',match_frames,verification=True),
        ],self.state,routes={'verify_scope':('supplement',),'supplement':('explain_functions',),
                            'explain_functions':('explain_wait',),'explain_wait':('inspect_thread_work',),
                            'inspect_thread_work':('compare_operation',),'compare_operation':('inspect_intervals',),
                            'inspect_intervals':('resolve_function_dependencies',),
                            'resolve_function_dependencies':('match_target_janks',)})
        resolved=resolution.run(fingerprint(['resolution_operation_v1',source]),'verify_scope',
            dict(findings=retained))
        return CaseResolution(resolved,deferred_features)

    def _assemble_case_report(self, preparation, population, investigation, resolution, jank_keys):
        """Combine resolved, deferred and resource clues, preserving target-jank impact and ordering."""
        reader = self.reader
        context = preparation.context
        prepared = preparation.prepared
        history_token = preparation.history_token
        selection = preparation.selection
        selected_keys = preparation.selected_keys
        deferred_keys = preparation.deferred_keys
        statistics_backend = preparation.statistics_backend
        scan = population.scan
        resource_audit = population.resource_audit
        statistics = population.statistics
        traces = investigation.traces
        investigations = investigation.investigations
        resolved = resolution.resolved
        deferred_features = resolution.deferred_features
        unpaired_investigations = []
        traces.extend(resolved['events'])
        problems=resolved['context']['findings']
        followups=resolved['context'].get('followups',[])
        problems.extend(deferred_features)
        problems.extend(deferred_branch_findings(selection,self.mode))
        history = self.history_reference.analyze(context) if self.history_reference is not None else None
        if history is not None:
            problems.extend(history['problems'])
        intervals=[finding for scope_result in scan['scopes']
                   for finding in scope_result.get('interval_findings',[])
                   if set(finding.get('impact',{}).get('affected_frame_keys',[])) & selected_keys]
        problems.extend(aggregate_interval_findings(intervals,self.mode))
        distribution_findings=[p for scope in scan['scopes'] for p in scope.get('distribution_findings',[])
                               if set(p['impact']['affected_frame_keys']) & selected_keys]
        from .finding_links import finding_eligibility
        detailed_members={key for p in problems if p.get('evidence') and any(finding_eligibility(p).values())
                          for key in p.get('impact',{}).get('affected_frame_keys',[])}
        for finding in distribution_findings:
            finding['population_fallback_only']=set(finding['impact']['affected_frame_keys'])<=detailed_members
        problems.extend(distribution_findings)
        from .operation_investigation import resource_findings
        problems.extend(resource_findings(resource_audit))
        logging.getLogger('perfsage.pipeline').info(
            'stage=distribution_analysis event=completed backend=%s scopes=%d findings=%d extra_trace_queries=0',
            statistics_backend['status'],sum('distribution_comparison' in s for s in scan['scopes']),len(distribution_findings))
        problems=aggregate_cross_execution_clues(problems,self.mode)
        if self.mode=='difference':
            from .case_scope_scan import frame_presence_findings
            problems.extend(frame_presence_findings(prepared))
            from .frame_behavior import drawing_behavior_findings
            problems.extend(drawing_behavior_findings(prepared))
        from .problem_impact import restrict_to_target_janks
        problems=link_findings(restrict_to_target_janks(problems,jank_keys,
            {k:r['function_cost'] for k,r in prepared['target_by_key'].items()}))
        jank_delta=reconcile_jank_delta(prepared,problems) if self.mode=='difference' else None
        review=build_review(problems,jank_keys)
        rank={key:i for i,key in enumerate(review['ranked_problem_ids'])}
        problems=sorted(problems,key=lambda p:rank[p['problem_id']])
        matched = set().union(*(set(p['impact']['affected_frame_keys']) for p in problems if p.get('evidence')))
        traced = set().union(*(set(p['impact']['affected_frame_keys']) for p in problems
                              if p.get('evidence') and p.get('evidence_basis')!='database_statistics'))
        frame_matching=resolved['context'].get('frame_matching',{})
        frame_matches={row['target_frame_key']:row for row in frame_matching.get('rows',[])}
        plan = [dict(frame_key=k,matching=frame_matches.get(k),route='trace_facts' if k in traced else 'deterministic_check',
                     reason='第一阶段暂缓深入；保留第二阶段独立复核' if k in deferred_keys else
                         '已有统计已解释当前方向；保留第二阶段独立复核' if k in matched-traced else
                         '核查已发现现象的单帧解释' if k in matched else '保留待分析；先核查已有事实与匹配，不自动调用Codrax')
                for k in sorted(jank_keys)]
        result = dict(schema_version='unified_case_analysis/0.1', scope=prepared['scope'], mode=self.mode,
            jank_delta=jank_delta,
            system_observations=context.get('system_observations',[]),
            resource_audit=resource_audit,unpaired_investigations=unpaired_investigations,
            statistics_assessment={k:v for k,v in statistics.items() if k not in ('hypotheses','findings')},
            problems=problems, frame_plan=plan, trace_query_count=reader._query_count,
            interval_investigation=resolved['context'].get('interval_investigation',{}),
            function_wait_resolution=resolved['context'].get('function_wait_resolution',{}),
            analysis_trace=list(reader._events)+traces, macro_scopes=_public_scopes(scan['scopes']),
            alignments=_alignment_audit(prepared['alignments']),
            frame_matching=frame_matching,
            reference_comparison=dict(scope='operation',comparison_mode='time_intervals',requested_frames=0),
            analysis_strategy='operation_first',
            analysis_focus=selection,
            history_reference=history, investigation_decisions=followups,investigations=investigations,
            function_statistics=[dict(side=side,**result) for (side,_),result in reader.function_statistics.results.items()] if reader.function_statistics else [],
            blocking_statistics=[dict(side=side,**result) for (side,_),result in reader.blocking_statistics.results.items()] if reader.blocking_statistics else [],
            review=review)
        if self.problem_history is not None:
            # An explicit historical question may need a different tree predicate.
            reader.statistics_closed_requests=set()
            result['problem_history'] = self.problem_history.finish(history_token, context, prepared, reader, result)
            result['trace_query_count'] = reader._query_count
            result['analysis_trace'] = list(reader._events)+traces
        return result
