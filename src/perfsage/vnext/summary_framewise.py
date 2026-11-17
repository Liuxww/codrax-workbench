"""Review saved pairings, run ordinary Codrax requests per frame, retain prose."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import nullcontext
from html import escape
from pathlib import Path
from time import monotonic
import json
import re

from perfsage import native_unit
from perfsage.codrax_capacity import endpoint_pool_slot, SUMMARY_ENDPOINT_CONCURRENCY
from perfsage.native_trace_text import export_frame_window
from perfsage.report_recovery import atomic_json, atomic_text
from .contracts import stable_id
from .execution_control import check_cancelled
from .importer import detect, digest
from .summary_llm import _fragments

ARCHITECTURE='langchain-framewise-codrax/1'
FRAME_PROMPT_VERSION='frame-standard-request/5'


def _native_preanalysis_markdown(rows,sources,operation):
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
    lines=['# 已保存的帧预分析', '', '操作：'+text(operation.get('atom_scene_operation'))+'。', '',
        '以下转述已保存的原生测量和根因。时间范围为半开区间 [起点, 终点)。不同线程、包含耗时及重叠影响不能直接相加；未知或未提供不等于零。', '']
    for index,row in enumerate(rows):
        source=sources.get(row.get('source_id'),{});scope=row.get('scope') or {}
        metrics={key:row[key] for key in ('vsync_id','frame_duration_ms','scheduler_states','scheduler_accounting','scheduler_threads','function_name') if key in row}
        metrics.update(row.get('frame_metrics') or {})
        lines+=['## '+('目标帧' if index==0 else '基线帧'), '',
            'Trace：'+text(row.get('trace_name') or Path(source.get('path') or '').name)+'；Vsync：'+text(metrics.get('vsync_id',row.get('vsync_id')))+'；线程 ID：'+text(row.get('thread_id'))+'。',
            '帧范围：['+text(row.get('start_ns'))+', '+text(row.get('end_ns'))+') ns；帧时长：'+measured(metrics.get('frame_duration_ms'),'ms')+'；保存的丢帧计数：'+text(row.get('count'))+'。',
            '操作范围：['+text(scope.get('operation_start_us'))+', '+text(scope.get('operation_end_us'))+') us；原始执行标识：'+_execution_display_label(source)+'。']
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
        return dict(comparison_id=stable_id('frame-request',(self.operation['operation_id'],identity,review)),
            operation_id=self.operation['operation_id'],target_observation_id=identity,
            target_frame=self.frame(identity),baseline_frames=[self.frame(base)] if base else [],
            matching_review=review,status=status,method='standard_request',answer_markdown='',**extra)

    def investigate_frame(self,identity,deadline,cancelled):
        from .agent_report import invoke_report
        tick=monotonic();local_deadline=float('inf') if deadline is None else deadline
        def check():
            check_cancelled(cancelled)
            if monotonic()>=local_deadline:raise TimeoutError('frame investigation deadline exhausted, including queue/preparation')
            return False
        review=self.reviews[identity];ids=[identity]+([review['candidate_observation_id']] if review['candidate_observation_id'] else [])
        request_mode='frame_difference' if len(ids)>1 else 'single_frame'
        guide=Path(__file__).with_name('guides')/('frame-difference-request.md' if len(ids)>1 else 'single-frame-request.md')
        prompt=guide.read_text('utf8');prompt_sha256=digest(guide)
        directory=self.directory/'frames'/stable_id('frame-request',(identity,FRAME_PROMPT_VERSION,request_mode,prompt_sha256));directory.mkdir(parents=True,exist_ok=True)
        marker=directory/'completed.json'
        cache_identity=dict(facts=self.input_sha256,review=review,prompt_version=FRAME_PROMPT_VERSION,
            request_mode=request_mode,prompt_sha256=prompt_sha256,
            sources=[{k:self.sources[self.rows[i]['source_id']].get(k) for k in
                ('source_id','path','sha256','file_identity','size_bytes','plan_identity','acquisition_identity')} for i in ids],
            executables=self.executable_identity)
        if marker.is_file():
            old=json.loads(marker.read_text('utf8'))
            if old.get('cache_identity')==cache_identity and old.get('status')=='succeeded':
                report=old['report']
                if not all(digest(report[k+'_path'])==report[k+'_sha256'] for k in ('html','markdown')):
                    raise ValueError('cached frame report content changed')
                return old
        try:
            check()
            with endpoint_pool_slot(self.endpoints,SUMMARY_ENDPOINT_CONCURRENCY,check) as endpoint:
                clips=[]
                source_ids=list(dict.fromkeys(self.rows[item]['source_id'] for item in ids))
                borrowed=self.source_inputs.borrow(source_ids,check) if self.source_inputs is not None else nullcontext(self.sources)
                with borrowed as actual_sources:
                    for index,item in enumerate(ids):
                        check();row=self.rows[item];source=dict(actual_sources[row['source_id']])
                        if source.get('format') in (None,'unverified_trace'):source['format']=detect(source['path'],max_bytes=1024*1024)
                        path=directory/('target.ftrace' if index==0 else 'baseline.ftrace')
                        export_frame_window(source,path,row['start_ns'],row['end_ns'],cancelled=cancelled)
                        clips.append(dict(side='目标' if index==0 else '基线',path=str(path.resolve()),
                            thread_id=row.get('thread_id'),start_ns=row['start_ns'],end_ns=row['end_ns']))
                selected=directory/'selected-facts.jsonl'
                preanalysis_rows=[]
                for item in ids:
                    value=dict(self.rows[item])
                    # Keep native results; historical model prose is not native preanalysis.
                    for field in ('agent_investigation','agent_candidates'):value.pop(field,None)
                    value.pop('baseline',None)  # Baseline is its own exact observation below.
                    for field in ('comparison','matching_review','baseline_operation_alignment'):value.pop(field,None)
                    if len(ids)==1 or review['decision']!='retain':
                        for field in ('comparison','difference_results','difference_investigation','baseline_operation_alignment'):
                            value.pop(field,None)
                    preanalysis_rows.append(value)
                atomic_text(selected,''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in preanalysis_rows))
                readable=directory/'preanalysis.md'
                atomic_text(readable,_native_preanalysis_markdown(preanalysis_rows,self.sources,self.operation))
                preanalysis=dict(path=str(readable.resolve()),sha256=digest(readable),
                    source_facts_sha256=self.input_sha256,observation_ids=ids,
                    content='saved native frame measurements, root results and applicable original-pair results')
                def seconds(v):return '%d.%09d'%(v//1_000_000_000,v%1_000_000_000)
                question=''
                for item,clip in zip(ids,clips):
                    row=self.rows[item];source=self.sources[row['source_id']]
                    vsync=(row.get('frame_metrics') or {}).get('vsync_id',row.get('vsync_id'))
                    trace=row.get('trace_name') or source.get('path') or '未提供'
                    question+='%s Trace：%s；帧 Vsync：%s；线程 ID：%s；帧窗口：[%s, %s) 秒。\n'%(clip['side'],trace,vsync if vsync is not None else '未提供',clip['thread_id'] if clip['thread_id'] is not None else '未提供',seconds(clip['start_ns']),seconds(clip['end_ns']))
                    question+='对应裁片：'+clip['path']+'\n'
                question+='\n'+prompt+'\n\n'
                question+='所附裁片保留帧前后上下文；允许按标准工具自主调查，但裁片之外的信息未提供，不能视为不存在。\n'
                question+='预分析材料：'+str(readable.resolve())+'。已保存测量与根因供调查参考；请围绕本次帧问题给出原因解释。'
                packet=dict(analysis_task='frame_difference_analysis' if len(ids)>1 else 'single_frame_analysis',
                    request_mode=request_mode,prompt_version=FRAME_PROMPT_VERSION,prompt_sha256=prompt_sha256,
                    operation=self.operation,frame=identity,matching_review=review,clips=clips,preanalysis=preanalysis,question=question)
                def arguments(endpoint,packet,html,md,request):
                    # Ordinary main CLI: multiple materials are named and logged,
                    # never a repeated --htrace or a private comparison protocol.
                    args=list(endpoint.get('runtime_args') or [])+['--request',question,'--log',str(readable.resolve())]
                    for clip in clips:args+=['--log',clip['path']]
                    if len(clips)==1:args+=['--htrace',clips[0]['path']]
                    if not any(arg=='--cache-dir' or arg.startswith('--cache-dir=') for arg in args):
                        args+=['--cache-dir',str(html.parent/'cache')]
                    return args+['--report-html',str(html),'--report-md',str(md)]
                check()
                from .summary_answer import answer_markdown
                attempts=[];result=None
                for number in (1,2):
                    check()
                    attempt=directory/('attempt-%d'%number);attempt.mkdir(exist_ok=True)
                    started=monotonic();failure=None
                    try:
                        report=invoke_report(endpoint,attempt,packet,None if local_deadline==float('inf') else local_deadline-monotonic(),cancelled,
                            argument_builder=arguments,task_name='per-frame standard request attempt %d'%number,preserve_original=True,
                            endpoint_concurrency=SUMMARY_ENDPOINT_CONCURRENCY,endpoint_admitted=True)
                    except native_unit.NativeUnitCancelled:raise
                    except Exception as error:
                        failure=dict(error_type=type(error).__name__,error=str(error))
                        report=None
                        md=attempt/'report.md';html=attempt/'report.html'
                        if md.is_file() and html.is_file() and md.stat().st_size and html.stat().st_size:
                            report=dict(markdown_path=str(md),html_path=str(html),markdown_sha256=digest(md),html_sha256=digest(html))
                    raw=Path(report['markdown_path']).read_text('utf-8-sig') if report else ''
                    answer=answer_markdown(raw).strip() if raw else ''
                    if '# 问题' in raw and '# 回答' not in raw:answer=''
                    attempts.append(dict(attempt=number,elapsed_seconds=monotonic()-started,
                        output_available=bool(answer),failure=failure))
                    atomic_json(directory/'attempts.json',attempts,ensure_ascii=False)
                    if answer:
                        result=self.record(identity,'partial' if failure else 'succeeded',report=report,attempts=attempts)
                        result['answer_markdown']=answer
                        break
                if result is None:
                    result=self.record(identity,'failed',error='分析失败：Codrax首次调用及一次重试均未输出有效结论。',attempts=attempts)
        except native_unit.NativeUnitCancelled:raise
        except Exception as error:
            result=self.record(identity,'timed_out' if isinstance(error,TimeoutError) else 'failed',
                error_type=type(error).__name__,error=str(error))
        result.update(cache_identity=cache_identity,elapsed_seconds=monotonic()-tick,
            request_mode=request_mode,prompt_version=FRAME_PROMPT_VERSION,prompt_sha256=prompt_sha256)
        atomic_json(marker,result,ensure_ascii=False)
        return result

    def run(self,deadline,cancelled):
        if not self.ready:raise ValueError('all frame matching reviews must finish before Codrax dispatch')
        if not self.endpoints:raise ValueError('no configured Codrax executables')
        results={};targets=list(self.dispatch_targets)
        with ThreadPoolExecutor(max_workers=len(self.endpoints)*SUMMARY_ENDPOINT_CONCURRENCY) as pool:
            pending={pool.submit(self.investigate_frame,i,deadline,cancelled):i for i in targets}
            while pending:
                check_cancelled(cancelled)
                done,_=wait(pending,timeout=.25,return_when=FIRST_COMPLETED)
                if not done:continue
                for future in done:
                    identity=pending.pop(future)
                    try:results[identity]=future.result()
                    except native_unit.NativeUnitCancelled:raise
                    except Exception as error:results[identity]=self.record(identity,'failed',error_type=type(error).__name__,error=str(error))
                progress=dict(completed=len(results),total=len(targets),frames=[results[i] for i in targets if i in results])
                try:
                    atomic_json(self.directory/'frame-progress.json',progress,ensure_ascii=False)
                    if self.frame_observer is not None:self.frame_observer(progress['frames'])
                except native_unit.NativeUnitCancelled:raise
                except Exception:
                    check_cancelled(cancelled)
                    import logging
                    logging.getLogger(__name__).exception('stage=frame_summary_refresh status=deferred; investigations continue')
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
        if reused:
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
            summary='操作级快速总结未完成；逐帧调查状态见下文。',highlights=[],issues=[],other_issues='',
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
        row=groups.setdefault(key,dict(execution_id=execution,execution_label=frame['execution_label'],target_frames=0,saved_candidate_frames=0))
        row['target_frames']+=1
        row['saved_candidate_frames']+=bool(plan.candidates.get(identity))
    missing=[row for row in groups.values() if has_baseline and row['execution_id'] and row['execution_id'] not in baseline_executions]
    incomplete=[row for row in groups.values() if row['execution_id'] in baseline_executions and not row['saved_candidate_frames']]
    value=dict(target_executions=len(groups),missing_baseline_executions=missing,
        missing_baseline_target_frames=sum(row['target_frames'] for row in missing),saved_execution_without_candidates=incomplete)
    # Reuse the native saved-count projector, including both target-only and
    # baseline-only executions. Publish an adjusted delta only with full counts.
    counts=None
    if type(plan.operation.get('target_count')) is int and (not has_baseline or type(plan.operation.get('baseline_count')) is int):
        from .summary_statistics import execution_coverage
        cases={plan.sources.get(plan.rows[i]['source_id'],{}).get('test_case_name') for i in plan.targets}
        sources=[source for source in plan.sources.values() if source.get('test_case_name') in cases and (has_baseline or source.get('side')=='target')]
        counts=execution_coverage(list(plan.rows.values()),sources,lambda:None)
        totals=counts['totals'];common=counts['summary']['common']
        if has_baseline and counts['declared_execution_identity_complete'] and not incomplete and totals['target_frames']==plan.operation['target_count'] and totals['baseline_frames']==plan.operation['baseline_count']:
            value.update(raw_frame_count_delta=totals['frame_delta'],comparable_frame_count_delta=common['frame_delta'],
                excluded_test_execution_frames=counts['summary']['target_only']['target_frames']+counts['summary']['baseline_only']['baseline_frames'],
                target_only_frames=counts['summary']['target_only']['target_frames'],baseline_only_frames=counts['summary']['baseline_only']['baseline_frames'])
    message='基线缺少对应操作或执行 ID 的部分属于测试任务执行/覆盖差异，不是已确认的版本性能劣化。原始数量差保留用于统计，不能直接解释为版本新增丢帧。'
    summary='目标丢帧观察涉及 %d 次执行；基线缺少同执行 ID 的 %d 次执行，涉及 %d 条目标丢帧观察。'%(len(groups),len(missing),value['missing_baseline_target_frames'])
    if not has_baseline:
        message='单版本分析：展示目标侧保存的执行与操作范围；基线对照不适用。'
        summary='目标丢帧观察涉及 %d 次执行。'%len(groups)
    if 'comparable_frame_count_delta' in value:
        summary+='原始丢帧差值 %+d；排除测试用例执行差异 %d 帧后，可对照执行的丢帧差值 %+d。'%(value['raw_frame_count_delta'],value['excluded_test_execution_frames'],value['comparable_frame_count_delta'])
    display_labels={}
    for source in plan.sources.values():
        label=_execution_display_label(source)
        if label!='未提供':display_labels.setdefault(source.get('test_case_execution_id'),set()).add(label)
    identities={key:' / '.join(sorted(labels)) for key,labels in display_labels.items()}
    executions=[]
    if counts:
        for row in counts['executions']:
            if not (row['target_frames'] or row['baseline_frames'] or row['execution_id'] in groups):continue
            identity=row['execution_id'];common=row['category']=='common'
            executions.append(dict(row,execution_label=identities.get(identity) or '未提供',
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
    if has_baseline:summary+='另有 %d 次执行在两侧均有来源，详见下表；执行来源对应不等于严格帧配对。'%value['common_executions']
    rows=[];lines=[]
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
        rows.append('<tr>'+''.join('<td>'+escape(cell)+'</td>' for cell in cells)+'</tr>')
        lines.append('| '+' | '.join(cells)+' |')
    if incomplete:
        summary+='另有 %d 次执行存在同执行基线 Trace，但未保存本操作/帧的对照证据，不能据此断言操作缺失或性能劣化。'%len(incomplete)
    html='<details class="execution-coverage"><summary><h3 style="display:inline">测试任务执行与对照覆盖</h3></summary><p>'+message+'</p><p>'+summary+'</p>'
    if any(row['execution_label']=='未提供' for row in executions):
        html+='<p>部分来源未保存原始执行标识，显示为“未提供”；内部关联键仅用于匹配与统计，不作为原始标识展示。</p>'
    if any(source.get('execution_display_kind')=='original_capture_directory' and _execution_display_label(source)!='未提供' for source in plan.sources.values()):
        html+='<p>本批原始数据未提供独立执行 ID；下表使用原始版本与采集目录标识，不使用联调数据的内部生成值。</p>'
    html+='<p>当前操作：'+escape(plan.operation.get('atom_scene_operation') or '未提供')+'。操作时长按保存的半开操作区间换算为 ms，不是丢帧耗时之和；无对应执行不记为零时长。</p>'
    headers=['原始执行标识','目标丢帧','基线丢帧','共有执行差值','目标操作时长（ms）','基线操作时长（ms）','对照状态']
    if rows:
        columns='<colgroup>'+''.join('<col style="width:'+str(width)+'%">' for width in (29,7,7,9,13,13,22))+'</colgroup>'
        html+='<table style="table-layout:fixed;overflow-wrap:anywhere">'+columns+'<thead><tr>'+''.join('<th>'+name+'</th>' for name in headers)+'</tr></thead><tbody>'+''.join(rows)+'</tbody></table>'
    html+='</details>'
    markdown='### 测试任务执行与对照覆盖\n\n'+message+'\n\n'+summary+'\n\n| '+' | '.join(headers)+' |\n| '+' | '.join(['---']*len(headers))+' |\n'+'\n'.join(lines)+'\n\n'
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
    saved_statistics=SavedStatistics()
    saved_statistics.set_baseline_scope(plan.operation)
    for row in plan.rows.values():saved_statistics.add(row)
    statistics=saved_statistics.display_groups(list(saved_statistics.roots))
    def difference_order(group):
        delta=(group['statistics'].get('baseline_comparison') or {}).get('frame_delta')
        return (delta is None,-delta if delta is not None else 0)
    statistics.sort(key=difference_order)
    statistic_rows=[];statistic_lines=[]
    for group in statistics:
        values=group['statistics'];base=values.get('baseline_comparison') or {}
        cells=[group['title'],str(values['target_frames']),ms(values['target_ns']),
            str(base.get('target_frames')) if base.get('target_frames') is not None else '未提供',
            ms(base.get('target_ns')),str(base.get('frame_delta')) if base.get('frame_delta') is not None else '未提供']
        statistic_rows.append('<tr>'+''.join('<td>'+escape(value)+'</td>' for value in cells)+'</tr>')
        statistic_lines.append('| '+' | '.join(cells)+' |')
    headers=['原始根因分类','目标涉及帧','目标影响量','基线涉及帧','基线影响量','原始涉及帧数量差']
    statistics_note='复用既有原生计数、去重与影响量投影。同帧可能涉及多类原因，各行不能相加；这些原始统计尚未排除测试执行覆盖差异，不等同于版本劣化。'
    columns='<colgroup>'+''.join('<col style="width:'+str(width)+'%">' for width in (34,12,15,12,15,12))+'</colgroup>'
    statistics_html='<details class="root-statistics-section"><summary><h3 style="display:inline">预分析根因统计</h3></summary><p>'+statistics_note+'</p><table class="root-statistics">'+columns+'<thead><tr>'+''.join('<th>'+value+'</th>' for value in headers)+'</tr></thead><tbody>'+''.join(statistic_rows)+'</tbody></table></details>'
    statistics_markdown='### 预分析根因统计\n\n'+statistics_note+'\n\n| '+' | '.join(headers)+' |\n| '+' | '.join(['---']*len(headers))+' |\n'+'\n'.join(statistic_lines)+'\n\n'
    blocks=[];frame_markdown=[];projected=[]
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
        body='<pre style="white-space:pre-wrap;overflow-wrap:anywhere">'+escape(text)+'</pre>'
        if frame.get('answer_html'):
            document='<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><main>'+frame['answer_html']+'</main>'
            body='<iframe title="'+escape(label,quote=True)+' · Codrax 原始回答" sandbox="" srcdoc="'+escape(document,quote=True)+'" style="width:100%;height:720px;border:0"></iframe>'
        failure=('<p>'+escape(frame['error'])+'</p>' if frame.get('error') and not generation['in_progress'] and (frame.get('answer_html') or frame['answer_markdown']) else '')
        blocks.append('<details class="codrax-frame-result"><summary>'+escape(label)+' · '+escape(state)+'</summary><p>'+escape(state)+' · '+button+'</p>'+('<p>'+escape(source_note)+'</p>' if source_note else '')+body+failure+'</details>')
        frame_markdown.append('## '+label+'\n\n状态：'+state+'\n\n'+(source_note+'\n\n' if source_note else '')+text)
    scope_note='本轮调查 %d 个目标帧。'%len(frames)
    generation_in_progress=any(generation_state(f['status'],False,f.get('in_progress'))['in_progress'] for f in frames)
    if generation_in_progress:scope_note+='结论生成中，已生成的逐帧结论持续更新。'
    if plan.investigation_scope=='paired':
        scope_note+='仅包含复核后的匹配/参考帧对，其他 %d 个目标帧未纳入本轮，不据此认定版本劣化原因。'%(len(plan.targets)-len(frames))
    elif plan.investigation_scope=='eligible':
        excluded=[i for i in plan.targets if plan.execution_difference(i) is not None]
        scope_note+='已排除 %d 个测试执行覆盖不同的目标帧；其余目标帧全部调查，有可用对照时分析差异，没有对照时调查单帧。'%len(excluded)
    navigation="<script>document.addEventListener('click',function(event){var button=event.target.closest('[data-codrax-frame]');if(button)parent.postMessage({type:'codrax-focus-frame',comparison_id:button.dataset.codraxFrame},'*');});</script>"
    addition='' if plan.investigation_scope=='statistics_only' else '<section><h2>Codrax 逐帧对比结论</h2><p>'+scope_note+'</p>'+''.join(blocks)+'</section>'+navigation
    coverage,coverage_html,coverage_markdown=comparison_coverage(plan)
    def count_label(value):return str(value) if type(value) is int else '未提供'
    target_total=plan.operation.get('target_count');baseline_total=plan.operation.get('baseline_count')
    totals=['目标 '+count_label(target_total)+' 帧']
    if plan.operation.get('has_baseline',True):
        totals.append('基线 '+count_label(baseline_total)+' 帧')
        delta=coverage.get('comparable_frame_count_delta',plan.operation.get('frame_count_delta'))
        totals.append('差值 '+('%+d'%delta if type(delta) is int else '未提供'))
        if coverage.get('excluded_test_execution_frames'):
            totals[-1]+='（排除测试用例执行差异 %d 帧）'%coverage['excluded_test_execution_frames']
            totals.append('原始差值 %+d'%coverage['raw_frame_count_delta'])
    totals_html='<div class="operation-statistics-totals">'+' · '.join('<strong>'+escape(value)+'</strong>' for value in totals)+'</div>'
    # The saved quick-analysis prose belongs to a previous run. Only retain its
    # shared deterministic statistics implementation in this presentation.
    auxiliary='<section><h2>辅助统计与快速分析</h2>'+totals_html+coverage_html+statistics_html+'</section>'
    html='<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>body{font:14px/1.75 system-ui,sans-serif;margin:20px;color:#172033;background:#fff}h2{font-size:21px;margin:24px 0 12px}h3{font-size:17px}table{border-collapse:collapse;width:100%;margin:12px 0}th,td{border:1px solid #dce2eb;padding:8px;text-align:left}th{background:#f3f6fa}.root-statistics{table-layout:fixed}.root-statistics th,.root-statistics td{overflow-wrap:anywhere}.root-statistics td:nth-child(n+2){font-variant-numeric:tabular-nums}.operation-statistics-totals{padding:12px;background:#f3f6fa;border-radius:6px}details{margin:14px 0}summary{cursor:pointer;font-weight:600}button{padding:5px 10px;cursor:pointer}iframe{background:#fff}</style></head><body>'+auxiliary+addition+'</body></html>'
    markdown='# 辅助统计与快速分析\n\n'+' · '.join(totals)+'\n\n'+coverage_markdown+statistics_markdown
    if plan.investigation_scope!='statistics_only':markdown+='\n\n# Codrax 逐帧对比结论\n\n'+scope_note+'\n\n'+'\n\n'.join(frame_markdown)
    paths=dict(html_path=str(directory/'report.html'),markdown_path=str(directory/'report.md'))
    atomic_text(paths['html_path'],html);atomic_text(paths['markdown_path'],markdown)
    paths.update(html_sha256=digest(paths['html_path']),markdown_sha256=digest(paths['markdown_path']))
    complete=matching_complete and all(f['status']=='succeeded' for f in frames)
    frames=projected
    response=dict(receipt,transport='framewise-standard-request/1',summary_architecture=ARCHITECTURE,frame_comparisons=frames,
        frame_matching_review_complete=matching_complete,final_review_scope='matching_review_only',
        frame_investigation_scope=plan.investigation_scope,investigation_target_count=len(frames),
        codrax_investigations=[dict(investigation_id=f['comparison_id'],operation_ids=[plan.operation['operation_id']],
            status=f['status'],report=f['report']) for f in frames if f.get('report')],
        retained_statistics=statistics,comparison_coverage=coverage,generation_in_progress=generation_in_progress,
        synthesis_status='complete' if complete else 'partial',preanalysis_error=error)
    response.update(answer={},display_answer={})
    atomic_json(directory/'response.json',response,ensure_ascii=False)
    return dict(report,**paths,**{k:v for k,v in response.items() if k not in ('answer','display_answer')},
        answer=response['answer'],display_answer=response['display_answer'])
