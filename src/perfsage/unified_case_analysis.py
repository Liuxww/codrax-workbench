"""Opt-in task-graph case analysis: observations, whole-scope facts and durable plans.

This module does not replace FrameReportService or trust pre-analysis labels as causes.
"""
from collections import defaultdict
from dataclasses import asdict
from .active_diagnosis import ActiveDiagnosisOrchestrator
from .analysis_state import fingerprint
from .analysis_task_graph import AnalysisNode, AnalysisTaskGraph
from .problem_impact import estimate_impact
from .case_scope_scan import scoped_scan
from .analysis_fact_access import PreferredFactProvider
from .analysis_directions import DirectionPolicy
from .feature_verification import verify_features
from .function_change import enrich_function_findings
from .wait_change import enrich_wait_findings
from .evidence_followup import follow_up_functions
from .single_dataset_findings import enrich_single_dataset
from .investigation_strategy import assess_evidence,InvestigationStrategy
from .analysis_review import build_review
from .function_statistics import FunctionStatisticsReader
from .blocking_statistics import BlockingStatisticsReader


class PersistentFactAnalyzer(ActiveDiagnosisOrchestrator):
    def __init__(self, provider, state, fact_version, saved_fact_provider=None, function_statistics_provider=None, blocking_statistics_provider=None, **kwargs):
        # No hypothesis-exploration budget truncates whole-scope verification.
        super().__init__(PreferredFactProvider(provider, saved_fact_provider), max_trace_queries=2**63-1, **kwargs)
        self.state, self.fact_version = state, fact_version
        self.function_statistics=FunctionStatisticsReader(function_statistics_provider,state,fact_version) if function_statistics_provider is not None else None
        self.blocking_statistics=BlockingStatisticsReader(blocking_statistics_provider,state,fact_version) if blocking_statistics_provider is not None else None

    def _query(self, side, key, fact_type, data):
        row = data[side + '_by_key'][key]
        if fact_type=='frame_wakeup_tree' and self.blocking_statistics is not None:
            identity={'trace_path_id':str(row['trace_path_id']),'function_name':str(row['function_name'])}
            if (side,key) not in self.blocking_statistics.results:
                self.blocking_statistics.read(side,identity,row)
        if fact_type=='frame_call_tree' and self.function_statistics is not None:
            identity={'trace_path_id':str(row['trace_path_id']),'function_name':str(row['function_name'])}
            if (side,key) not in self.function_statistics.results:
                self.function_statistics.read(side,identity,row)
        cache_key = fingerprint(['trace_fact_raw_v2', self.fact_version, side, row, fact_type])
        result = self.state.get(cache_key)
        if result is not None:
            if hasattr(self,'_cache'):
                self._cache[(side,key,fact_type)] = result
            return result
        result = super()._query(side, key, fact_type, data)
        original = self.trace_provider.last.pop((side, key, fact_type), None)
        if original is not None and result.get('status') in {'available', 'empty'}:
            result['raw_facts'] = original.facts
            result['source'] = dict(original.source)
        if result.get('status') in {'available', 'empty'}:
            self.state.put(cache_key, result)
        return result


class UnifiedCaseAnalyzer:
    """Consumes one already loaded case; database/download adapters remain external."""
    def __init__(self, state, trace_provider=None, *, mode='difference', fact_version='1',
                 interaction_matching=False, selector=None, saved_fact_provider=None, direction_policy=None,
                 scan_executor=None, history_reference=None, function_statistics_provider=None, blocking_statistics_provider=None,
                 problem_history=None):
        self.state = state
        self.mode = mode
        self.selector = selector
        self.direction_policy = direction_policy or DirectionPolicy()
        self.scan_executor = scan_executor
        self.history_reference = history_reference
        self.problem_history = problem_history
        self.reader = PersistentFactAnalyzer(trace_provider, state, fact_version, saved_fact_provider,
            function_statistics_provider=function_statistics_provider,
            blocking_statistics_provider=blocking_statistics_provider,
            analysis_mode=mode, interaction_matching=interaction_matching)

    def run(self, context, *, checkpoint=None):
        from .diagnosis_orchestrator import _frame_key
        context = dict(context)
        for side in ('target', 'baseline'):
            context[side] = {name: rows.to_dict('records') if hasattr(rows, 'to_dict') else rows
                             for name, rows in context.get(side, {}).items()}
            # Legacy preparation annotates frame rows with priors. Keep caller tables untouched.
            context[side]['frames'] = [dict(r) for r in context[side].get('frames', [])]
        reader = self.reader
        reader._cache, reader._events = {}, []
        reader._query_count, reader._timeline = 0, None
        if reader.function_statistics is not None: reader.function_statistics.results={}
        if reader.blocking_statistics is not None: reader.blocking_statistics.results={}
        reader._capabilities, reader._retrieval = None, None
        history_token = self.problem_history.prepare(context) if self.problem_history else None
        prepared = reader._prepare(context)
        source = fingerprint([context, self.mode, reader.fact_version, asdict(self.direction_policy)])
        # Raw light data are scanned, rather than injecting prebuilt problem results.
        scan_key = fingerprint(['unified_light_scan_v4', source])
        scan = self.state.get(scan_key)
        if scan is None:
            reader._trace(reader._events, 'macro_scan', '扫描用例基础事实',
                '按执行和操作隔离，先观察帧量、送显与节奏，再定位异常帧集合。', next_step='对定位范围按需取证')
            scan = scoped_scan(reader, prepared, self.direction_policy, executor=self.scan_executor)
            self.state.put(scan_key, scan)
        hypotheses = scan['hypotheses']
        if checkpoint is not None:
            checkpoint('scan', dict(schema_version='unified_case_scan/0.1', scope=prepared['scope'],
                mode=self.mode, macro_scopes=scan['scopes'],
                target_jank_count=len(prepared['target_jank_keys']),
                analysis_status='scan_completed', root_causes_confirmed=False))
        for scope in scan['scopes']:
            active = [dict(metric=d['metric'], affected_frames=len(d['measurements']), fact_type=d['fact_type'])
                      for d in scope['directions'] if d['measurements']]
            reader._trace(reader._events, 'direction_scan', '判断已有事实指向的方向',
                '分别观察各项指标；多个方向可同时探查，未发现可执行方向时保留现象。',
                next_step='按实际命中帧选取事实类型', scope=scope['scope'], directions=active, status='completed')
        jank_keys = {_frame_key(r) for r in prepared['target_jank']}
        problems, traces, investigations = [], [], []

        def inspect(ctx):
            hypothesis = ctx['hypothesis']
            fact_type = ctx['fact_type']
            values_by_frame, complete_by_frame = {}, {}
            for key in hypothesis['query_frame_keys']:
                values, complete = reader._measure(key, fact_type, prepared)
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
                    description='相对匹配基线的该特征耗时增加' if self.mode=='difference' else '存在重复调用或较长等待',
                    evidence=measurements, unknown_frame_keys=unknown,
                    affected_jank_frames=len(set(members) & jank_keys),
                    impact=estimate_impact(members, [], self.mode), root_causes=[],
                    action=('核查%s的重复调用是否使用相同输入、结果是否可复用。' % text if signature[0]=='call'
                            else '核查%s提交的具体任务及返回值使用位置，确认是否必须同步等待。' % text)))
            return dict(context=dict(ctx, findings=findings))

        nodes = [AnalysisNode('inspect','按定位范围核查具体函数或等待事实',inspect,
                              version='5', verification=True),
                 AnalysisNode('assess','区分已发现特征、证据未命中与资料不足',assess_evidence,version='1',verification=True),
                 AnalysisNode('aggregate','按实际特征组织现象，未知收益不填零',aggregate,version='5',verification=True)]
        graph = AnalysisTaskGraph(nodes,self.state,self.selector, routes=InvestigationStrategy())
        for h in hypotheses:
            fact_type = h['evidence_plan'].get('fact_type')
            if not fact_type:
                # A light observation without a concrete investigation path stays an observation.
                problems.append(dict(problem_id=h['hypothesis_id'], result_type='phenomenon',
                    scope=h['scope'], location=h.get('location', {}),
                    title=h['statement'], impact=estimate_impact(h['impact_candidate_frame_keys'], [], self.mode),
                    root_causes=[], evidence=[], direction_evidence=h.get('direction_evidence'),
                    action=None, stop_reason='no_concrete_investigation_step'))
                continue
            outcome = graph.run(h['hypothesis_id'],'inspect',
                dict(source=source,scope=h['scope'],hypothesis=h,fact_type=fact_type,evidence={}))
            traces.extend(outcome['events'])
            assessment=outcome['context'].get('assessment',{'status':'execution_incomplete'})
            investigations.append(dict(hypothesis_id=h['hypothesis_id'],statement=h['statement'],
                scope=h['scope'],fact_type=fact_type,assessment=assessment,stop_reason=outcome['stop_reason']))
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
                problems.append(dict(problem_id=h['hypothesis_id'],result_type='phenomenon',title=h['statement'],
                    scope=h['scope'], location=h.get('location', {}),
                    impact=estimate_impact(h['impact_candidate_frame_keys'],[],self.mode),root_causes=[],evidence=[],
                    direction_evidence=h.get('direction_evidence'),
                    stop_reason=outcome['stop_reason'],action=None))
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
        problems = verify_features(list(unique.values()), prepared, reader, self.mode)
        followups = follow_up_functions(problems,reader,prepared,self.mode)
        problems = enrich_function_findings(problems,reader,prepared,self.mode)
        problems = enrich_wait_findings(problems,reader,prepared,self.mode)
        if self.mode=='optimization':
            problems=enrich_single_dataset(problems,reader)
        history = self.history_reference.analyze(context) if self.history_reference is not None else None
        if history is not None:
            problems.extend(history['problems'])
        for scope_result in scan['scopes']:
            problems.extend(scope_result.get('interval_findings',[]))
        review=build_review(problems,jank_keys)
        rank={key:i for i,key in enumerate(review['ranked_problem_ids'])}
        problems=sorted(problems,key=lambda p:rank[p['problem_id']])
        matched = set().union(*(set(p['impact']['affected_frame_keys']) for p in problems if p.get('evidence')))
        plan = [dict(frame_key=k,route='trace_facts' if k in matched else 'deterministic_check',
                     reason='核查已发现现象的单帧解释' if k in matched else '保留待分析；先核查已有事实与匹配，不自动调用Codrax')
                for k in sorted(jank_keys)]
        result = dict(schema_version='unified_case_analysis/0.1', scope=prepared['scope'], mode=self.mode,
            problems=problems, frame_plan=plan, trace_query_count=reader._query_count,
            analysis_trace=list(reader._events)+traces, macro_scopes=scan['scopes'], alignments=prepared['alignments'],
            history_reference=history, investigation_decisions=followups,investigations=investigations,
            function_statistics=[dict(side=side,**result) for (side,_),result in reader.function_statistics.results.items()] if reader.function_statistics else [],
            blocking_statistics=[dict(side=side,**result) for (side,_),result in reader.blocking_statistics.results.items()] if reader.blocking_statistics else [],
            review=review)
        if self.problem_history is not None:
            result['problem_history'] = self.problem_history.finish(history_token, context, prepared, reader, result)
            result['trace_query_count'] = reader._query_count
            result['analysis_trace'] = list(reader._events)+traces
        return result
