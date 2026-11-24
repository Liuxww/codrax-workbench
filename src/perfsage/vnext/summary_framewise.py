"""Review saved pairings, run ordinary Codrax requests per aligned interval, retain prose."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import nullcontext
from html import escape
from pathlib import Path
from time import monotonic
import json
import re

from perfsage import native_unit
from perfsage.codrax_capacity import endpoint_pool_slot, SUMMARY_ENDPOINT_CONCURRENCY
from perfsage.native_trace_text import export_window
from perfsage.report_recovery import atomic_json, atomic_text
from .contracts import stable_id
from .execution_control import check_cancelled
from .importer import detect, digest
from .summary_llm import _fragments

ARCHITECTURE='langchain-framewise-codrax/1'
FRAME_PROMPT_VERSION='trace-interval-standard-request/10'
TRACE_CONTEXT_GAP_HEADING='## 裁切边界缺证'

ROOT_STATISTIC_SECTIONS={
    '函数负载':('function_load','thread_high_load','image_decode','image_encode','shader_compile','jit_compile','harmony_text_measure','harmony_animation'),
    '锁与同步':('lock_contention','art_runtime_lock','java_monitor','mixed_java_locks','android_monitor_wait','synchronous_wait','binder_wait'),
    '调度与 CPU 供给':('cpu_supply','cpu_scheduling_delay','priority_insufficiency','priority_inversion'),
    '线程依赖与等待':('sleep_dependency','harmony_ffrt_wait','harmony_ipc_wait'),
    'I/O 阻塞':('io_blocking',),
    '内存与 GC':('memory_reclaim','gc_execution','gc_completion_wait','gc_pause'),
    '渲染与呈现':('bufferqueue_wait','content_submission_observed','harmony_buffer_wait','texture_upload','harmony_rs_marshal'),
    '原因未明确':('unknown',),
}
ROOT_STATISTIC_SECTION_BY_ID={identity:section for section,identities in ROOT_STATISTIC_SECTIONS.items() for identity in identities}

def _agent_frame_label(row):
    from .legacy_report_adapter import _frame_display_name
    number=(row.get('frame_metrics') or {}).get('vsync_id',row.get('vsync_id'))
    return _frame_display_name(dict(vsync_id=number,scope=dict(platform=(row.get('scope') or {}).get('platform')),
        top_function=row.get('top_function')))


def _native_preanalysis_markdown(rows,sources):
    """Present saved native facts as readable text, without deciding causes."""
    from perfsage.analysis.result_formatting import impact_text
    def text(value):return str(value) if value is not None and value!='' else '未提供'
    def measured(value,unit):return text(value)+(' '+unit if value is not None else '')
    def prose(value):
        if isinstance(value,str):return [value] if value.strip() else []
        if isinstance(value,list):return [line for item in value for line in prose(item)]
        if isinstance(value,dict):return [line for key,item in value.items() if key in
            ('evidence','reason','description','detail','details','text','limitations','unknown_reason') for line in prose(item)]
        return []
    lines=['# 已保存的帧预分析', '',
        '以下转述已保存的原生测量和根因。时间范围为半开区间 [起点, 终点)。不同线程、包含耗时及重叠影响不能直接相加；未知或未提供不等于零。', '']
    for index,row in enumerate(rows):
        source=sources.get(row.get('source_id'),{})
        metrics={key:row[key] for key in ('vsync_id','frame_duration_ms','scheduler_states','scheduler_accounting','scheduler_threads','function_name') if key in row}
        metrics.update(row.get('frame_metrics') or {})
        lines+=['## '+('目标帧' if row.get('side','target' if index==0 else 'baseline')=='target' else '基线帧'), '',
            'Trace：'+text(row.get('trace_name') or Path(source.get('path') or '').name)+'；帧号：'+_agent_frame_label(row)+'；线程 ID：'+text(row.get('thread_id'))+'。',
            '帧范围：['+text(row.get('start_ns'))+', '+text(row.get('end_ns'))+') ns；帧时长：'+measured(metrics.get('frame_duration_ms'),'ms')+'；保存的丢帧计数：'+text(row.get('count'))+'。',
            '原始执行标识：'+_execution_display_label(source)+'。']
        accounting={'main_thread_time':'主线程状态时间','frame_wall_time':'帧墙钟时间'}.get(metrics.get('scheduler_accounting'),metrics.get('scheduler_accounting'))
        lines.append('调度测量口径：'+text(accounting)+'。')
        threads=metrics.get('scheduler_threads') or []
        if threads:
            for thread in threads:
                states=thread.get('metrics') or []
                detail='；'.join(text(item.get('name'))+' '+measured(item.get('value'),str(item.get('unit') or '').strip()) for item in states)
                lines.append('线程 '+text(thread.get('thread_id'))+'（'+text(thread.get('role'))+'）：'+(detail or '状态测量未提供')+'。')
        else:
            states=metrics.get('scheduler_states') or []
            lines.append('线程状态：'+('；'.join(text(item.get('name'))+' '+measured(item.get('duration_ms'),'ms') for item in states) or '未提供')+'。')
        if metrics.get('function_name'):lines.append('帧函数：'+text(metrics['function_name'])+'。')
        causes=row.get('conclusions') or row.get('analysis_results') or []
        lines+=['', '### 预分析根因']
        if not causes:lines.append('未提供。')
        for cause in causes:
            lines.append('- '+text(cause.get('root_cause'))+'；已保存影响量：'+impact_text(cause)+'。')
            if cause.get('thread_id') is not None:
                lines.append('  根因涉及线程：'+text(cause['thread_id'])+'（'+text(cause.get('thread_role'))+'）。')
            for sentence in prose(cause):lines.append('  '+sentence)
            original=['%s=%s'%(key,measured(cause[key],key.rsplit('_',1)[-1])) for key in
                ('impact_duration_ns','impact_duration_ms','target_contribution_ns','baseline_contribution_ns','contribution_delta_ns') if key in cause]
            if original:lines.append('  原始量化值：'+'；'.join(original)+'。')
            basis=[text(cause[key]) for key in ('measurement_basis','impact_kind','scheduler_state') if key in cause]
            if cause.get('impact_is_additive') is False:basis.append('不可直接累加')
            if basis:lines.append('  保存口径：'+'；'.join(basis)+'。')
        differences=row.get('difference_results') or []
        if differences:
            lines+=['', '### 已保存的差异预分析']
            for cause in differences:
                lines.append('- '+text(cause.get('root_cause'))+'。')
                lines.extend(prose(cause))
                for key in ('target_contribution_ns','baseline_contribution_ns','contribution_delta_ns'):
                    if key in cause:lines.append(key+'：'+measured(cause[key],'ns')+'。')
        lines.extend(prose(row.get('difference_investigation')))
        lines.append('')
    return '\n'.join(lines)+'\n'


def _matching_reference_markdown(plan,group):
    """Describe saved correspondences as evidence leads, never review verdicts."""
    def display(value):return str(value) if value is not None else '未提供'
    lines=['', '# 帧匹配预分析参考', '',
        '以下是内核保存的帧对应线索，用于定位区间内的调查重点，不是已证实的差异根因；相似分数不是准确率。全部列出已有相关帧，不把质量标记高当成绝对确认。',
        '围绕所列目标帧的丢帧问题调查，按需用前后 Trace 事件核验因果链。', '']
    for identity in group['target_ids']:
        target=plan.frame(identity);candidate=plan.candidates.get(identity)
        match=plan.rows[identity].get('comparison') or {}
        label='目标 %s，TID %s'%(_agent_frame_label(plan.rows[identity]),display(target.get('thread_id')))
        if candidate:
            baseline=plan.frame(candidate)
            label+='；基线参考匹配帧 %s，TID %s'%(_agent_frame_label(plan.rows[candidate]),display(baseline.get('thread_id')))
            if match.get('score') is not None:label+='；原生相似分数 %s'%match['score']
        else:label+='；未建立逐帧对应，'+('本次只有两个 Trace 窗口对照，' if len(group['windows'])>1 else '')+'不能把区间对照写成已确认的帧对'
        lines.append('- '+label+'。')
    return '\n'.join(lines)+'\n'


def _interval_question(plan,group,clips,prompt,readable):
    def seconds(value):return '%d.%09d'%(value//1_000_000_000,value%1_000_000_000)
    lines=[];baseline_references=[]
    for clip in clips:
        side=clip['side'];label='目标' if side=='target' else '基线'
        source=plan.sources[clip['source_id']]
        members=[plan.frame(identity) for identity in group['frame_ids'] if plan.rows[identity].get('source_id')==clip['source_id']]
        listed=members[1:12] if side=='target' else members[:12]
        frames='；'.join('%s，线程 ID %s，帧窗口 [%s, %s) 秒'%(_agent_frame_label(plan.rows[item['observation_id']]),
            item.get('thread_id'),seconds(item['start_ns']),seconds(item['end_ns'])) for item in listed)
        if len(members)>12:frames+='；另有 %d 个关联帧，完整自然语言清单见 preanalysis.md'%(len(members)-12)
        trace=members[0].get('trace_name') if members else Path(source.get('path') or clip['source_id']).name
        if members and side=='target':
            focus=members[0]
            lines.append('%s Trace：%s；帧号：%s；线程 ID：%s；帧窗口：[%s, %s) 秒。'%(label,trace,
                _agent_frame_label(plan.rows[focus['observation_id']]),focus.get('thread_id'),
                seconds(focus['start_ns']),seconds(focus['end_ns'])))
        elif members:lines.append('%s Trace：%s。'%(label,trace))
        else:lines.append('%s Trace：%s；未建立逐帧对应。按本次 Trace 范围提供材料。'%(label,trace))
        execution=_execution_display_label(source)
        if execution!='未提供':lines.append('%s原始执行标识：%s。'%(label,execution))
        if side=='target' and frames:lines.append('其他目标帧：'+frames+'。')
        lines+=['%s调查区间：[%s, %s) 秒；实际 Trace 范围：[%s, %s) 秒。'%(label,
                seconds(clip['start_ns']),seconds(clip['end_ns']),
                seconds(clip['export_start_ns']),seconds(clip['export_end_ns'])),
            label+' Trace 路径：'+clip['path']+'。']
        if not clip['interval_complete']:lines.append(label+'原始 Trace 未覆盖完整调查区间。')
        malformed=clip['export_receipt'].get('malformed_events',0)
        if malformed:lines.append('%s Trace 导出跳过 %d 条无法解码的事件，裁片存在事件缺口。'%(label,malformed))
        if side=='baseline' and frames:baseline_references.append('基线参考匹配帧：'+frames+'。')
    if len(clips)==1 and plan.operation.get('has_baseline',True):
        lines.append('本次缺少已对齐的双侧调查区间，仅调查目标帧。')
    if group.get('context_gap_reason'):
        lines.append('本次已扩大裁片上下文，请按原调查区间核验上一轮报告的缺证：'+group['context_gap_reason'])
    lines.append('预分析详细结果：'+str(readable.resolve())+'。')
    lines.append('先读预分析。按指定目标帧和线程 ID 定位相关段落，用 read_file 分页读取需要的行。')
    if len(clips)>1:
        lines.append('同时读取相关基线参考帧，核对两侧的可比范围和统计口径。')
    lines.extend([
        '沿用范围明确、口径一致的已有测量，将预分析首因作为待核实的线索。',
        '只对影响结论的证据缺口、矛盾或未解释耗时，按 Trace 侧、线程和时间窗定点查询。'
        '原始事件与预分析冲突时，说明修正依据。证据足以回答任务时结束调查，无法补齐的证据保留为未知。',
        '优先用聚合视图，查具体事件时用窄时间窗、小行数和明确的线程或事件类型。'
        '已有查询结果可回答同一问题时直接复用。',
        '',prompt.strip(),'',*baseline_references,
    ])
    return '\n'.join(lines)


def _execution_display_label(source):
    """Use declared presentation metadata, never the internal joining key."""
    for key in ('display_execution_id','execution_label','execution_display_name'):
        value=source.get(key)
        if type(value) is int:return str(value)
        if isinstance(value,str) and value.strip():return value.strip()
    return '未提供'


def standard_runtime_arguments(endpoint):
    """Keep provider options while this adapter owns standard input/output flags."""
    owned={'--request','--request-json','--htrace','--trace','--root-causes-out','--report-html','--report-md',
        '--frame-comparison-input','--frame-comparison-result','--trace-source-metadata','--log',
        '--operation-frame-comparisons-input','--operation-frame-comparisons-out'}
    source=iter(endpoint.get('args') or []);result=[]
    for arg in source:
        if arg in owned:
            if next(source,None) is None:raise ValueError('configured argument has no value: '+arg)
            continue
        if arg.split('=',1)[0] in owned:continue
        if '{' in arg or '}' in arg:raise ValueError('unsupported placeholder in standard runtime option')
        result.append(arg)
    return result


class FramewisePlan:
    cooperative=True
    framewise=True
    investigation_scope='eligible'

    def __init__(self,directory,manifest,operation,facts_path,endpoints):
        self.directory=Path(directory)
        self.operation=operation
        self.sources={s['source_id']:s for s in manifest['sources']}
        self.operation_scopes=manifest.get('local_scopes') or []
        self.execution_sides={(s.get('test_case_name'),s.get('test_case_execution_id'),s.get('side')) for s in self.sources.values()}
        self.scope_operations={}
        for scope in self.operation_scopes:
            if scope.get('operation_name'):
                self.scope_operations.setdefault((scope.get('test_case_name'),scope.get('test_case_execution_id'),scope.get('side')),set()).add(scope['operation_name'])
        self.report_observer=None
        self.matching_review_enabled=True
        self.frame_observer=None
        self.source_inputs=None
        self.endpoints=[dict(e,runtime_args=e['runtime_args'] if 'runtime_args' in e else standard_runtime_arguments(e)) for e in endpoints]
        self.executable_identity=[dict(path=e['path'],size=Path(e['path']).stat().st_size,
            mtime_ns=Path(e['path']).stat().st_mtime_ns,args=e['runtime_args']) for e in self.endpoints]
        self.rows={};self.targets=[];self.candidates={};self.reviews={};self.delivered=set()
        self.facts_path=Path(facts_path)
        self.input_sha256=digest(facts_path)
        for line in self.facts_path.open(encoding='utf8'):
            row=json.loads(line)
            if not row.get('observation_id'):continue
            if row.get('operation_id') not in (None,operation['operation_id']):
                raise ValueError('frame facts belong to another operation')
            identity=row['observation_id']
            if identity in self.rows and self.rows[identity]!=row:
                raise ValueError('conflicting saved frame identity')
            self.rows[identity]=row
            if row.get('side')=='target' and identity not in self.targets:self.targets.append(identity)
        for identity in self.targets:
            base=self.rows[identity].get('baseline') or {}
            if operation.get('has_baseline',True) and base.get('observation_id'):
                base=dict(base,side='baseline',operation_id=operation['operation_id'])
                self.rows.setdefault(base['observation_id'],base)
                self.candidates[identity]=base['observation_id']
        if not operation.get('has_baseline',True):
            self.reviews={identity:dict(target_observation_id=identity,decision='target_only',
                candidate_observation_id='',reason='单版本任务，不适用基线匹配。') for identity in self.targets}
        self.frame_aliases={}
        for row in self.rows.values():
            key=tuple(row.get(k) for k in ('source_id','side','thread_id','start_ns','end_ns'))
            self.frame_aliases.setdefault(key,[]).append(row['observation_id'])

    @property
    def ready(self):return all(identity in self.reviews for identity in self.targets)

    @property
    def dispatch_targets(self):
        if self.investigation_scope=='paired':
            return [i for i in self.targets if self.reviews.get(i,{}).get('decision') in ('retain','reference_only')
                and self.reviews[i].get('candidate_observation_id')]
        if self.investigation_scope=='eligible':
            return [i for i in self.targets if self.execution_difference(i) is None]
        return self.targets

    def execution_difference(self,identity):
        if not self.operation.get('has_baseline',True):return None
        source=self.sources.get(self.rows[identity]['source_id'],{})
        execution=source.get('test_case_execution_id');case=source.get('test_case_name')
        if not execution or not case:return None
        if (case,execution,'baseline') not in self.execution_sides:return 'missing_baseline_execution'
        scopes=self.scope_operations.get((case,execution,'baseline'),set())
        operation=self.operation.get('atom_scene_operation')
        if operation and scopes and operation not in scopes:
            # Explicit saved operation catalog, not failure to match a frame.
            if not self.candidates.get(identity):return 'missing_baseline_operation'
        return None

    def frame(self,identity):
        row=self.rows[identity]
        value={key:row.get(key) for key in ('observation_id','source_id','side','thread_id','start_ns','end_ns')}
        source=self.sources.get(row.get('source_id'),{})
        value['trace_name']=row.get('trace_name') or Path(source.get('path') or row.get('source_id') or '').name
        value['execution_id']=source.get('test_case_execution_id')
        value['execution_label']=_execution_display_label(source)
        value['operation_id']=self.operation['operation_id']
        value['vsync_id']=(row.get('frame_metrics') or {}).get('vsync_id',row.get('vsync_id'))
        keys=('source_id','side','thread_id','start_ns','end_ns')
        value['report_frame_keys']=self.frame_aliases.get(tuple(row.get(k) for k in keys),[identity])
        return value

    def finish_unconfirmed(self,reason):
        for identity in self.targets:
            if identity not in self.reviews:
                candidate=self.candidates.get(identity) or ''
                self.reviews[identity]=dict(target_observation_id=identity,decision='reference_only' if candidate else 'insufficient',
                    candidate_observation_id=candidate,reason=reason,
                    review_origin='fallback_saved_reference' if candidate else 'fallback_target_only')

    def use_native_matching(self,*,persist=True):
        """Bypass model review without changing saved pairs or their strictness."""
        for identity in self.targets:
            candidate=self.candidates.get(identity) or ''
            match=self.rows[identity].get('comparison') or {}
            decision=('retain' if match.get('matched') and not match.get('reference_only') else 'reference_only') if candidate else (
                'insufficient' if self.operation.get('has_baseline',True) else 'target_only')
            self.reviews[identity]=dict(target_observation_id=identity,decision=decision,
                candidate_observation_id=candidate,reason='跳过模型匹配复核，沿用内核原始匹配。',review_origin='native_saved')
        if persist:
            atomic_json(self.directory/'frame-matching-review.json',dict(input_sha256=self.input_sha256,
                complete=self.ready,review_status='skipped_native',reviews=[self.reviews[i] for i in self.targets]),ensure_ascii=False)

    def inventory(self,after=0):
        if type(after) is not int or not 0<=after<=len(self.targets):raise ValueError('invalid frame cursor')
        ids=self.targets[after:after+12];self.delivered.update(ids)
        items=[]
        for identity in ids:
            row=self.rows[identity];base=self.candidates.get(identity)
            items.append(dict(target=self.frame(identity),baseline=self.frame(base) if base else None,
                saved_comparison=row.get('comparison') or {},review=self.reviews.get(identity)))
        return dict(frames=items,total=len(self.targets),next_after=after+len(ids) if after+len(ids)<len(self.targets) else None,
            scope='Saved operation frames only; read_frame_match_context supplies saved event/operation context, not new Trace extraction.')

    def context(self,target_observation_id,part=0):
        if target_observation_id not in self.targets:raise ValueError('unknown operation target frame')
        row=self.rows[target_observation_id];base=self.rows.get(self.candidates.get(target_observation_id),{})
        value=dict(target=self.frame(target_observation_id),comparison=row.get('comparison'),
            scope=row.get('scope'),target_context=row.get('summary_context'),
            baseline_context=base.get('summary_context'))
        pages=list(_fragments(value,14000,lambda:None))
        if type(part) is not int or not 0<=part<len(pages):raise ValueError('invalid context page')
        return dict(content=pages[part],next_part=part+1 if part+1<len(pages) else None,
            scope='Saved context only; missing fields do not prove absence of events.')

    def review(self,frame_reviews):
        if not isinstance(frame_reviews,list) or not frame_reviews or len(frame_reviews)>32:
            raise ValueError('review one to thirty-two saved target frames per submission')
        pending={}
        for item in frame_reviews:
            identity=item.get('target_observation_id');decision=item.get('decision');candidate=item.get('candidate_observation_id') or ''
            if identity not in self.delivered or identity in pending:raise ValueError('review only distinct target IDs read from list_frame_matches')
            if decision not in ('retain','reference_only','no_correspondence','insufficient','target_only'):
                raise ValueError('unknown matching decision')
            if not isinstance(item.get('reason'),str) or not item['reason'].strip():raise ValueError('matching review needs a reason')
            if decision=='target_only' and self.operation.get('has_baseline',True):
                raise ValueError('comparison uncertainty must use insufficient/no_correspondence, not single-version target_only')
            original_decision=decision
            saved_candidate=self.candidates.get(identity)
            if saved_candidate and decision not in ('retain','reference_only'):
                if candidate and candidate!=saved_candidate:raise ValueError('matching review cannot invent or borrow a baseline')
                decision='reference_only';candidate=saved_candidate
            if decision in ('retain','reference_only'):
                if not candidate or candidate!=self.candidates.get(identity):raise ValueError('matching review cannot invent or borrow a baseline')
                match=self.rows[identity].get('comparison') or {}
                if decision=='retain' and (not match.get('matched') or match.get('reference_only')):
                    raise ValueError('a saved reference cannot become a strict match')
                a,b=self.frame(identity),self.frame(candidate)
                if decision=='retain' and (not a['execution_id'] or a['execution_id']!=b['execution_id']):
                    raise ValueError('strict matching requires the same saved execution identity')
            elif candidate:raise ValueError('target-only/unresolved review must not carry a baseline')
            pending[identity]=dict(target_observation_id=identity,decision=decision,
                candidate_observation_id=candidate,reason=item['reason'])
            if decision!=original_decision:pending[identity]['original_decision']=original_decision
        self.reviews.update(pending)
        atomic_json(self.directory/'frame-matching-review.json',dict(input_sha256=self.input_sha256,
            complete=self.ready,reviews=[self.reviews[i] for i in self.targets if i in self.reviews]),ensure_ascii=False)
        result=dict(complete=self.ready,reviewed=len(self.reviews),total=len(self.targets),
            unreviewed=[i for i in self.targets if i not in self.reviews][:12])
        unread=next((n for n,i in enumerate(self.targets) if i not in self.delivered),None)
        if unread is not None:result['next_inventory']=self.inventory(unread)
        return result

    def record(self,identity,status,**extra):
        review=self.reviews.get(identity)
        base=(review or {}).get('candidate_observation_id')
        value=dict(comparison_id=stable_id('frame-request',(self.operation['operation_id'],identity,review)),
            operation_id=self.operation['operation_id'],target_observation_id=identity,
            target_frame=self.frame(identity),baseline_frames=[self.frame(base)] if base else [],
            matching_review=review,status=status,method='standard_request',answer_markdown='')
        value.update(extra);return value

    def _interval_record(self,group,status,**extra):
        return dict(investigation_id=group['id'],investigation_target_ids=group['target_ids'],
            status=status,context_basis=group['basis'],windows=group['windows'],answer_markdown='',**extra)

    def _frame_interval_result(self,identity,result):
        # A shared investigation is associated with each saved frame without
        # changing its original matching review or introducing a new frame pair.
        fields={key:value for key,value in result.items() if key not in
            ('status','comparison_id','target_observation_id','target_frame','baseline_frames','matching_review','method','cache_identity')}
        return self.record(identity,result['status'],**fields)

    def _interval_inputs(self):
        from .summary_trace_intervals import IntervalInputs
        return IntervalInputs(self.rows,self.sources,self.reviews,self.operation,self.operation_scopes,
            admitted_ranges=getattr(self,'admitted_ranges',None),
            admitted_stages=getattr(self,'admitted_stages',None))

    def investigate_frame(self,identity,deadline,cancelled):
        """Compatibility entry for a caller explicitly investigating one frame."""
        from .summary_trace_intervals import plan_interval_groups
        groups,errors=plan_interval_groups(self._interval_inputs(),[identity])
        if identity in errors:return self.record(identity,'failed',**errors[identity])
        return self._frame_interval_result(identity,self.investigate_group(groups[0],deadline,cancelled))

    def investigate_group(self,group,deadline,cancelled):
        from .summary_trace_intervals import PADDING_NS
        first=self._investigate_interval(group,deadline,cancelled)
        if not first.get('trace_context_gap'):return first
        windows=[dict(window,
            export_start_ns=max(window['trace_start_ns'],window['export_start_ns']-PADDING_NS),
            export_end_ns=min(window['trace_end_ns'],window['export_end_ns']+PADDING_NS))
            for window in group['windows']]
        if windows==group['windows']:
            return dict(first,status='partial')
        expanded=dict(group,windows=windows,context_expansion=True,context_gap_reason=first['trace_context_gap'])
        second=self._investigate_interval(expanded,deadline,cancelled)
        selected=second if second.get('answer_markdown') else first
        return dict(selected,status='partial' if second.get('trace_context_gap') or second['status']!='succeeded' else 'succeeded',
            elapsed_seconds=first['elapsed_seconds']+second['elapsed_seconds'],
            context_expansion=dict(first_clips=first['clips'],first_attempts=first['attempts'],first_report=first['report'],
                status=second['status'],clips=second.get('clips',[]),attempts=second.get('attempts',[]),
                error=second.get('error')))

    def _investigate_interval(self,group,deadline,cancelled):
        from .agent_report import invoke_report
        tick=monotonic();local_deadline=float('inf') if deadline is None else deadline
        def check():
            check_cancelled(cancelled)
            if monotonic()>=local_deadline:raise TimeoutError('interval investigation deadline exhausted, including queue/preparation')
            return False
        ids=group['frame_ids'];targets=group['target_ids'];windows=group['windows']
        request_mode='trace_difference' if len(windows)>1 else 'single_trace_interval'
        guide=Path(__file__).with_name('guides')/('trace-difference-request.md' if len(windows)>1 else 'single-trace-interval-request.md')
        prompt=guide.read_text('utf8');prompt_sha256=digest(guide)
        directory=self.directory/'intervals'/stable_id('trace-request',(group['id'],FRAME_PROMPT_VERSION,request_mode,prompt_sha256,group.get('context_expansion',False)));directory.mkdir(parents=True,exist_ok=True)
        marker=directory/'completed.json'
        source_ids=[window['source_id'] for window in windows]
        cache_identity=dict(facts=self.input_sha256,reviews=[self.reviews[i] for i in targets],
            group=group,prompt_version=FRAME_PROMPT_VERSION,request_mode=request_mode,prompt_sha256=prompt_sha256,
            sources=[{k:self.sources[i].get(k) for k in
                ('source_id','path','sha256','file_identity','size_bytes','plan_identity','acquisition_identity')} for i in source_ids],
            executables=self.executable_identity)
        if marker.is_file():
            old=json.loads(marker.read_text('utf8'))
            if old.get('cache_identity')==cache_identity and old.get('status')=='succeeded':
                report=old['report']
                if not all(digest(report[k+'_path'])==report[k+'_sha256'] for k in ('html','markdown')):
                    raise ValueError('cached interval report content changed')
                return old
        try:
            check()
            with endpoint_pool_slot(self.endpoints,SUMMARY_ENDPOINT_CONCURRENCY,check) as endpoint:
                clips=[]
                borrowed=self.source_inputs.borrow(source_ids,check) if self.source_inputs is not None else nullcontext(self.sources)
                with borrowed as actual_sources:
                    for window in windows:
                        check();source=dict(actual_sources[window['source_id']])
                        if source.get('format') in (None,'unverified_trace'):source['format']=detect(source['path'],max_bytes=1024*1024)
                        path=directory/(window['side']+'.ftrace')
                        exported=export_window(source,path,window['export_start_ns'],window['export_end_ns'],cancelled=check)
                        original=self.sources[window['source_id']]
                        clips.append(dict(window,path=str(path.resolve()),export_receipt=exported,
                            trace_name=original.get('trace_name') or Path(original.get('path') or window['source_id']).name))
                selected=directory/'selected-facts.jsonl';preanalysis_rows=[]
                for item in ids:
                    value=dict(self.rows[item])
                    for field in ('agent_investigation','agent_candidates','baseline','comparison','matching_review','baseline_operation_alignment'):
                        value.pop(field,None)
                    # Pair deltas remain reference material only for a retained
                    # saved pair; the interval request does not invent new pairs.
                    if item in self.reviews and self.reviews[item]['decision']!='retain':
                        for field in ('difference_results','difference_investigation'):value.pop(field,None)
                    preanalysis_rows.append(value)
                atomic_text(selected,''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in preanalysis_rows))
                readable=directory/'preanalysis.md'
                atomic_text(readable,_native_preanalysis_markdown(preanalysis_rows,self.sources)+
                    _matching_reference_markdown(self,group))
                preanalysis=dict(path=str(readable.resolve()),sha256=digest(readable),source_facts_sha256=self.input_sha256,
                    observation_ids=ids,content='saved native measurements, root results and frame correspondence reference')
                question=_interval_question(self,group,clips,prompt,readable)
                question+='\n\n已保存的原生首因摘录（供调查参考）：'
                for clip in clips:
                    roots=[]
                    for row in preanalysis_rows:
                        if row['source_id']!=clip['source_id']:continue
                        causes=row.get('conclusions') or row.get('analysis_results') or []
                        name=causes[0].get('root_cause') if causes else None
                        if name and name not in roots:
                            roots.append(name)
                            if len(roots)==3:break
                    side='目标' if clip['side']=='target' else '基线'
                    question+='\n'+side+'：'+('、'.join(roots) or '未提供')+'。'
                packet=dict(analysis_task='trace_difference_analysis' if len(windows)>1 else 'single_trace_interval_analysis',
                    request_mode=request_mode,prompt_version=FRAME_PROMPT_VERSION,prompt_sha256=prompt_sha256,
                    operation=self.operation,frame=targets[0],frames=targets,investigation_id=group['id'],
                    clips=clips,preanalysis=preanalysis,question=question)
                def arguments(endpoint,packet,html,md,request):
                    args=list(endpoint.get('runtime_args') or [])+['--request',question]
                    if len(clips)==1:args+=['--htrace',clips[0]['path']]
                    if not any(arg.split('=',1)[0]=='--pipeline-max-steps' for arg in args):
                        args+=['--pipeline-max-steps','20']
                    if not any(arg=='--cache-dir' or arg.startswith('--cache-dir=') for arg in args):
                        args+=['--cache-dir',str(html.parent/'cache')]
                    return args+['--report-html',str(html),'--report-md',str(md)]
                check()
                from .summary_answer import answer_markdown
                attempts=[];result=None
                for number in (1,2):
                    check();attempt=directory/('attempt-%d'%number);attempt.mkdir(exist_ok=True)
                    started=monotonic();failure=None
                    try:
                        report=invoke_report(endpoint,attempt,packet,None if local_deadline==float('inf') else local_deadline-monotonic(),cancelled,
                            argument_builder=arguments,task_name='Trace interval standard request attempt %d'%number,preserve_original=True,
                            endpoint_concurrency=SUMMARY_ENDPOINT_CONCURRENCY,endpoint_admitted=True)
                    except native_unit.NativeUnitCancelled:raise
                    except Exception as error:
                        failure=dict(error_type=type(error).__name__,error=str(error));report=None
                        md=attempt/'report.md';html=attempt/'report.html'
                        if md.is_file() and html.is_file() and md.stat().st_size and html.stat().st_size:
                            report=dict(markdown_path=str(md),html_path=str(html),markdown_sha256=digest(md),html_sha256=digest(html))
                    raw=Path(report['markdown_path']).read_text('utf-8-sig') if report else ''
                    answer=answer_markdown(raw).strip() if raw else ''
                    if '# 问题' in raw and '# 回答' not in raw:answer=''
                    attempts.append(dict(attempt=number,elapsed_seconds=monotonic()-started,output_available=bool(answer),failure=failure))
                    atomic_json(directory/'attempts.json',attempts,ensure_ascii=False)
                    if answer:
                        result=self._interval_record(group,'partial' if failure else 'succeeded',report=report,attempts=attempts,clips=clips)
                        _,_,gap=('\n'+answer).partition('\n'+TRACE_CONTEXT_GAP_HEADING+'\n')
                        if not failure and gap.strip():result['trace_context_gap']=gap.strip()[:512]
                        result['answer_markdown']=answer;break
                    if failure and failure['error_type']=='TimeoutError':
                        result=self._interval_record(group,'timed_out',error_type='TimeoutError',
                            error=failure['error'],attempts=attempts,clips=clips)
                        break
                if result is None:
                    result=self._interval_record(group,'failed',error='分析失败：Codrax首次调用及一次重试均未输出有效结论。',attempts=attempts,clips=clips)
        except native_unit.NativeUnitCancelled:raise
        except Exception as error:
            result=self._interval_record(group,'timed_out' if isinstance(error,TimeoutError) else 'failed',error_type=type(error).__name__,error=str(error))
        result.update(cache_identity=cache_identity,elapsed_seconds=monotonic()-tick,request_mode=request_mode,
            prompt_version=FRAME_PROMPT_VERSION,prompt_sha256=prompt_sha256)
        atomic_json(marker,result,ensure_ascii=False);return result

    def run(self,deadline,cancelled):
        from .summary_trace_intervals import plan_interval_groups
        if not self.ready:raise ValueError('all frame matching reviews must finish before Codrax dispatch')
        if not self.endpoints:raise ValueError('no configured Codrax executables')
        targets=list(self.dispatch_targets);groups,errors=plan_interval_groups(self._interval_inputs(),targets)
        results={identity:self.record(identity,'failed',**error) for identity,error in errors.items()}
        def publish():
            progress=dict(completed=len(results),total=len(targets),frames=[results[i] for i in targets if i in results],
                investigation_count=len(groups),scope='aligned_trace_intervals')
            try:
                atomic_json(self.directory/'frame-progress.json',progress,ensure_ascii=False)
                if self.frame_observer is not None:self.frame_observer(progress['frames'])
            except native_unit.NativeUnitCancelled:raise
            except Exception:
                check_cancelled(cancelled)
                import logging
                logging.getLogger(__name__).exception('stage=interval_summary_refresh status=deferred; investigations continue')
        if results:publish()
        with ThreadPoolExecutor(max_workers=len(self.endpoints)*SUMMARY_ENDPOINT_CONCURRENCY) as pool:
            pending={pool.submit(self.investigate_group,group,deadline,cancelled):group for group in groups}
            while pending:
                check_cancelled(cancelled)
                done,_=wait(pending,timeout=.25,return_when=FIRST_COMPLETED)
                if not done:continue
                for future in done:
                    group=pending.pop(future)
                    try:shared=future.result()
                    except native_unit.NativeUnitCancelled:raise
                    except Exception as error:shared=self._interval_record(group,'failed',error_type=type(error).__name__,error=str(error))
                    for identity in group['target_ids']:results[identity]=self._frame_interval_result(identity,shared)
                publish()
        return [results[i] for i in targets]


def invoke_framewise_summary(settings,directory,packet,timeout,cancelled,*,task_name,scans,plan):
    from .summary_agent import invoke_summary
    from .summary_llm import render_saved_summary
    directory=Path(directory);deadline=float('inf') if timeout is None else monotonic()+timeout
    atomic_json(directory/'request.json',packet,ensure_ascii=False)
    pre=directory/'preanalysis';pre.mkdir(parents=True,exist_ok=True)
    quick_packet=dict(packet,summary_architecture='langchain-codrax-cooperation/1')
    error=None;report=None;receipt={}
    try:
        reused=getattr(plan,'reuse_operation',None)
        if not plan.matching_review_enabled:
            plan.use_native_matching()
            receipt=dict(matching_review_status='skipped_native',model_calls=0)
        elif reused:
            original=Path(reused)
            saved_request=json.loads((original/'request.json').read_text('utf8'))
            matching=json.loads((original/'frame-matching-review.json').read_text('utf8'))
            if saved_request['input_sha256']!=packet['input_sha256'] or matching['input_sha256']!=packet['input_sha256']:
                raise ValueError('reused quick analysis facts changed')
            if saved_request['operation']['operation_id']!=plan.operation['operation_id'] or not matching['complete']:
                raise ValueError('reused matching review has wrong operation or is incomplete')
            plan.delivered.update(plan.targets)
            for start in range(0,len(matching['reviews']),32):plan.review(matching['reviews'][start:start+32])
            old=original/'preanalysis'
            receipt=json.loads((old/'response.json').read_text('utf8'))
            report=dict(html_path=str(old/'report.html'),markdown_path=str(old/'report.md'),
                answer=receipt['answer'],display_answer=receipt['display_answer'])
            import shutil
            for name in ('report.html','report.md','response.json','request.json'):shutil.copy2(old/name,pre/name)
            atomic_json(directory/'reused-operation.json',dict(path=str(original),response_sha256=digest(old/'response.json'),
                html_sha256=digest(old/'report.html'),markdown_sha256=digest(old/'report.md')),ensure_ascii=False)
        else:
            report=invoke_summary(settings,pre,quick_packet,None if timeout is None else max(.001,deadline-monotonic()),cancelled,
                task_name=task_name+' matching and saved-fact summary',scans=scans,investigations=plan)
            receipt=json.loads((pre/'response.json').read_text('utf8'))
    except native_unit.NativeUnitCancelled:raise
    except Exception as exc:error=dict(error_type=type(exc).__name__,error=str(exc))
    check_cancelled(cancelled)
    matching_complete=plan.ready
    if not matching_complete:plan.finish_unconfirmed('匹配复核未完成；已有基线保留作参考，原本无基线的帧按单帧调查。')
    if plan.report_observer is not None:
        def observe_frames(completed):
            by_id={frame['target_observation_id']:frame for frame in completed}
            frames=[by_id.get(i) or plan.record(i,'pending',error='调查尚未完成。') for i in plan.dispatch_targets]
            partial=directory/'partial-report';partial.mkdir(exist_ok=True)
            projected=assemble_framewise(partial,report or dict(answer={},display_answer={}),receipt,frames,plan,matching_complete,error,'','')
            plan.report_observer(projected)
        plan.frame_observer=observe_frames
    try:frames=plan.run(deadline,cancelled)
    except native_unit.NativeUnitCancelled:raise
    except Exception as exc:
        frames=[plan.record(i,'failed',error='分析失败：'+str(exc)) for i in plan.targets]
    if report is None:
        display=dict(presentation='compact/1',has_baseline=plan.operation.get('has_baseline',True),
            summary='已跳过模型匹配复核，沿用内核匹配；逐帧调查状态见下文。' if not plan.matching_review_enabled else '操作级快速总结未完成；逐帧调查状态见下文。',highlights=[],issues=[],other_issues='',
            limitations='未完成的匹配复核、调查或总结不构成原因结论。')
        report=render_saved_summary(directory,display,{},operation=True)
        report.update(answer={},display_answer=display)
    # Preserve the quick summary, then append original responses in saved order.
    html=Path(report['html_path']).read_text('utf8');markdown=Path(report['markdown_path']).read_text('utf8')
    return assemble_framewise(directory,report,receipt,frames,plan,matching_complete,error,html,markdown)


def _saved_operation_duration_ms(plan,execution,side):
    import math
    cases={plan.sources.get(plan.rows[i]['source_id'],{}).get('test_case_name') for i in plan.targets}
    sources=[source for source in plan.sources.values() if source.get('test_case_execution_id')==execution and source.get('side')==side and source.get('test_case_name') in cases]
    windows=set()
    # Native findings retain the canonical, clock-aligned operation bounds even
    # when the report manifest no longer carries the input scope catalogue.
    source_ids={source['source_id'] for source in sources if source.get('source_id')}
    for row in plan.rows.values():
        if row.get('source_id') not in source_ids or row.get('side')!=side:continue
        scope=row.get('scope') or {}
        if scope.get('test_case_execution_id') not in (None,execution):continue
        start,end=scope.get('operation_start_us'),scope.get('operation_end_us')
        if type(start) in (int,float) and type(end) in (int,float) and math.isfinite(start) and math.isfinite(end) and end>start:
            windows.add((start,end))
    if windows:
        if len(windows)==1:
            start,end=next(iter(windows))
            return (end-start)/1000
        return None
    for source in sources:
        for scope in plan.operation_scopes:
            if scope.get('source_id') and scope['source_id']!=source.get('source_id'):continue
            if (scope.get('side')!=side or scope.get('test_case_execution_id')!=execution or
                    scope.get('test_case_name')!=source.get('test_case_name') or
                    scope.get('operation_name')!=plan.operation.get('atom_scene_operation')):continue
            if scope.get('data_directory') and scope['data_directory']!=source.get('data_directory'):continue
            start,end=scope.get('start_us'),scope.get('end_us')
            if type(start) in (int,float) and type(end) in (int,float) and math.isfinite(start) and math.isfinite(end) and end>start:
                windows.add((start,end))
    # This projection never sums frame durations or bridges separate operation windows.
    if len(windows)==1:
        start,end=next(iter(windows))
        return (end-start)/1000
    return None


def comparison_coverage(plan):
    """Project saved execution coverage, without scanning Trace or inferring causes."""
    has_baseline=plan.operation.get('has_baseline',True)
    baseline_executions={s.get('test_case_execution_id') for s in plan.sources.values() if s.get('side')=='baseline'}-{None,''}
    groups={}
    for identity in plan.targets:
        frame=plan.frame(identity);execution=frame['execution_id']
        key=execution or '身份未记录：'+str(frame['source_id'])
        row=groups.setdefault(key,dict(execution_id=execution,execution_label=str(execution) if execution else '未提供',
            target_frames=0,saved_candidate_frames=0))
        row['target_frames']+=1
        row['saved_candidate_frames']+=bool(plan.candidates.get(identity))
    missing=[row for row in groups.values() if has_baseline and row['execution_id'] and row['execution_id'] not in baseline_executions]
    incomplete=[row for row in groups.values() if row['execution_id'] in baseline_executions and not row['saved_candidate_frames']]
    value=dict(target_executions=len(groups),missing_baseline_executions=missing,
        missing_baseline_target_frames=sum(row['target_frames'] for row in missing),saved_execution_without_candidates=incomplete)
    # Reuse the native saved-count projector, including both target-only and
    # baseline-only executions. An adjusted delta requires a shared execution.
    counts=None
    if type(plan.operation.get('target_count')) is int and (not has_baseline or type(plan.operation.get('baseline_count')) is int):
        from .summary_statistics import execution_coverage
        case_rows=plan.targets or plan.rows
        cases={plan.sources.get(plan.rows[i]['source_id'],{}).get('test_case_name') for i in case_rows}
        sources=[source for source in plan.sources.values() if source.get('test_case_name') in cases and (has_baseline or source.get('side')=='target')]
        counts=execution_coverage(list(plan.rows.values()),sources,lambda:None)
        totals=counts['totals'];common=counts['summary']['common']
        if has_baseline and counts['declared_execution_identity_complete'] and not incomplete and totals['target_frames']==plan.operation['target_count'] and totals['baseline_frames']==plan.operation['baseline_count']:
            value.update(raw_frame_count_delta=totals['frame_delta'],
                target_only_frames=counts['summary']['target_only']['target_frames'],baseline_only_frames=counts['summary']['baseline_only']['baseline_frames'])
            if common['target_frames'] or common['baseline_frames']:
                value.update(comparable_frame_count_delta=common['frame_delta'],
                    excluded_test_execution_frames=value['target_only_frames']+value['baseline_only_frames'])
    summary_parts=[]
    if 'comparable_frame_count_delta' in value:
        summary_parts.append(('原始差值 %+d 帧，排除执行覆盖差异 %d 帧后，差值 %+d 帧'%
            (value['raw_frame_count_delta'],value['excluded_test_execution_frames'],value['comparable_frame_count_delta']),True))
    elif 'raw_frame_count_delta' in value:
        summary_parts.append(('原始差值 %+d 帧，没有同执行对照'%value['raw_frame_count_delta'],True))
    summary_parts.append(('目标侧 %d 次执行涉及丢帧'%len(groups),False))
    if missing:
        summary_parts.append(('基线缺少 %d 次对应执行，涉及目标 %d 帧'%(len(missing),value['missing_baseline_target_frames']),True))
    executions=[]
    if counts:
        for row in counts['executions']:
            if not (row['target_frames'] or row['baseline_frames'] or row['execution_id'] in groups):continue
            identity=row['execution_id'];common=row['category']=='common'
            # Unidentified groups use their source ID as an aggregation key.
            execution=plan.sources[identity].get('test_case_execution_id') if row['test_case']=='unknown' and identity in plan.sources else identity
            executions.append(dict(row,execution_label=str(execution) if execution else '未提供',
                target_operation_ms=_saved_operation_duration_ms(plan,identity,'target') if row['target_execution_present'] else None,
                baseline_operation_ms=_saved_operation_duration_ms(plan,identity,'baseline') if row['baseline_execution_present'] else None,
                comparable_frame_delta=row['frame_delta'] if common and identity not in {r['execution_id'] for r in incomplete} else None))
    else:
        for row in groups.values():
            executions.append(dict(row,category='common' if row['execution_id'] in baseline_executions else 'target_only',
                baseline_frames=None,target_operation_ms=_saved_operation_duration_ms(plan,row['execution_id'],'target'),
                baseline_operation_ms=_saved_operation_duration_ms(plan,row['execution_id'],'baseline'),comparable_frame_delta=None))
    value['executions']=executions
    value['common_executions']=len([row for row in executions if row['category']=='common'])
    if has_baseline:
        summary_parts.append(('共有执行 %d 次'%value['common_executions'],False))
    rows=[];lines=[]
    missing_execution_ids={row['execution_id'] for row in missing}
    def duration(value):return '%.3f'%value if value is not None else '未提供'
    for row in executions:
        common=row['category']=='common';target_present=row['category']!='baseline_only';baseline_present=row['category']!='target_only'
        state='有同执行基线；帧配对以复核为准' if common else '测试执行覆盖差异：'+('基线无对应执行' if target_present else '目标无对应执行')
        if not has_baseline:state='单版本；基线不适用'
        if common and row['execution_id'] in {r['execution_id'] for r in incomplete}:state='同执行基线存在；本操作/帧对照证据未保存'
        cells=[row['execution_label'],str(row['target_frames']) if target_present else '不适用',
            str(row['baseline_frames']) if baseline_present and row.get('baseline_frames') is not None else '未提供' if baseline_present else '不适用',
            str(row['comparable_frame_delta']) if row['comparable_frame_delta'] is not None else '不适用',
            duration(row['target_operation_ms']) if target_present else '不适用',duration(row['baseline_operation_ms']) if baseline_present else '不适用',state]
        if not baseline_present and row['execution_id'] in missing_execution_ids:
            leading=''.join('<td>'+escape(cell)+'</td>' for cell in cells[:2])
            rows.append('<tr>'+leading+'<td colspan="5"><strong style="color:#b91c1c">'+escape(state)+'</strong></td></tr>')
            cells[-1]='**'+state+'**'
        else:
            rows.append('<tr>'+''.join('<td>'+escape(cell)+'</td>' for cell in cells)+'</tr>')
        lines.append('| '+' | '.join(cells)+' |')
    if incomplete:
        summary_parts.append(('%d 次共有执行缺少本操作的帧对照证据'%len(incomplete),False))
    html_summary='；'.join(
        '<strong style="color:#b91c1c">'+escape(part)+'</strong>' if highlight else escape(part)
        for part,highlight in summary_parts)+'。'
    html='<details class="execution-coverage"><summary><h3 style="display:inline">测试任务执行与对照覆盖</h3></summary><p>'+html_summary+'</p>'
    headers=['原始执行标识','目标丢帧','基线丢帧','差值','目标操作时长（ms）','基线操作时长（ms）','对照状态']
    if rows:
        columns='<colgroup>'+''.join('<col style="width:'+str(width)+'%">' for width in (29,7,7,9,13,13,22))+'</colgroup>'
        html+='<table style="table-layout:fixed;overflow-wrap:anywhere">'+columns+'<thead><tr>'+''.join('<th>'+name+'</th>' for name in headers)+'</tr></thead><tbody>'+''.join(rows)+'</tbody></table>'
    html+='</details>'
    summary='；'.join('**'+part+'**' if highlight else part for part,highlight in summary_parts)+'。'
    markdown='### 测试任务执行与对照覆盖\n\n'+summary+'\n\n| '+' | '.join(headers)+' |\n| '+' | '.join(['---']*len(headers))+' |\n'+'\n'.join(lines)+'\n\n'
    return value,html,markdown


def reproject_saved_operation(directory,manifest,analysis,*,cancelled=lambda:False):
    """Rebuild host presentation from frozen inputs and original frame answers."""
    check=lambda:check_cancelled(cancelled)
    check()
    if analysis.get('summary_architecture')!=ARCHITECTURE:
        raise ValueError('host reprojection requires saved framewise operation results')
    facts=Path(analysis['saved_input_path']);checksum=analysis['saved_input_sha256']
    directory=Path(directory)
    if directory.resolve()==facts.parent.resolve():
        raise ValueError('host reprojection must not overwrite the original operation report')
    if digest(facts)!=checksum:raise ValueError('saved operation facts changed before host reprojection')
    with facts.open(encoding='utf8') as stream:header=json.loads(next(stream))
    operation=header.get('operation')
    if not isinstance(operation,dict) or not operation.get('operation_id'):
        raise ValueError('saved operation header is unavailable')
    review_path=facts.parent/'frame-matching-review.json'
    review=json.loads(review_path.read_text('utf8')) if review_path.is_file() else None
    if review is not None and review.get('input_sha256')!=checksum:
        raise ValueError('saved matching review is not bound to the operation facts')
    plan=FramewisePlan(directory,manifest,operation,facts,[])
    plan.matching_review_enabled=(review or {}).get('review_status')!='skipped_native'
    reviews=(review or {}).get('reviews') or []
    plan.reviews={row['target_observation_id']:row for row in reviews}
    if len(plan.reviews)!=len(reviews) or not set(plan.reviews)<=set(plan.targets):
        raise ValueError('saved matching review target identities changed')
    frames=analysis.get('frame_comparisons') or []
    seen=set();verified_files=[]
    for frame in frames:
        check()
        identity=frame.get('target_observation_id')
        saved_review=frame.get('matching_review') or {}
        if (identity in seen or identity not in plan.targets or saved_review.get('target_observation_id')!=identity
                or identity in plan.reviews and saved_review!=plan.reviews[identity]):
            raise ValueError('saved frame answer does not match its original matching review')
        if saved_review.get('decision') not in ('retain','reference_only','no_correspondence','insufficient','target_only'):
            raise ValueError('saved frame answer has no explicit matching decision')
        if saved_review.get('candidate_observation_id') and saved_review['candidate_observation_id']!=plan.candidates.get(identity):
            raise ValueError('saved frame answer changes the original baseline candidate')
        plan.reviews[identity]=saved_review
        seen.add(identity)
        for kind in ('html','markdown'):
            saved=frame.get('report') or {}
            if saved.get(kind+'_path') and (not saved.get(kind+'_sha256') or
                    digest(saved[kind+'_path'])!=saved[kind+'_sha256']):
                raise ValueError('saved Codrax '+kind+' changed before host reprojection')
            if saved.get(kind+'_path'):verified_files.append((saved[kind+'_path'],saved[kind+'_sha256']))
    if set(plan.dispatch_targets)!=seen:
        raise ValueError('saved frame answers do not cover the original eligible target identities')
    check();directory.mkdir(parents=True,exist_ok=True)
    matching_complete=(not operation.get('has_baseline',True) or bool(review and review.get('complete') is True and plan.ready))
    report=assemble_framewise(directory,dict(answer={},display_answer={}),{},frames,plan,matching_complete,None,'','')
    check()
    if digest(facts)!=checksum or any(digest(path)!=expected for path,expected in verified_files):
        raise ValueError('saved operation evidence changed during host reprojection')
    from .operation_agent_summary import _analysis
    projected=_analysis(report,directory)
    host_fields=('html','comparison_coverage','retained_statistics','generation_in_progress','auxiliary_conclusion')
    return dict(analysis,**{key:projected[key] for key in host_fields},
        host_projection=dict(input_sha256=checksum,original_frame_reports_verified=True,
            matching_review_source='saved_matching_receipt' if review is not None else 'saved_frame_results',
            matching_review_complete=matching_complete,
            **{key:report[key] for key in ('html_path','html_sha256','markdown_path','markdown_sha256')}))


def assemble_framewise(directory,report,receipt,frames,plan,matching_complete,error,html,markdown):
    """Pure saved-result projection, also used for immutable progress snapshots."""
    directory=Path(directory)
    from .compact_summary import generation_state
    from .summary_statistics import SavedStatistics,ms
    from .legacy_report_adapter import _frame_display_name
    has_baseline=plan.operation.get('has_baseline',True)
    saved_statistics=SavedStatistics()
    saved_statistics.set_baseline_scope(plan.operation)
    for row in plan.rows.values():saved_statistics.add(row)
    statistics=saved_statistics.display_groups(list(saved_statistics.roots))
    group_keys={id(group):key for key,group in zip(saved_statistics.groups,statistics)}
    def difference_order(group):
        delta=(group['statistics'].get('baseline_comparison') or {}).get('frame_delta')
        return (delta is None,-delta if delta is not None else 0)
    statistics.sort(key=difference_order)
    # Use the same saved physical-frame memberships as the native counts. Do not
    # sample IDs or deduplicate by VSync: different traces/threads may reuse it.
    frame_evidence={};frame_platforms={};frame_card_keys={}
    for observation,index in saved_statistics.observations.items():
        frame_evidence.setdefault(index,saved_statistics.known[observation])
        row=plan.rows.get(observation) or {}
        if row.get('metric_kind')=='jank':
            frame_card_keys.setdefault(index,observation)
        platform=(row.get('scope') or {}).get('platform')
        if platform:frame_platforms.setdefault(index,platform)
    group_evidence={}
    for root in saved_statistics.roots.values():
        members=group_evidence.setdefault(root['group_ref'],{})
        for index,member in root['members'].items():
            members.setdefault(index,member['side'])
    def frame_vsync_cells(group,side):
        labels=[];links=[]
        for index,member_side in group_evidence[group].items():
            if member_side!=side:continue
            scope=frame_evidence[index]
            vsync=scope.get('vsync_id')
            platform=frame_platforms.get(index)
            if vsync is not None and platform in ('harmony','openharmony','aosp','android','guest'):
                label=_frame_display_name(dict(vsync_id=vsync,scope=dict(platform=platform)))
            else:
                label=str(vsync) if vsync is not None else '未提供'
            labels.append(label)
            observation=frame_card_keys.get(index)
            if observation and vsync is not None:
                links.append(f'<button type="button" class="root-frame-link" data-codrax-side="{side}" '
                    f'data-codrax-observation="{escape(observation,quote=True)}">{escape(label)}</button>')
            else:
                links.append(escape(label))
        visible=5
        rendered='<br>'.join(links[:visible]) or '无'
        if len(links)>visible:
            rendered+=(f'<details class="root-frame-overflow"><summary>查看更多（还有 {len(links)-visible} 帧）</summary>'
                +'<br>'.join(links[visible:])
                +'<br><button type="button" class="root-frame-link" data-codrax-collapse-frames>收起</button></details>')
        return rendered,'\n'.join(labels) or '无'

    def impact_cell(values):
        count=values.get('target_frames')
        return f"{count} 帧\n（{ms(values.get('target_ns'))}）" if count is not None else '未提供'

    metric_labels=['目标影响','基线影响','差值'] if has_baseline else ['目标影响']
    frame_columns=(('target','目标 VSync ID'),('baseline','基线 VSync ID')) if has_baseline else (('target','目标 VSync ID'),)
    statistic_sections={}
    for group in statistics:
        values=group['statistics']
        group_key=group_keys[id(group)]
        roots=[saved_statistics.roots[ref] for ref in saved_statistics.groups[group_key]]
        identity=roots[0]['root_cause_id'] or ''
        section=ROOT_STATISTIC_SECTION_BY_ID.get(identity,'其他已记录结论')
        if identity.startswith('sparse_blocker_running_'):
            section='线程依赖与等待'
        names=list(dict.fromkeys(root['name'] for root in roots))
        impacts=[impact_cell(values)]
        if has_baseline:
            base=values.get('baseline_comparison') or {}
            impacts.extend([
                impact_cell(base),
                str(base['frame_delta']) if base.get('frame_delta') is not None else '未提供',
            ])
        title_html=f'<strong>{escape(group["title"])}</strong>'
        if len(names)>1:
            title='ART 运行时锁竞争' if identity=='art_runtime_lock' else names[0]
            group['display_title']=title
            title_html=(f'<details class="root-cause-variants"><summary>{escape(title)}（{len(names)} 条）</summary><ul>'
                +''.join(f'<li>{escape(name)}</li>' for name in names)+'</ul></details>')
        metrics_html=''.join(f'<td class="root-cause-impact">{"<br>".join(escape(value).splitlines())}</td>' for value in impacts)
        frame_html=[];frame_text=[]
        for side,label in frame_columns:
            links,text=frame_vsync_cells(group_key,side)
            frame_html.append(f'<div><h5>{label}</h5>{links}</div>')
            frame_text.append(text)
        rows,lines=statistic_sections.setdefault(section,([],[]))
        rows.append(f'<th scope="row" class="root-cause-title">{title_html}</th>{metrics_html}'
            '<td><details class="root-cause-frames"><summary>查看帧</summary>'
            '<div class="root-cause-frame-sides">'+''.join(frame_html)+'</div></details></td>')
        cells=[group['title'],*impacts,*frame_text]
        lines.append('| '+' | '.join(value.replace('|','\\|').replace('\n','<br>') for value in cells)+' |')
    statistics_note='同一帧可涉及多类根因，各行帧数不可相加。'
    statistic_body=[]
    for section,(rows,_) in statistic_sections.items():
        category=f'<th scope="rowgroup" rowspan="{len(rows)}" class="root-cause-category">{escape(section)}</th>'
        statistic_body.append('<tbody><tr>'+category+rows[0]+'</tr>'
            +''.join(f'<tr>{row}</tr>' for row in rows[1:])+'</tbody>')
    headers=['一级分类','二级分类',*metric_labels,'帧证据']
    widths=(16,28,14,14,8,20) if has_baseline else (20,38,18,24)
    columns='<colgroup>'+''.join(f'<col style="width:{width}%">' for width in widths)+'</colgroup>'
    statistics_html=('<details class="root-statistics-section"><summary><h3 style="display:inline">预分析根因统计</h3></summary>'
        f'<p>{statistics_note}</p><div class="root-cause-table-wrap"><table class="root-cause-table">{columns}<thead><tr>'
        +''.join(f'<th scope="col">{header}</th>' for header in headers)+'</tr></thead>'
        +''.join(statistic_body)+'</table></div></details><!-- operation-difference-details -->')
    markdown_headers=['二级分类',*metric_labels,*(label for _,label in frame_columns)]
    markdown_header='| '+' | '.join(markdown_headers)+' |\n| '+' | '.join(['---']*len(markdown_headers))+' |\n'
    statistics_markdown='### 预分析根因统计\n\n'+statistics_note+'\n\n'+''.join(
        f'#### {section}\n\n'+markdown_header+'\n'.join(lines)+'\n\n'
        for section,(_,lines) in statistic_sections.items())
    blocks=[];frame_markdown=[];projected=[];shared_blocks={};linked_frames={}
    for frame in frames:
        frame=dict(frame)
        # Reproject saved native HTML; no model call or Markdown conversion.
        if frame.get('answer_markdown') and (frame.get('report') or {}).get('html_path'):
            try:
                from .summary_answer import answer_html
                saved=frame['report'];path=Path(saved['html_path'])
                if saved.get('html_sha256') and digest(path)!=saved['html_sha256']:
                    raise ValueError('saved Codrax HTML changed')
                original=path.read_text('utf-8-sig')
                styles=''.join(re.findall(r'<style\b[^>]*>.*?</style\s*>',original,re.S|re.I))
                light_root=re.search(r':root\s*\{([^}]+)\}',styles,re.S)
                light='<style data-codrax-light-theme>:root{'+(light_root[1] if light_root else '--fg:#202124;--bg:#fff;')+'color-scheme:light;}html,body{background:var(--bg,#fff);color:var(--fg,#202124);}</style>'
                frame['answer_html']=styles+light+answer_html(original)
            except Exception as failure:
                frame['html_render_error']=str(failure)
        projected.append(frame)
        target=frame['target_frame']
        source_sha=(plan.sources.get(target['source_id']) or {}).get('sha256')
        baselines=frame.get('baseline_frames') or []
        same_source=bool(source_sha and baselines and all((plan.sources.get(value['source_id']) or {}).get('sha256')==source_sha for value in baselines))
        source_note='保存清单中目标与基线原 Trace 的 SHA256 相同，本对不构成独立版本样本，不能据此推断版本劣化。' if same_source else ''
        if source_note:frame['source_identity_note']=source_note
        def vsync(value):
            identity=value.get('vsync_id')
            return str(identity) if identity is not None else '未记录'
        label='目标 VSync '+vsync(target)
        if frame.get('baseline_frames'):
            label+=' · 基线 VSync '+', '.join(vsync(value) for value in frame['baseline_frames'])
        label+=' · 线程 %s · %.9f–%.9f s'%(target['thread_id'],target['start_ns']/1e9,target['end_ns']/1e9)
        generation=generation_state(frame['status'],bool(frame.get('answer_html') or frame['answer_markdown']),frame.get('in_progress'))
        text=frame['answer_markdown'] or ('结论生成中。' if generation['in_progress'] else frame.get('error') or '未取得有效分析结论。')
        state=generation['label']
        button='<button type="button" data-codrax-frame="'+escape(frame['comparison_id'],quote=True)+'">查看帧分析</button>'
        shared=frame.get('investigation_id')
        if shared and shared in shared_blocks:
            linked_frames[shared].append(escape(label)+' · '+button)
            frame_markdown.append('## '+label+'\n\n状态：'+state+'\n\n本帧共享区间调查 '+shared+' 的结论，原文见该区间首条结果。')
            continue
        if shared:
            shared_blocks[shared]=len(blocks);linked_frames[shared]=[escape(label)+' · '+button]
        body='<pre style="white-space:pre-wrap;overflow-wrap:anywhere">'+escape(text)+'</pre>'
        if frame.get('answer_html'):
            document='<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><main>'+frame['answer_html']+'</main>'
            body='<iframe title="'+escape(label,quote=True)+' · Codrax 原始回答" sandbox="" srcdoc="'+escape(document,quote=True)+'" style="width:100%;height:720px;border:0"></iframe>'
        failure=('<p>'+escape(frame['error'])+'</p>' if frame.get('error') and not generation['in_progress'] and (frame.get('answer_html') or frame['answer_markdown']) else '')
        links='<!--interval-links:'+shared+'-->' if shared else '<p>'+escape(state)+' · '+button+'</p>'
        blocks.append('<details class="codrax-frame-result"><summary>'+escape(label)+' · '+escape(state)+'</summary>'+links+('<p>'+escape(source_note)+'</p>' if source_note else '')+body+failure+'</details>')
        frame_markdown.append('## '+label+('\n\n区间调查：'+shared if shared else '')+'\n\n状态：'+state+'\n\n'+(source_note+'\n\n' if source_note else '')+text)
    for identity,index in shared_blocks.items():
        links='<p>本区间关联帧：</p><ul>'+''.join('<li>'+value+'</li>' for value in linked_frames[identity])+'</ul>'
        blocks[index]=blocks[index].replace('<!--interval-links:'+identity+'-->',links)
    scope_note=('本轮按 %d 个区间调查，关联 %d 个目标帧。'%(len(shared_blocks),len(frames)) if shared_blocks else '本轮调查 %d 个目标帧。'%len(frames))
    generation_in_progress=any(generation_state(f['status'],False,f.get('in_progress'))['in_progress'] for f in frames)
    if generation_in_progress:scope_note+='结论生成中，已生成的逐帧结论持续更新。'
    if plan.investigation_scope=='paired':
        scope_note+='仅包含复核后的匹配/参考帧对，其他 %d 个目标帧未纳入本轮，不据此认定版本劣化原因。'%(len(plan.targets)-len(frames))
    elif plan.investigation_scope=='eligible':
        excluded=[i for i in plan.targets if plan.execution_difference(i) is not None]
        scope_note+='已排除 %d 个测试执行覆盖不同的目标帧；其余目标帧全部调查，有可用对照时分析差异，没有对照时调查单帧。'%len(excluded)
    navigation="""<style>
.root-cause-table-wrap{overflow-x:auto}
.root-cause-table{table-layout:fixed;min-width:38rem;margin:0}
.root-cause-table th,.root-cause-table td{padding:10px;vertical-align:top;text-align:left;overflow-wrap:anywhere}
.root-cause-table tbody+tbody tr:first-child>*{border-top-color:#aab7c9}
.root-cause-table .root-cause-category{background:transparent}
.root-cause-table .root-cause-title{background:#fff;font-weight:600}
.root-cause-impact{font-variant-numeric:tabular-nums}
.root-cause-variants,.root-cause-frames{margin:0}
.root-cause-variants ul{margin:4px 0;padding-left:20px}
.root-cause-frame-sides h5{margin:0;color:#475569;font-size:12px;font-weight:500}
.root-cause-frames>summary{color:#1d4ed8;font-size:13px}
.root-cause-frame-sides{display:grid;gap:8px;margin-top:6px}
.root-frame-link{padding:0;border:0;background:none;color:#1d4ed8;text-decoration:underline;overflow-wrap:anywhere;cursor:pointer}
.root-frame-overflow{margin:4px 0 0}
.root-frame-overflow[open]>summary{display:none}
</style>
<script>document.addEventListener('click',function(event){
    const collapse=event.target.closest('[data-codrax-collapse-frames]');
    if(collapse){
        const details=collapse.closest('details');
        details.open=false;
        details.querySelector('summary').focus();
        return;
    }
    const button=event.target.closest('[data-codrax-frame],[data-codrax-observation]');
    if(button)parent.postMessage({type:'codrax-focus-frame',
        comparison_id:button.dataset.codraxFrame,observation_id:button.dataset.codraxObservation,
        side:button.dataset.codraxSide},'*');
});</script>"""
    section_title='Codrax 区间对比结论' if shared_blocks else 'Codrax 逐帧对比结论'
    addition='' if plan.investigation_scope=='statistics_only' else '<section><h2>'+section_title+'</h2><p>'+scope_note+'</p>'+''.join(blocks)+'</section>'
    coverage,coverage_html,coverage_markdown=comparison_coverage(plan)
    def count_label(value):return str(value) if type(value) is int else '未提供'
    target_total=plan.operation.get('target_count');baseline_total=plan.operation.get('baseline_count')
    totals=['目标 '+count_label(target_total)+' 帧']
    differences=[]
    if has_baseline:
        totals.append('基线 '+count_label(baseline_total)+' 帧')
        if coverage['common_executions']==0 and 'raw_frame_count_delta' in coverage:
            differences.append('同执行差值不可用')
            differences.append('原始差值 %+d'%coverage['raw_frame_count_delta'])
        else:
            delta=coverage.get('comparable_frame_count_delta',plan.operation.get('frame_count_delta'))
            differences.append('差值 '+('%+d'%delta if type(delta) is int else '未提供'))
            if coverage.get('excluded_test_execution_frames'):
                differences[-1]+='（排除测试用例执行差异 %d 帧）'%coverage['excluded_test_execution_frames']
                differences.append('原始差值 %+d'%coverage['raw_frame_count_delta'])
    total_items=['<strong>'+escape(value)+'</strong>' for value in totals]
    total_items.extend('<strong style="color:#b91c1c">'+escape(value)+'</strong>' for value in differences)
    totals_html='<div class="operation-statistics-totals">'+' · '.join(total_items)+'</div>'
    # The saved quick-analysis prose belongs to a previous run. Only retain its
    # shared deterministic statistics implementation in this presentation.
    auxiliary='<section><h2>辅助统计与快速分析</h2>'+totals_html+coverage_html+statistics_html+'</section>'
    html='<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>body{font:14px/1.75 system-ui,sans-serif;margin:20px;color:#172033;background:#fff}h2{font-size:21px;margin:24px 0 12px}h3{font-size:17px}table{border-collapse:collapse;width:100%;margin:12px 0}th,td{border:1px solid #dce2eb;padding:8px;text-align:left}th{background:#f3f6fa}.operation-statistics-totals{padding:12px;background:#f3f6fa;border-radius:6px}details{margin:14px 0}summary{cursor:pointer;font-weight:600}button{padding:5px 10px;cursor:pointer}iframe{background:#fff}</style></head><body>'+auxiliary+addition+navigation+'</body></html>'
    markdown='# 辅助统计与快速分析\n\n'+' · '.join(totals+differences)+'\n\n'+coverage_markdown+statistics_markdown
    if plan.investigation_scope!='statistics_only':markdown+='\n\n# '+section_title+'\n\n'+scope_note+'\n\n'+'\n\n'.join(frame_markdown)
    paths=dict(html_path=str(directory/'report.html'),markdown_path=str(directory/'report.md'))
    atomic_text(paths['html_path'],html);atomic_text(paths['markdown_path'],markdown)
    paths.update(html_sha256=digest(paths['html_path']),markdown_sha256=digest(paths['markdown_path']))
    complete=matching_complete and all(f['status']=='succeeded' for f in frames)
    frames=projected
    investigations={}
    for frame in frames:
        if frame.get('report'):
            identity=frame.get('investigation_id') or frame['comparison_id']
            investigations.setdefault(identity,dict(investigation_id=identity,operation_ids=[plan.operation['operation_id']],
                status=frame['status'],report=frame['report'],target_observation_ids=frame.get('investigation_target_ids') or [frame['target_observation_id']]))
    response=dict(receipt,transport='framewise-standard-request/1',summary_architecture=ARCHITECTURE,frame_comparisons=frames,
        frame_matching_review_complete=matching_complete,final_review_scope='matching_review_only' if plan.matching_review_enabled else 'native_matching_only',
        matching_review_status='enabled' if plan.matching_review_enabled else 'skipped_native',
        frame_investigation_scope=plan.investigation_scope,investigation_target_count=len(frames),
        codrax_investigations=list(investigations.values()),
        retained_statistics=statistics,comparison_coverage=coverage,generation_in_progress=generation_in_progress,
        synthesis_status='complete' if complete else 'partial',preanalysis_error=error)
    response.update(answer={},display_answer={})
    atomic_json(directory/'response.json',response,ensure_ascii=False)
    return dict(report,**paths,**{k:v for k,v in response.items() if k not in ('answer','display_answer')},
        answer=response['answer'],display_answer=response['display_answer'])
