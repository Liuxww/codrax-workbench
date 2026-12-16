"""Review saved pairings, run Codrax requests per target frame, retain prose."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from contextlib import nullcontext
from copy import copy
from hashlib import sha256
from html import escape
from pathlib import Path, PureWindowsPath
from queue import Empty, SimpleQueue
from threading import Lock
from time import monotonic
import json
import math
import os
import re
import subprocess

from perfsage import native_unit
from perfsage.codrax_capacity import endpoint_key, endpoint_pool_slot, SUMMARY_ENDPOINT_CONCURRENCY
from perfsage.native_trace_text import export_window,export_windows
from perfsage.report_recovery import atomic_json, atomic_text
from .contracts import stable_id
from .execution_control import check_cancelled
from .importer import detect, digest
from .jank_detection import DEFAULT_JANK_FRAME_PERIOD_MS
from .workbench_frame_handoff import JANK_MARKER_WINDOW, RETIRED_JANK_WINDOWS
from .summary_llm import _fragments

ARCHITECTURE='langchain-framewise-codrax/1'
FRAME_PROMPT_VERSION='trace-interval-standard-request/22'

ROOT_STATISTIC_SECTIONS={
    '函数负载':('function_load','thread_high_load','image_decode','image_encode','shader_compile','jit_compile','harmony_text_measure','harmony_animation'),
    '锁与同步':('lock_contention','art_runtime_lock','java_monitor','mixed_java_locks','android_monitor_wait','synchronous_wait','binder_wait'),
    '调度与 CPU 供给':('cpu_supply','cpu_scheduling_delay','priority_insufficiency','priority_inversion',
                      'resource_frequency_cap','frequency_ramp_delay','resource_thermal','resource_power_cap',
                      'resource_cpu_quota','cpu_affinity_wait','cpu_affinity_capacity_limit',
                      'cpu_higher_capacity_occupied','cpu_not_migrated_to_higher_capacity'),
    '线程依赖与等待':('sleep_dependency','harmony_ffrt_wait','harmony_ipc_wait'),
    'I/O 阻塞':('io_blocking',),
    '内存与 GC':('memory_reclaim','gc_execution','gc_completion_wait','gc_pause'),
    '渲染与呈现':('bufferqueue_wait','content_submission_observed','harmony_buffer_wait','texture_upload','harmony_rs_marshal'),
    '原因未明确':('unknown',),
}
ROOT_STATISTIC_SECTION_BY_ID={identity:section for section,identities in ROOT_STATISTIC_SECTIONS.items() for identity in identities}
OPERATION_EVIDENCE_VERSION='whole-operation/8'
STARTUP_LABELS={'cold':'冷启动','hot':'热启动','unknown':'无法判定'}


def scheduler_durations_ms(metrics):
    return {s['name']: s['duration_ms'] for s in metrics.get('scheduler_states', ())
            if s.get('name') in {'running', 'runnable', 'sleep', 'io', 'd'}
            and type(s.get('duration_ms')) in (float, int) and math.isfinite(s['duration_ms'])}


def _startup_evidence_markdown(operation,source_ids):
    comparison=operation.get('startup_state_comparison') or {}
    lines=[]
    for row in comparison.get('executions') or []:
        if row.get('source_id') not in source_ids:continue
        evidence=row.get('startup_evidence') or {}
        side='目标' if row.get('side')=='target' else '基线'
        fact=f'{side} {row["source_id"]} · 主线程 {row.get("main_thread_id") or "未确认"} · {STARTUP_LABELS.get(row.get("state"),"无法判定")}'
        if evidence.get('activation_marker'):
            fact+=f' · {evidence["activation_marker"]} {evidence["activation_ns"]} ns'
        if evidence.get('process_start_ns') is not None:
            fact+=f' · 进程创建 {evidence["process_start_ns"]} ns'
        if row.get('bind_application_ns') is not None:
            fact+=f' · bindApplication {row["bind_application_ns"]} ns'
        if row.get('reason'):fact+=' · '+row['reason']
        lines.append('- '+fact)
    return '\n\n# 本次采集的原生启动条件\n\n'+'\n'.join(lines)+'\n' if lines else ''

def _startup_comparison_text(operation):
    comparison=operation.get('startup_state_comparison') or {}
    counts=comparison.get('counts') or {}
    if not counts:return ''
    sides=[]
    for side,label in (('target','目标'),('baseline','基线')):
        if side=='baseline' and not operation.get('has_baseline',True):continue
        values=counts.get(side) or {}
        parts=[f'{title} {values[state]} 次' for state,title in STARTUP_LABELS.items() if values.get(state)]
        sides.append(label+' '+('、'.join(parts) if parts else '未提供'))
    status=({'same':'一致','different':'不同','unknown':'待确认'}.get(comparison.get('status'),'待确认')
        if operation.get('has_baseline',True) else '')
    return f'启动条件{status} · '+'；'.join(sides)


def _operation_clip_markdown(clips,sources,configuration,cancelled,observations,source_inputs):
    from .summary_scan import scan_operation_clip
    lines=['\n# 调查区间帧记录', '',
        '按各侧 Trace、线程和调查区间统计。相邻丢帧以已观测的帧记录为准。', '']
    for clip in clips:
        side='目标' if clip['side']=='target' else '基线'
        label=f'{side} · {clip["trace_name"]} · [{clip["start_ns"]}, {clip["end_ns"]}) ns'
        if not clip.get('thread_id'):
            lines.append('- '+label+'：锚点线程未保存。')
            continue
        try:
            source=sources[clip['source_id']]
            from .summary_sources import uncached_summary_executor
            execute=(source_inputs.execute if source_inputs is not None and clip['path']==source['path']
                     else uncached_summary_executor(source_inputs))
            options=dict(execute=execute)
            facts=scan_operation_clip(clip,source,configuration,cancelled,**options)
        except (native_unit.NativeUnitCancelled,TimeoutError):
            raise
        except (ValueError,OSError,RuntimeError) as error:
            lines.append(f'- {label}：原生帧目录不可用（{type(error).__name__}）。')
            continue
        counts=facts['counts']
        coverage=facts['selected_thread_coverage']
        incomplete=(facts['truncated'] or coverage.get('catalogue_scan_complete') is not True
            or coverage.get('incomplete_frame_markers') or not clip.get('export_receipt',{}).get('complete',True)
            or (facts.get('trace_integrity') or {}).get('status')=='loss_observed')
        observations.append(dict(side=clip['side'],source_id=clip['source_id'],trace_name=clip['trace_name'],
            thread_id=clip['thread_id'],start_ns=clip['start_ns'],end_ns=clip['end_ns'],counts=counts,
            jank_samples=facts['distribution']['jank_samples'],
            events=facts.get('operation_events') or [],timing_buckets=facts.get('timing_buckets') or [],
            incomplete=bool(incomplete)))
        lines.append(f'- {label} · TID {clip["thread_id"]}：正常 {counts["normal"]}，丢帧 {counts["jank"]}，'
            f'未知 {counts["unknown"]}，最长连续丢帧记录 {counts["longest_observed_jank_run"]}。')
        if incomplete:
            lines.append('  该侧目录截断或覆盖不完整，仅描述已观测记录。')
        for event in facts.get('operation_events') or []:
            lines.append(f'  {event["kind"]}：观察到 {event["count"]} 次；首次 {event["first_name"]} '
                f'{event["first_ns"]} ns，末次 {event["last_name"]} {event["last_ns"]} ns。')
        for sample in facts['distribution']['jank_samples']:
            if sample['normal_records_since_previous_jank'] is not None:
                lines.append(f'  本侧帧 {sample["previous_jank_frame_id"]} 到 {sample["frame_id"]} 之间'
                    f'有 {sample["normal_records_since_previous_jank"]} 条正常帧和 {sample["unknown_records_since_previous_jank"]} 条未知记录。')
    return '\n'.join(lines)+'\n'


def _agent_frame_label(row):
    from .legacy_report_adapter import _frame_display_name
    number=(row.get('frame_metrics') or {}).get('vsync_id',row.get('vsync_id'))
    return _frame_display_name(dict(vsync_id=number,scope=dict(platform=(row.get('scope') or {}).get('platform')),
        top_function=row.get('top_function')))


def _frame_evidence_lines(row,metrics,*,compact_request=False):
    from perfsage.analysis.result_formatting import impact_text
    def text(value):return str(value) if value is not None and value!='' else '未提供'
    def measured(value,unit):return text(value)+(' '+unit if value is not None else '')
    def prose(value):
        if isinstance(value,str):return [value] if value.strip() else []
        if isinstance(value,list):return [line for item in value for line in prose(item)]
        if isinstance(value,dict):return [line for key,item in value.items() if key in
            ('evidence','reason','description','detail','details','text','limitations','unknown_reason') for line in prose(item)]
        return []
    lines=[]
    if metrics.get('frame_duration_ms') is not None:lines.append('帧时长：'+measured(metrics['frame_duration_ms'],'ms')+'。')
    if row.get('count') is not None:lines.append('已保存丢帧计数：'+text(row['count'])+'。')
    accounting={'main_thread_time':'主线程状态时间','frame_wall_time':'帧墙钟时间'}.get(metrics.get('scheduler_accounting'),metrics.get('scheduler_accounting'))
    if accounting:lines.append('调度测量口径：'+text(accounting)+'。')
    threads=metrics.get('scheduler_threads') or []
    if threads:
        for thread in threads:
            states=thread.get('metrics') or []
            detail='；'.join(text(item.get('name'))+' '+measured(item.get('value'),str(item.get('unit') or '').strip()) for item in states)
            lines.append('线程 '+text(thread.get('thread_id'))+'（'+text(thread.get('role'))+'）：'+(detail or '状态测量未提供')+'。')
    else:
        states=metrics.get('scheduler_states') or []
        if states:lines.append('线程状态：'+('；'.join(text(item.get('name'))+' '+measured(item.get('duration_ms'),'ms') for item in states) or '未提供')+'。')
    if metrics.get('function_name'):lines.append('帧函数：'+text(metrics['function_name'])+'。')
    causes=row.get('conclusions') or row.get('analysis_results') or []
    if causes:lines+=['', '### 预分析根因']
    for cause in causes:
        lines.append('- '+text(cause.get('root_cause'))+'；已保存影响量：'+impact_text(cause)+'。')
        if cause.get('thread_id') is not None:
            lines.append('  根因涉及线程：'+text(cause['thread_id'])+'（'+text(cause.get('thread_role'))+'）。')
        for sentence in prose(cause):
            if compact_request:
                # Saved native evidence can contain a second Buffer observation
                # with the same measurement method and attribution limitation.
                sentence=re.sub(
                    r'(Buffer 提交／请求调用内实测等待 [0-9.]+ ms)'
                    r'；(?P<shared>按生产者等待区间并集计量，不叠加下游线程工作'
                    r'；队列容量／释放端点证据仍不完整，不能仅凭调用名确定 Buffer 不足或 GPU 慢)'
                    r'；(补充证据：Buffer 提交／请求调用内实测等待 [0-9.]+ ms)；(?P=shared)(?=；|。|$)',
                    r'\1；\3。两条 Buffer 等待证据均\g<shared>',sentence
                )
            lines.append('  '+sentence)
        original=['%s=%s'%(key,measured(cause[key],key.rsplit('_',1)[-1])) for key in
            ('impact_duration_ns','impact_duration_ms','target_contribution_ns','baseline_contribution_ns','contribution_delta_ns') if key in cause]
        if original:lines.append('  原始量化值：'+'；'.join(original)+'。')
        basis=[text(cause[key]) for key in ('measurement_basis','impact_kind','scheduler_state') if key in cause]
        if cause.get('impact_is_additive') is False:basis.append('不可直接累加')
        if basis:lines.append('  保存口径：'+'；'.join(basis)+'。')
    from .report_conclusions import admitted_differences
    differences=admitted_differences(row)
    investigation=row.get('difference_investigation') or {}
    if attr:=investigation.get('attribution'):
        primary=attr.get('primary') or {}
        lines.append(f"配对分析窗口净差 {attr['wall_delta_ns']/1e6:+.3f} ms。"+primary.get('label',''))
        if primary:
            lines.append(f"主要阶段 {primary['phase_delta_ns']/1e6:+.3f} ms。")
        if 'delta_ns' in primary:
            lines.append(f"该阶段主线程 {primary['state']} {primary['delta_ns']/1e6:+.3f} ms。")
        if primary.get('kind')=='unknown_cpu_execution':
            lines.append(f"未覆盖具体函数点位的 Running {primary['unmarked_delta_ns']/1e6:+.3f} ms。")
        lines.append('整窗主线程各状态差值（含抵消项）'+'、'.join(
            f'{key} {n/1e6:+.3f} ms' for key,n in attr['main_state_deltas_ns'].items())+'。')
        if investigation.get('status')=='incomplete':
            lines.append(f"调度记录缺测，目标 {attr['target_unknown_ns']/1e6:.3f} ms，基线 {attr['baseline_unknown_ns']/1e6:.3f} ms。")
        if not differences:lines.append('未确认主要差异机制，不能从单侧根因推断。')
    if differences:
        lines+=['', '### 已保存的差异预分析']
        for cause in differences:
            lines.append('- '+text(cause.get('root_cause'))+'。')
            lines.extend(prose(cause))
            for key in ('target_contribution_ns','baseline_contribution_ns','contribution_delta_ns'):
                if key in cause:lines.append(key+'：'+measured(cause[key],'ns')+'。')
    lines.extend(prose(row.get('difference_investigation')))
    return lines


def _native_preanalysis_markdown(rows,sources):
    """Present saved native facts as readable text, without deciding causes."""
    def text(value):return str(value) if value is not None and value!='' else '未提供'
    lines=['# 已保存的帧预分析', '',
        '以下转述已保存的原生测量和根因。时间范围为半开区间 [起点, 终点)。不同线程、包含耗时及重叠影响不能直接相加；未知或未提供不等于零。', '']
    for index,row in enumerate(rows):
        source=sources.get(row.get('source_id'),{})
        metrics={key:row[key] for key in ('vsync_id','frame_duration_ms','scheduler_states','scheduler_accounting','scheduler_threads','function_name') if key in row}
        metrics.update(row.get('frame_metrics') or {})
        lines+=['## '+('目标帧' if row.get('side','target' if index==0 else 'baseline')=='target' else '基线帧'), '',
            'Trace：'+text(row.get('trace_name') or Path(source.get('path') or '').name)+'；帧号：'+_agent_frame_label(row)+'；线程 ID：'+text(row.get('thread_id'))+'。',
            '帧范围：['+text(row.get('start_ns'))+', '+text(row.get('end_ns'))+') ns。',
            '原始执行标识：'+_execution_display_label(source)+'。']
        lines.extend(_frame_evidence_lines(row,metrics))
        if not (row.get('conclusions') or row.get('analysis_results')):
            lines+=['', '### 预分析根因', '未提供。']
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
        review=plan.reviews.get(identity) or {}
        if 'candidate_observation_ids' in review:
            verified=[_agent_frame_label(plan.rows[item]) for item in review['candidate_observation_ids']]
            if verified:
                label+='；已核验'+('一对一基线帧 ' if review['decision']=='retain' else '基线对照样本 ')+'、'.join(verified)
            elif review.get('candidate_observation_id'):
                label+='；基线参考帧（仅供定位） '+_agent_frame_label(plan.rows[review['candidate_observation_id']])
            else:
                label+='；缺少通过核验的基线帧'
            lines.append('- '+label+'。')
            continue
        if candidate:
            baseline=plan.frame(candidate)
            label+='；基线参考匹配帧 %s，TID %s'%(_agent_frame_label(plan.rows[candidate]),display(baseline.get('thread_id')))
            if match.get('score') is not None:label+='；原生相似分数 %s'%match['score']
        else:label+='；未建立逐帧对应，'+('本次只有两个 Trace 窗口对照，' if len(group['windows'])>1 else '')+'不能把区间对照写成已确认的帧对'
        lines.append('- '+label+'。')
    if group.get('aligned_segments'):
        lines+=['', '整操作内保留的原生对齐区间（各用本侧 Trace 时钟）：']
        for segment in group['aligned_segments']:
            sides=('目标','基线')
            lines.append('- '+'；'.join(f'{side} [{a}, {b}) ns' for side,(a,b) in zip(sides,segment))+'。')
        if group.get('aligned_segments_truncated'):
            lines.append('其余对齐区间未列出。')
    return '\n'.join(lines)+'\n'


def _release_invocation_cache(scratch):
    """Only a new, successful attempt owns its transient CLI material."""
    from .case_working_set import remove_owned
    import logging
    try:
        if not scratch.is_dir():return
        # Original answers may cite query exports even when their structured
        # conclusions don't. Check both renderings and the raw evidence.
        documents=[path.read_bytes() for name in ('report.html','report.md','root-causes.json')
                   if (path:=scratch.parent/name).is_file()]
        def referenced(path):
            if path.match('trace-frame-selection-*.json'):return True
            filename=path.name.encode('utf8')
            return any(filename in doc for doc in documents)
        for name in ('logs','output','blob'):
            remove_owned(scratch.parent,scratch/name,keep_file=referenced)
    except (OSError,ValueError):
        logging.getLogger(__name__).warning('stage=interval_cache_release path=%s',scratch,exc_info=True)


def _saved_interval_output(attempt,clips,report=None,*,frame_scope=None,selection_targets=(),handoff=None,observation_id=None):
    from .summary_investigation_json import read_frame_selections, read_investigation
    if report is None:
        report={}
        for key,path in (('html',attempt/'report.html'),('markdown',attempt/'report.md')):
            if path.is_file() and path.stat().st_size:
                report[key+'_path']=str(path)
                report[key+'_sha256']=digest(path)
    json_path=attempt/'root-causes.json'
    has_json=json_path.is_file() and json_path.stat().st_size>0
    if not report and not has_json:return None
    raw=Path(report['markdown_path']).read_bytes().decode('utf-8-sig',errors='replace') if report.get('markdown_path') else ''
    output=dict(report=report,answer_markdown=raw,
                investigation_json=read_investigation(json_path,clips,frame_scope=frame_scope),
                investigation_json_path=str(json_path) if has_json else None)
    if selection_targets:
        output['frame_selections']=read_frame_selections(attempt,clips,selection_targets)
    if not raw and (path:=report.get('html_path')):
        output['answer_html']=Path(path).read_bytes().decode('utf-8-sig',errors='replace')
    if handoff:
        from .workbench_frame_handoff import bind_final_output
        try:
            bind_final_output(output, handoff, observation_id, allow_partial=True)
        except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
            # Independently validated findings remain available as investigation evidence.
            investigation = output['investigation_json']
            if not investigation.get('roots'):
                if investigation.get('reason_code'):
                    investigation['artifact_reason_code'] = investigation['reason_code']
                investigation['reason_code'] = 'frame_binding_failed'
            output['investigation_json'].update(comparisons=[], comparison_status='unavailable',
                                                frame_binding_status='invalid')
            output['frame_binding_error']=f'{type(error).__name__}: {error}'
    return output


def _workbench_conclusion_available(output):
    investigation = output.get('investigation_json') or {}
    if 'workbench_frame' not in investigation:
        if not output.get('frame_binding_error'):
            return True
    report = output.get('report') or {}
    workbench = investigation.get('workbench_frame') or {}
    return bool((output.get('answer_markdown') or '').strip() or (output.get('answer_html') or '').strip()
                or report.get('markdown_path') or report.get('html_path')
                or investigation.get('roots') or investigation.get('comparisons') or investigation.get('lock_work')
                or workbench.get('paired_priority') or workbench.get('paired_differences')
                or any(any(metric.get('value_ns') is not None and metric.get('producer') != 'workbench_frame'
                           for metric in metrics.values())
                       for metrics in workbench.get('metrics', {}).values())
                or (workbench.get('replay') or {}).get('status') in ('confirmed', 'excluded'))


def project_saved_report(saved, documents):
    """Read each shared original report once for presentation."""
    projected={}
    for kind in ('html','markdown'):
        path=saved.get(kind+'_path')
        if not path:
            continue
        expected=saved.get(kind+'_sha256')
        key=(kind,path,expected)
        if key not in documents:
            try:
                raw=Path(path).read_bytes()
                if expected and sha256(raw).hexdigest()!=expected:
                    raise ValueError('saved Codrax '+kind+' changed')
                documents[key]=(raw.decode('utf-8-sig'),None)
            except (OSError,ValueError) as error:
                documents[key]=('',str(error))
        projected['answer_'+kind],error=documents[key]
        if error:
            projected[kind+'_render_error']=error
    return projected


def _interval_frame_scope(group,clips,rows):
    target,*references=rows
    def anchor(row):
        return dict(frame_id=(row.get('frame_metrics') or {}).get('vsync_id',row.get('vsync_id')),
                    tid=row['thread_id'],start_ns=row['start_ns'],end_ns=row['end_ns'])
    scope=dict(current=anchor(target))
    if group['confirmed_pair']:
        baseline,=references
        clip=clips[1];receipt=clip['export_receipt']
        if (baseline['source_id']==clip['source_id']
                and max(clip['export_start_ns'],receipt['start_ns'])<=baseline['start_ns']
                <baseline['end_ns']<=min(clip['export_end_ns'],receipt['end_ns'])):
            scope['baseline']=anchor(baseline)
    return scope


def _interval_prompt(group,prompt,operation):
    text=prompt.strip()
    if choice:=group.get('frame_decision'):
        text+=('\n仅对比指定的两帧，不扩大范围。' if group['confirmed_pair'] else
               '\n仅分析指定的目标帧，不寻找基线，不作版本归因。')
        if choice.get('check')=='partial' and group['confirmed_pair']:
            text+='调度覆盖不完整，仅核实各自帧窗内的可见证据，不推算缺测差值，不做版本归因。'
        if choice['action']=='investigate':
            text+='优先解释尚未查明的主要开销，区分已量测事实和假设。'
        if choice['action']=='explore' or choice.get('exploration'):
            text+='独立复核，寻找预分析遗漏的机制及反例。不得将发现外推给同组其他帧。'
        if choice['reason'] not in ('unresolved','representative'):
            text+='\n工作台调查线索（仅供核实）：'+json.dumps(choice['reason'],ensure_ascii=False)
    if (not choice or group['confirmed_pair']) and (questions:=operation.get('focus_questions')):
        text+='\n本次定向验证问题（仅作调查目标，不是已证实事实）：'+json.dumps(questions,ensure_ascii=False)
        text+=('\n在授权窗口内逐项核对生效条件、双侧实测和反例。不能确认时说明缺失的证据，勿从局部变化推断整体收益。'
               if operation.get('has_baseline',True) else '\n限本次操作和授权窗口，核实关键路径、耗时与瓶颈。缺少基线，不做版本比较。')
    labels = [] if os.environ.get('CODRAX_OMIT_TRACE_ATTACHMENT_PREVIEW') == '1' else [(label, ' '.join(value.split())) for key, label in (
        ('test_scene_name', '测试场景'), ('atom_scene_operation', '操作'))
        if isinstance(value := operation.get(key), str) and value.strip()]
    if labels:
        text += '\n本次操作记录（场景信息）：' + '，'.join(
            label + '「' + value + '」' for label, value in labels) + '。'
    if group.get('basis')=='operation_reference':
        text+='\n本次使用已保存的操作参考窗口。结论限于参考级观察，不能写成已确认的帧对差异或归因。'
    return text


def _interval_question(plan,group,clips,prompt,rows,*,frame_scope=None,detail_path=None):
    target_row,*references=rows
    if frame_scope is None:frame_scope=_interval_frame_scope(group,clips,rows)
    local_preview = os.environ.get('CODRAX_OMIT_TRACE_ATTACHMENT_PREVIEW') == '1'
    lines=[_interval_prompt(group,prompt,plan.operation)]
    for question in plan.operation.get('attribution_targets',()):
        if (question['observation_id']==target_row.get('observation_id') and
                question['source_id']==target_row['source_id'] and
                target_row['start_ns']<=question['start_ns']<question['end_ns']<=target_row['end_ns']):
            lines.append(f"优先核实目标帧 {question['phase']} 的 {question['state']}。"+question['probe']+
                         '只在当前授权窗口取证，单侧发现不能充当双侧机制。')
    lines.append('只打开以下 Trace 裁片，每侧最多一份。')
    for clip in clips:
        side='目标' if clip['side']=='target' else '基线'
        # Each invocation runs in intervals/<id>/attempt-N with the exported
        # target.ftrace and baseline.ftrace directly above that directory.
        path = '../' + clip['side'] + '.ftrace' if local_preview else clip['path']
        lines.append(f"{side} Trace 裁片：{path}")
        malformed=clip['export_receipt'].get('malformed_events',0)
        if malformed:lines.append(f'{side}裁片跳过 {malformed} 条无法解码的事件。')
    by_side={clip['side']:clip for clip in clips}
    paired='target' in by_side and 'baseline' in by_side
    if not paired and plan.operation.get('has_baseline'):
        lines.append('本次缺少已对齐的双侧调查区间。')

    def coverage(clip):
        receipt=clip['export_receipt']
        return (max(clip['export_start_ns'],receipt['start_ns']),
                min(clip['export_end_ns'],receipt['end_ns']))

    def covers(clip,row):
        lo,hi=coverage(clip)
        return row['source_id']==clip['source_id'] and lo<=row['start_ns']<row['end_ns']<=hi

    if paired:
        target,baseline=by_side['target'],by_side['baseline']
        search={}
        for clip in (target,baseline):
            lo,hi=coverage(clip)
            search[clip['side']]=(max(clip['start_ns'],lo),min(clip['end_ns'],hi))
        target_lo,target_hi=search['target']
        baseline_lo,baseline_hi=search['baseline']
    selection=None

    def append_frame(row,label):
        frame_label = _agent_frame_label(row)
        if local_preview and not re.fullmatch(r'doFrame [0-9]+', frame_label):
            frame_label = ''
        lines.append(f"{label} {frame_label}：线程号 {row.get('thread_id') or '未提供'}，时间范围 [{row['start_ns']}, {row['end_ns']}) ns。")
        if local_preview:
            durations = scheduler_durations_ms(row.get('frame_metrics') or {})
            lines.append('已保存调度耗时（毫秒）：'+json.dumps(durations))
            return
        if detail_path is not None:return
        metrics=dict(row);metrics.update(row.get('frame_metrics') or {})
        lines.extend(_frame_evidence_lines(row,metrics,compact_request=True))

    lines.append('')
    append_frame(target_row,'目标帧')
    if paired:
        label=_agent_frame_label(target_row)
        trusted='baseline' in frame_scope
        if trusted:
            lines.append('沿用已核验且完整覆盖的基线帧，按所列两侧帧边界和线程测量。')
        else:
            number=re.fullmatch(r'doFrame ([0-9]+)',label)
            frame_start=(target_row.get('scope') or {}).get('do_frame_start_ns')
            if frame_start is None:frame_start=target_row['start_ns']
            thread=target_row.get('thread_id')
            if (number and type(thread) is int and thread>0 and covers(target,target_row)
                    and target_lo<=frame_start<target_hi and baseline_lo<baseline_hi):
                selection=f'目标帧 {label}：comparison.target_frame_vsync={number[1]}，目标 current.pid={thread}（TID）。'
            else:
                lines.append('当前裁片或帧事件不足以执行原生逐帧选帧，保留逐帧对应未知，在独立可靠的范围内继续调查。')
            if not references:lines.append('未保存基线参考帧。')
        for ref in references:
            append_frame(ref,'基线帧' if trusted else '基线参考帧（仅供定位）')
            if not covers(baseline,ref):
                lines.append('该参考帧未被本次基线裁片完整覆盖。')
    if selection:
        def seconds(ns):
            second,fraction=divmod(ns,1_000_000_000)
            return f'{second}.{fraction:09d}'
        lines.extend(['','原生选帧任务（仅适用于本次目标帧）',
            '先调用 trace_query 的 comparison。目标 current 和基线 baseline 均用 source=path、view=frame_catalog，使用上述各自裁片路径。',
            '搜索窗采用各自的 Trace 时钟，半开区间 [time_start, time_end)，工具参数单位为秒。',
            f'目标 current：time_start={seconds(target_lo)}，time_end={seconds(target_hi)}。',
            f'基线 baseline：time_start={seconds(baseline_lo)}，time_end={seconds(baseline_hi)}。',
            selection,
            '基线可以没有丢帧。选帧后执行工具返回的双侧 window_stats 测量查询，再调查丢帧及耗时差异。',
            '若原生选帧未解决，或平台、采集缺少所需帧事件，保留逐帧对应未知，在各侧独立可靠的范围内继续调查。'])
    if detail_path is not None and not local_preview:
        lines.append('完整请求及详细预分析：'+str(detail_path))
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
        '--workbench-frame','--frame-comparison-input','--frame-comparison-result','--trace-source-metadata','--log',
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
    representative_targets=frozenset()
    group_checks=None
    frame_budget=None
    frame_decisions=None
    decide_frames=None

    def __init__(self,directory,manifest,operation,facts_path,endpoints):
        self.directory=Path(directory)
        self.operation=operation
        detection = (manifest.get('config') or {}).get('jank_detection') or {}
        self.jank_frame_period_ms = detection.get('jank_frame_period_ms', DEFAULT_JANK_FRAME_PERIOD_MS)
        self.frame_detection_mode = detection.get('mode')
        self.sources={s['source_id']:s for s in manifest['sources']}
        self.operation_scopes=manifest.get('local_scopes') or []
        self.case_operation_coverage=None
        self.execution_sides={(s.get('test_case_name'),s.get('test_case_execution_id'),s.get('side')) for s in self.sources.values()}
        self.scope_operations={}
        for scope in self.operation_scopes:
            if scope.get('operation_name'):
                self.scope_operations.setdefault((scope.get('test_case_name'),scope.get('test_case_execution_id'),scope.get('side')),set()).add(scope['operation_name'])
        self.report_observer=None
        self.matching_review_enabled=True
        self.candidate_review_enabled=False
        self.candidate_review_rows=[]
        self.deterministic_frame_review=None
        self.completed_frames={}
        self.resume_investigation=False
        self.frame_observer=None
        self.operation_observations={}
        self._operation_observation_queue=SimpleQueue()
        self._operation_catalogues={}
        self._operation_catalogues_lock=Lock()
        self.source_inputs=None
        self.configuration=manifest.get('config') or {}
        self.operation_configuration=None
        self.endpoints=[dict(e,runtime_args=e['runtime_args'] if 'runtime_args' in e else standard_runtime_arguments(e)) for e in endpoints]
        self.executable_identity=[dict(path=e['path'],size=Path(e['path']).stat().st_size,
            mtime_ns=Path(e['path']).stat().st_mtime_ns,args=e['runtime_args']) for e in self.endpoints]
        self.rows={};self.targets=[];self.candidates={};self.reviews={};self.delivered=set()
        self.facts_path=Path(facts_path)
        self.input_sha256=digest(facts_path)
        for line in self.facts_path.open(encoding='utf8'):
            row=json.loads(line)
            if not row.get('observation_id'):continue
            if (self.frame_detection_mode == 'frame_duration' and row.get('record_kind') == 'frame'
                    and row.get('metric_kind') == 'jank' and row.get('scope')):
                row['scope'].setdefault('detector', self.frame_detection_mode)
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
        from .workbench_frame_handoff import _frame_domain, index_saved_frames, saved_frame_references
        # Progress and published frames do not carry the interval cache key.
        # Reuse the frozen input hash to fence off legacy AOSP-coded guest reports.
        self.guest_frame_input = self.input_sha256 if any(
            _frame_domain(row,self.sources.get(row.get('source_id'),{})) == 'guest'
            for row in self.rows.values()) else None
        self.saved_operation_references={}
        for identity in self.targets:
            row=self.rows[identity]
            if row.get('metric_kind')!='jank' or not operation.get('has_baseline',True):
                continue
            self.saved_operation_references[identity]=saved_frame_references(
                row,self.rows.get(self.candidates.get(identity)),self.sources)
        if not operation.get('has_baseline',True):
            self.reviews={identity:dict(target_observation_id=identity,decision='target_only',
                candidate_observation_id='',reason='单版本任务，不适用基线匹配。') for identity in self.targets}
        self.frame_aliases={}
        for row in self.rows.values():
            key=tuple(row.get(k) for k in ('source_id','side','thread_id','start_ns','end_ns'))
            self.frame_aliases.setdefault(key,[]).append(row['observation_id'])
        self.workbench_saved_frames = index_saved_frames(self.rows.values())

    @property
    def ready(self):return all(identity in self.reviews for identity in self.targets)

    @property
    def dispatch_targets(self):
        if self.frame_decisions is not None:
            return self.frame_decisions['selected']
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

    def preanalysis_root_groups(self,identity):
        from .summary_statistics import root_group_ref
        return list(dict.fromkeys(root_group_ref(cause) for cause in self.rows[identity].get('conclusions') or ()))

    def record(self,identity,status,**extra):
        review=self.reviews.get(identity)
        base=(review or {}).get('candidate_observation_id')
        baselines=(review or {}).get('candidate_observation_ids') or ([base] if base else [])
        value=dict(comparison_id=stable_id('frame-request',(self.operation['operation_id'],identity,review)),
            operation_id=self.operation['operation_id'],target_observation_id=identity,
            target_frame=self.frame(identity),baseline_frames=[self.frame(candidate) for candidate in baselines],
            matching_review=review,status=status,method='standard_request',answer_markdown='')
        if self.frame_decisions and (choice:=self.frame_decisions['decisions'].get(identity)):
            value['frame_decision']={k:choice[k] for k in ('action','reason','reasons','exploration','check') if k in choice}
        if groups:=self.preanalysis_root_groups(identity):
            value['preanalysis_root_groups']=groups
        value.update(extra);return value

    def _interval_record(self,group,status,**extra):
        return dict(investigation_id=group['id'],investigation_target_ids=group['target_ids'],
            **(dict(frame_decision=group['frame_decision']) if 'frame_decision' in group else {}),
            **({'guest_frame_input':self.guest_frame_input} if self.guest_frame_input else {}),
            status=status,context_basis=group['basis'],windows=group['windows'],answer_markdown='',**extra)

    def _frame_interval_result(self,identity,result):
        # Keep the saved matching review separate from the investigation result.
        fields={key:value for key,value in result.items() if key not in
            ('status','comparison_id','target_observation_id','target_frame','baseline_frames','matching_review','method',
             'cache_identity','operation_observation','operation_observation_id','frame_selections')}
        if selection:=(result.get('frame_selections') or {}).get(identity):
            fields['codrax_frame_selection']=selection
        return self.record(identity,result['status'],**fields)

    def _interval_inputs(self):
        from .summary_trace_intervals import IntervalInputs
        return IntervalInputs(self.rows,self.sources,self.reviews,self.operation,self.operation_scopes,
            frame_decisions=self.frame_decisions,
            operation_catalogue=self.operation_configuration is not None,
            admitted_ranges=getattr(self,'admitted_ranges',None),
            admitted_stages=getattr(self,'admitted_stages',None),
            operation_search=getattr(self,'operation_search',None),
            operation_reference_search=getattr(self,'operation_reference_search',None),
            focused_native_pairs=getattr(self,'focused_native_pairs',frozenset()))

    def investigate_frame(self,identity,deadline,cancelled):
        """Compatibility entry for a caller explicitly investigating one frame."""
        from .summary_trace_intervals import plan_interval_groups
        groups,errors=plan_interval_groups(self._interval_inputs(),[identity])
        if identity in errors:return self.record(identity,'failed',**errors[identity])
        return self._frame_interval_result(identity,self.investigate_group(groups[0],deadline,cancelled))

    def _interval_materials(self,group):
        from perfsage.stage_cache_vnext import _native_path
        targets=group['target_ids'];windows=group['windows']
        request_mode='trace_difference' if len(windows)>1 else 'single_trace_interval'
        guide=Path(__file__).with_name('guides')/('trace-difference-request.md' if len(windows)>1 else 'single-trace-interval-request.md')
        prompt=guide.read_text('utf8');prompt_sha256=digest(guide)
        request_context=sha256(_interval_prompt(group,prompt,self.operation).encode('utf8')).hexdigest()
        if os.environ.get('CODRAX_OMIT_TRACE_ATTACHMENT_PREVIEW') == '1':
            request_context += '-local-preview-1'
        identity=stable_id('trace-request',(group['id'],FRAME_PROMPT_VERSION,request_mode,prompt_sha256,request_context))
        root=Path(_native_path(self.directory/'intervals'))
        directory=root/identity
        if not directory.is_dir():
            labels=[]
            for window in windows:
                source=self.sources[window['source_id']]
                name=source.get('capture_name') or source.get('trace_name') or source.get('path') or window['source_id']
                filename=PureWindowsPath(name).name
                label=re.sub(r'[<>:"/\\|?*\x00-\x1f]+','_',filename).strip('. ')
                # Preserve timestamps and sequence numbers at the end of long capture names.
                encoded=label.encode('utf8')
                if len(encoded)>84:
                    label=encoded[:40].decode('utf8','ignore')+'…'+encoded[-40:].decode('utf8','ignore')
                labels.append(window['side']+'-'+label)
            directory=root/'-'.join(['trace-request',*labels,identity.rsplit('-',1)[1]])
            if not directory.is_dir():
                frames=[self.frame(key) for key in group['frame_ids']]
                labels=[]
                for window in windows:
                    numbers=[str(frame['vsync_id']) if frame['vsync_id'] is not None else '未记录'
                             for frame in frames if frame['source_id']==window['source_id'] and frame['side']==window['side']]
                    label='、'.join(dict.fromkeys(numbers)) or '未记录'
                    label=re.sub(r'[<>:"/\\|?*\x00-\x1f]+','_',label)
                    side='目标' if window['side']=='target' else '基线'
                    labels.append(side+'VSync-'+label)
                directory=root/'-'.join(['trace-request',*labels,identity.rsplit('-',1)[1]])
        attachment_source_ids=[window['source_id'] for window in windows]
        source_ids=list(dict.fromkeys(attachment_source_ids+[window['source_id'] for window in group.get('operation_windows',[])]))
        cache_identity=dict(facts=self.input_sha256,jank_frame_period_ms=self.jank_frame_period_ms,reviews=[self.reviews[i] for i in targets],
            group=group,prompt_version=FRAME_PROMPT_VERSION,request_mode=request_mode,prompt_sha256=prompt_sha256,
            sources=[{k:self.sources[i].get(k) for k in
                ('source_id','path','sha256','file_identity','size_bytes','plan_identity','acquisition_identity')} for i in source_ids],
            executables=self.executable_identity, request_context=request_context)
        if self.frame_detection_mode == 'frame_duration':
            cache_identity['frame_detection_mode'] = self.frame_detection_mode
        if self.operation_configuration is not None:
            cache_identity['operation_evidence']=OPERATION_EVIDENCE_VERSION
        return directory,request_mode,prompt,prompt_sha256,attachment_source_ids,source_ids,cache_identity

    def investigate_group(self,group,deadline,cancelled,*,materials=None,batches=None):
        from .agent_report import CodraxStalledError,CodraxRateLimited,invoke_report
        tick=monotonic();local_deadline=float('inf') if deadline is None else deadline
        def check():
            check_cancelled(cancelled)
            if monotonic()>=local_deadline:raise TimeoutError('interval investigation deadline exhausted, including queue/preparation')
            return False
        ids=group['frame_ids'];targets=group['target_ids'];windows=group['windows']
        selection_targets=[self.frame(identity) for identity in targets]
        directory,request_mode,prompt,prompt_sha256,attachment_source_ids,source_ids,cache_identity=(
            materials or self._interval_materials(group))
        directory.mkdir(parents=True,exist_ok=True)
        marker=directory/'completed.json'
        if marker.is_file():
            old=json.loads(marker.read_text('utf8'))
            if old.get('cache_identity')==cache_identity and old.get('status')=='succeeded' and _workbench_conclusion_available(old):
                report=old.get('report') or {}
                if not all(digest(report[k+'_path'])==report[k+'_sha256'] for k in ('html','markdown') if report.get(k+'_path')):
                    raise ValueError('cached interval report content changed')
                if old.get('operation_observation'):
                    self._operation_observation_queue.put((old['operation_observation_id'],old['operation_observation']))
                if 'frame_selections' not in old and (path:=old.get('investigation_json_path') or report.get('html_path') or report.get('markdown_path')):
                    from .summary_investigation_json import read_frame_selections
                    old['frame_selections']=read_frame_selections(Path(path).parent,old['clips'],selection_targets)
                return old
        operation_observation=None
        attempts=[]
        scratch=None
        try:
            check()
            clips=[]
            prepared={}
            for side,(future,index,path) in (batches or {}).items():
                receipt=future.result()[index]
                if isinstance(receipt,Exception):raise receipt
                prepared[side]=(path,receipt)
            operation_windows=group.get('operation_windows',[])
            needed=list(dict.fromkeys([window['source_id'] for window in windows if window['side'] not in prepared]+
                [window['source_id'] for window in operation_windows]))
            borrowed=self.source_inputs.borrow(needed,check) if needed and self.source_inputs is not None else nullcontext(self.sources)
            with borrowed as actual_sources:
                sources={sid:dict(actual_sources[sid]) for sid in needed}
                for source in sources.values():
                    if source.get('format') in (None,'unverified_trace'):source['format']=detect(source['path'],max_bytes=1024*1024)
                for window in windows:
                    check()
                    if window['side'] in prepared:
                        path,exported=prepared[window['side']]
                    else:
                        path=directory/(window['side']+'.ftrace')
                        admission=getattr(self.source_inputs,'compute_admission',None)
                        options=dict(compute_admission=admission) if admission is not None else {}
                        exported=export_window(sources[window['source_id']],path,window['export_start_ns'],window['export_end_ns'],
                            cancelled=check,**options)
                    original=self.sources[window['source_id']]
                    clips.append(dict(window,path=str(path.resolve()),export_receipt=exported,
                        trace_name=original.get('trace_name') or Path(original.get('path') or window['source_id']).name))
                observations=[]
                comparable_stage=group.get('comparable_stage',False)
                operation_clips=[]
                for window in operation_windows:
                    source=sources[window['source_id']]
                    attachment=next((clip for clip in clips if clip['source_id']==window['source_id']
                        and clip['export_start_ns']<=window['export_start_ns']
                        and clip['export_end_ns']>=window['export_end_ns']),None)
                    operation_clips.append(dict(window,path=attachment['path'] if attachment else source['path'],
                        format='text_ftrace' if attachment else source['format'],
                        export_receipt=attachment['export_receipt'] if attachment else {},
                        trace_name=self.sources[window['source_id']].get('trace_name') or Path(source['path']).name))
                segments=group.get('operation_timing_segment')
                if comparable_stage and segments:
                    if all(clip['start_ns']<=start<end<=clip['end_ns']
                            for clip,(start,end) in zip(operation_clips,segments)):
                        shortest=min(end-start for start,end in segments)
                        bins=max(1,min(80,shortest//50_000_000))
                        for clip,(start,end) in zip(operation_clips,segments):
                            clip['timing_segment']=dict(start_ns=start,end_ns=end,bins=bins)
                operation_context=''
                if operation_clips:
                    key=stable_id('operation-clip-catalogue',operation_clips)
                    with self._operation_catalogues_lock:
                        lock,cached=self._operation_catalogues.setdefault(key,(Lock(),{}))
                    with lock:
                        check()
                        if cached:
                            operation_context=cached['markdown']
                            observations=cached['observations']
                        else:
                            operation_context=_operation_clip_markdown(operation_clips,sources,
                                self.operation_configuration,check,observations,self.source_inputs)
                            if len(observations)==len(operation_clips):
                                cached.update(markdown=operation_context,observations=observations)
            if observations:
                operation_observation=dict(sides=observations,comparable_stage=comparable_stage)
                operation_observation_id=group['operation_observation_id']
                self._operation_observation_queue.put((operation_observation_id,operation_observation))
            preanalysis_rows=[]
            for item in ids:
                value=dict(self.rows[item])
                for field in ('agent_investigation','agent_candidates','baseline','comparison','matching_review','baseline_operation_alignment'):
                    value.pop(field,None)
                # Pair deltas remain reference material only for a retained
                # saved pair; the interval request does not invent new pairs.
                if item in self.reviews and (self.reviews[item]['decision']!='retain' or
                        (self.frame_decisions is not None and not group['confirmed_pair'])):
                    for field in ('difference_results','difference_investigation'):value.pop(field,None)
                preanalysis_rows.append(value)
            readable=directory/'preanalysis.md'
            preanalysis_text=_native_preanalysis_markdown(preanalysis_rows,self.sources)
            if self.frame_decisions is None:
                preanalysis_text+=_matching_reference_markdown(self,group)+_startup_evidence_markdown(self.operation,attachment_source_ids)
            if source_ids==attachment_source_ids:preanalysis_text+=operation_context
            atomic_text(readable,preanalysis_text)
            preanalysis=dict(path=str(readable.resolve()),sha256=digest(readable),source_facts_sha256=self.input_sha256,
                observation_ids=ids,content='saved native measurements, root results and frame correspondence reference')
            dispatch_rows=preanalysis_rows
            if len(targets)==1 and len(preanalysis_rows)==1 and len(clips)==2:
                population=getattr(self,'report_population',None) or self
                original=population.rows[targets[0]]
                match=original.get('comparison') or {}
                ref=original.get('baseline') or {}
                if (match.get('reference_only') and match.get('reference_scope')!='cross_execution'
                        and ref.get('source_id')==clips[1]['source_id']):
                    reference=population.rows.get(ref.get('observation_id'),ref)
                    dispatch_rows=[*preanalysis_rows,reference]
            frame_scope=_interval_frame_scope(group,clips,preanalysis_rows)
            question=_interval_question(self,group,clips,prompt,dispatch_rows,frame_scope=frame_scope)
            packet=dict(analysis_task='trace_difference_analysis' if len(windows)>1 else 'single_trace_interval_analysis',
                request_mode=request_mode,prompt_version=FRAME_PROMPT_VERSION,prompt_sha256=prompt_sha256,
                operation=self.operation,frame=targets[0],frames=targets,investigation_id=group['id'],
                clips=clips,preanalysis=preanalysis,question=question,frame_scope=frame_scope)
            from .workbench_frame_handoff import prepare_handoff, saved_baseline_candidates
            handoff = None
            if len(targets) == 1:
                references = self.saved_operation_references.get(targets[0], ()) if self.frame_decisions is None else ()
                handoff = prepare_handoff(group['id'], clips, self.sources, dispatch_rows,
                    period_ms=self.jank_frame_period_ms, business_steps=getattr(self, 'workbench_business_steps', None),
                    alternatives=saved_baseline_candidates(references, self.workbench_saved_frames))
            if handoff:
                from .workbench_frame_handoff import attach_supply_context
                inputs = self.source_inputs
                borrowed = inputs.borrow(attachment_source_ids, check) if inputs else nullcontext(self.sources)
                with borrowed as full_sources:
                    attach_supply_context(handoff, full_sources, self.configuration,
                        inputs.execute if inputs else native_unit.execute, check)
                handoff['request'] = _interval_prompt(group,prompt,self.operation)
                if 'baseline' in handoff and 'frame' not in handoff['baseline']:
                    for ref in dispatch_rows[1:]:
                        number=(ref.get('frame_metrics') or {}).get('vsync_id',ref.get('vsync_id'))
                        if ref['source_id']==handoff['baseline']['source_id'] and number is not None:
                            handoff['request']+=f'\n预分析基线参考帧 VSync {number}（线程 {ref["thread_id"]}），仅供定位，请在基线搜索窗口内核验。'
                handoff_path = directory / 'workbench-frame.json'
                atomic_json(handoff_path, handoff, ensure_ascii=False, allow_nan=False)
                packet['workbench_frame'] = dict(path=str(handoff_path), sha256=digest(handoff_path))
                packet['frame_scope'] = dict(current=handoff['target']['frame'])
                packet['question'] = handoff['request']
            def arguments(endpoint,packet,html,md,request):
                args=list(endpoint.get('runtime_args') or [])
                if handoff:
                    args+=['--workbench-frame',str(handoff_path)]
                else:
                    args+=['--request',question]
                    if len(clips)==1:args+=['--htrace',clips[0]['path']]
                if not any(arg=='--cache-dir' or arg.startswith('--cache-dir=') for arg in args):
                    args+=['--cache-dir',str(html.parent/'cache')]
                args+=['--report-html',str(html),'--report-md',str(md),
                       '--root-causes-out',str(html.parent/'root-causes.json')]
                # Keep the full request when it exceeds the Windows CLI limit.
                if not handoff and len(subprocess.list2cmdline([endpoint['path'],*args]).encode('utf-16-le'))>=32767*2:
                    detail=html.parent/'frame-request.md'
                    atomic_text(detail,question)
                    request_index=args.index('--request')+1
                    args[request_index]=_interval_question(self,group,clips,prompt,preanalysis_rows,
                        frame_scope=frame_scope,detail_path=detail.resolve())
                    if len(subprocess.list2cmdline([endpoint['path'],*args]).encode('utf-16-le'))>=32767*2:
                        args[request_index]='\n'.join([_interval_prompt(group,prompt,self.operation),*[
                            ('目标' if c['side']=='target' else '基线')+' Trace 裁片：'+c['path'] for c in clips],
                            '先读取完整请求，按其中每帧的搜索窗和调查动作执行：'+str(detail.resolve())])
                return args
            check()
            result=None
            partial_output=None
            endpoints=self.endpoints
            for number in (1,2):
                check();attempt=directory/('attempt-%d'%number);attempt.mkdir(exist_ok=True)
                scratch=attempt/'.codrax'
                if scratch.exists() or scratch.is_symlink():scratch=None
                json_path=attempt/'root-causes.json';json_path.unlink(missing_ok=True)
                command_timing={};failure=None
                endpoint=None
                timed_out=stalled=False
                try:
                    with endpoint_pool_slot(endpoints,SUMMARY_ENDPOINT_CONCURRENCY,check,deep=True) as endpoint:
                        if self.frame_budget and self.frame_budget.reason:
                            if not attempts:return dict(status='not_investigated',reason=self.frame_budget.reason)
                            raise CodraxRateLimited('模型连续限流，未追加重试')
                        report=invoke_report(endpoint,attempt,packet,None if local_deadline==float('inf') else local_deadline-monotonic(),cancelled,
                            argument_builder=arguments,task_name='Trace interval standard request attempt %d'%number,preserve_original=True,
                            endpoint_concurrency=SUMMARY_ENDPOINT_CONCURRENCY,endpoint_admitted=True,command_timing=command_timing,
                            watch_progress=True,**({'frame_budget':self.frame_budget} if self.frame_budget else {}))
                except native_unit.NativeUnitCancelled:raise
                except Exception as error:
                    timed_out=isinstance(error,(TimeoutError,subprocess.TimeoutExpired))
                    stalled=isinstance(error,CodraxStalledError)
                    failure=dict(error_type=type(error).__name__,error=str(error));report=None
                output=_saved_interval_output(attempt,clips,report,frame_scope=packet['frame_scope'],
                    selection_targets=() if handoff else selection_targets,handoff=handoff,observation_id=targets[0])
                structured=output['investigation_json'] if output else {}
                binding_error=output.get('frame_binding_error') if output else None
                attempts.append(dict(attempt=number,endpoint_id=endpoint['id'] if endpoint else None,
                    elapsed_seconds=command_timing.get('elapsed_seconds',0.0),
                    output_available=bool(output and (output['answer_markdown'] or output['report'].get('html_path'))),
                    structured_output_available=bool(structured.get('roots') or structured.get('comparisons') or structured.get('lock_work')),failure=failure))
                if binding_error:
                    attempts[-1]['frame_binding_error']=binding_error
                atomic_json(directory/'attempts.json',attempts,ensure_ascii=False)
                if output and not stalled and _workbench_conclusion_available(output):
                    degraded = (binding_error or structured.get('frame_evidence_gaps')
                                or structured.get('rejected_roots') or structured.get('rejected_comparisons'))
                    result=self._interval_record(group,'partial' if degraded else 'succeeded',attempts=attempts,clips=clips)
                    result.update(output)
                    break
                if output:
                    partial_output=output
                if number == 1 and handoff and failure and 'unknown flag: --workbench-frame' in failure['error']:
                    # Older executables accept the legacy request on the normal retry.
                    handoff = None
                    packet.pop('workbench_frame')
                    packet.update(frame_scope=frame_scope, question=question)
                if timed_out:
                    if endpoint is not None:
                        key=endpoint_key(endpoint)
                        endpoints=[candidate for candidate in endpoints if endpoint_key(candidate)!=key]
                    if number==1 and endpoint is not None and endpoints and monotonic()<local_deadline:
                        continue
                    result=self._interval_record(group,'timed_out',error_type=failure['error_type'],
                        error=failure['error'],attempts=attempts,clips=clips)
                    break
                if failure and (endpoint is None or failure['error_type'] in ('FileNotFoundError','PermissionError','CodraxRateLimited')):
                    result=self._interval_record(group,'failed',error_type=failure['error_type'],
                        error=failure['error'],attempts=attempts,clips=clips)
                    break
            if result is None:
                result=self._interval_record(group,'failed',error='分析失败：Codrax首次调用及一次重试均未输出有效结论。',attempts=attempts,clips=clips)
            if partial_output and result['status'] in ('failed','timed_out'):
                result.update(partial_output)
        except native_unit.NativeUnitCancelled:raise
        except Exception as error:
            result=self._interval_record(group,'timed_out' if isinstance(error,TimeoutError) else 'failed',
                error_type=type(error).__name__,error=str(error),attempts=attempts)
        result.update(cache_identity=cache_identity,elapsed_seconds=sum(item['elapsed_seconds'] for item in attempts),
            interval_wall_seconds=monotonic()-tick,request_mode=request_mode,
            prompt_version=FRAME_PROMPT_VERSION,prompt_sha256=prompt_sha256)
        if operation_observation:result.update(operation_observation=operation_observation,operation_observation_id=operation_observation_id)
        atomic_json(marker,result,ensure_ascii=False)
        if result['status']=='succeeded' and scratch is not None:
            _release_invocation_cache(scratch)
        return result

    def _submit_clip_batches(self,pool,groups,deadline,cancelled):
        def check():
            check_cancelled(cancelled)
            if deadline is not None and monotonic()>=deadline:
                raise TimeoutError('interval investigation deadline exhausted, including queue/preparation')
            return False

        def export(sid,windows):
            check()
            borrowed=self.source_inputs.borrow([sid],check) if self.source_inputs is not None else nullcontext(self.sources)
            with borrowed as sources:
                source=dict(sources[sid])
                if source.get('format') in (None,'unverified_trace'):
                    source['format']=detect(source['path'],max_bytes=1024*1024)
                return export_windows(source,windows,cancelled=check,
                    compute_admission=getattr(self.source_inputs,'compute_admission',None))

        by_source=defaultdict(list);source_keys={};materials={}
        for group in groups:
            check_cancelled(cancelled)
            try:
                item=self._interval_materials(group)
                directory,*_,cache_identity=item
                marker=directory/'completed.json'
                if marker.is_file():
                    saved=json.loads(marker.read_text('utf8'))
                    if saved.get('status')=='succeeded' and saved.get('cache_identity')==cache_identity and _workbench_conclusion_available(saved):
                        continue
            except (OSError,ValueError):
                # Keep malformed saved requests isolated in their normal worker.
                continue
            materials[group['id']]=item
            for window in group['windows']:
                sid=window['source_id']
                if sid not in source_keys:
                    source=self.sources[sid]
                    physical=source.get('acquisition_ref') or source.get('acquired_ref')
                    if source.get('path'):
                        path=Path(source['path']).resolve()
                        try:stat=path.stat()
                        except OSError:physical=physical or path
                        else:physical=(stat.st_dev,stat.st_ino) if stat.st_ino else path
                    snapshot=source.get('local_copy_identity') or source.get('file_identity')
                    source_keys[sid]=(physical or sid,source.get('format'),source.get('sha256'),
                        source.get('status'),source.get('size_bytes'),json.dumps(snapshot,sort_keys=True))
                side=window['side']
                by_source[source_keys[sid]].append((sid,group['id'],side,
                    (directory/(side+'.ftrace'),window['export_start_ns'],window['export_end_ns'])))

        batches=defaultdict(dict)
        for entries in by_source.values():
            if len(entries)<2:continue
            unique={}
            for _,_,side,(path,start,end) in entries:
                if (side,start,end) not in unique:
                    unique[side,start,end]=(len(unique),path)
            future=pool.submit(export,entries[0][0],[
                (path,start,end) for (_,start,end),(_,path) in unique.items()])
            for _,identity,side,(_,start,end) in entries:
                index,path=unique[side,start,end]
                batches[identity][side]=(future,index,path)
        return materials,batches

    def partition_group_requests(self,groups,targets):
        """Partition already planned requests without exporting or reading Trace data."""
        waiting=defaultdict(list)
        if not self.group_checks or self.operation.get('has_baseline',True):
            return groups,waiting
        admitted=set(targets)
        ready=[]
        for group in groups:
            identity,=group['target_ids']
            pair=self.group_checks.get(identity)
            if (pair and identity not in self.representative_targets and pair[0]['seed'] in admitted
                    and group['basis'] not in ('operation_reference','original_traces')
                    and len(group['windows'])==1):
                waiting[pair[0]['seed']].append(group)
            else:
                ready.append(group)
        return ready,waiting

    def run(self,deadline,cancelled,*,targets=None):
        from .summary_trace_intervals import plan_interval_groups
        if not self.ready:raise ValueError('all frame matching reviews must finish before Codrax dispatch')
        targets=list(dict.fromkeys(self.dispatch_targets if targets is None else targets))
        remaining=[i for i in targets if i not in self.completed_frames]
        if not targets:return []
        if remaining and not self.endpoints and not self.group_checks:
            if self.candidate_review_enabled and not self.resume_investigation:return []
            raise ValueError('no configured Codrax executables')
        groups,errors=plan_interval_groups(self._interval_inputs(),remaining)
        # Prioritize whole admitted requests only. Keep matching, clip boundaries,
        # already completed receipts and the original report order intact.
        if self.representative_targets:
            groups.sort(key=lambda group:self.representative_targets.isdisjoint(group['target_ids']))
        investigation_count=len({frame['investigation_id'] for frame in self.completed_frames.values()
                                 if frame.get('investigation_id')})
        results={identity:self.completed_frames[identity] for identity in targets if identity in self.completed_frames}
        results.update({identity:self.record(identity,'failed',**error) for identity,error in errors.items()})
        next_refresh=0.0
        refresh_pending=False
        verified_count=0
        deferred=0
        def publish(*,force=False):
            nonlocal next_refresh,refresh_pending
            progress=dict(completed=len(results)-deferred,total=len(targets),
                investigation_count=investigation_count,scope='aligned_trace_intervals')
            if deferred:progress['deferred']=deferred
            if verified_count:progress['native_group_checks']=verified_count
            try:
                # Interval receipts commit before their futures resolve.
                if force:atomic_json(self.directory/'frame-progress.json',progress,ensure_ascii=False)
                if self.frame_observer is not None:
                    refresh_pending=True
                    if force or monotonic()>=next_refresh:
                        next_refresh=monotonic()+5
                        self.frame_observer([results[i] for i in targets if i in results])
                        refresh_pending=False
            except native_unit.NativeUnitCancelled:raise
            except Exception:
                check_cancelled(cancelled)
                import logging
                logging.getLogger(__name__).exception('stage=interval_summary_refresh status=deferred; investigations continue')
        # Hold only eligible members of a locally admitted seed. Other requests
        # can run immediately, including counterexamples and missing evidence.
        groups,waiting=self.partition_group_requests(groups,targets)

        def release(seed):
            nonlocal verified_count
            from .frame_problem_index import group_measurement_text, verified_seed
            held=waiting.pop(seed)
            check,_=self.group_checks[held[0]['target_ids'][0]]
            target=self.frame(seed)
            receipt=verified_seed(results[seed],check,target,self.sources[target['source_id']])
            if not receipt:return held
            for group in held:
                check_cancelled(cancelled)
                identity,=group['target_ids']
                _,member=self.group_checks[identity]
                proof=dict(group_id=check['group_id'],rule=check['rule'],seed=seed,receipt_id=receipt,
                           measurement_field=member.get('measurement_field'),
                           measured_ns=member['measured_ns'],threshold_ns=check['threshold_ns'])
                if uncovered:=member.get('uncovered_exclusive_running_ns'):
                    proof['uncovered_exclusive_running_ns']=uncovered
                answer=(f"工作台逐帧核验：本帧 {check['function']} 在相同调用路径上的{group_measurement_text(proof)}，"
                        f"达到代表帧的 {check['threshold_ns']/1e6:.3f} ms 阈值。"
                        "本帧未单独调用 Agent，尚未确认共同修复点。")
                results[identity]=self.record(identity,'succeeded',method='native_group_check',
                    group_check=proof,answer_markdown=answer)
                verified_count+=1
            return []

        for seed in list(waiting):
            if seed in results:groups.extend(release(seed))
        if results:publish(force=not groups)
        if not groups:return [results[i] for i in targets]
        if not self.endpoints:raise ValueError('no configured Codrax executables')
        with ThreadPoolExecutor(max_workers=len(self.endpoints)*SUMMARY_ENDPOINT_CONCURRENCY) as pool:
            pending={}
            def dispatch(group,**kwargs):
                check_cancelled(cancelled)
                if self.frame_budget and (reason:=self.frame_budget.reason):
                    return dict(status='not_investigated',reason=reason)
                return self.investigate_group(group,deadline,cancelled,**kwargs)
            def submit(batch):
                nonlocal investigation_count
                check_cancelled(cancelled)
                materials,batches=({}, {}) if self.frame_budget and self.frame_budget.reason else (
                    self._submit_clip_batches(pool,batch,deadline,cancelled))
                investigation_count+=len(batch)
                for group in batch:
                    key=group['id']
                    kwargs=dict(materials=materials[key],batches=batches[key]) if key in batches else {}
                    pending[pool.submit(dispatch,group,**kwargs)]=group
            submit(groups)
            while pending:
                check_cancelled(cancelled)
                done,_=wait(pending,timeout=.25,return_when=FIRST_COMPLETED)
                new_observations={}
                while True:
                    try:identity,observation=self._operation_observation_queue.get_nowait()
                    except Empty:break
                    if identity not in self.operation_observations:new_observations[identity]=observation
                self.operation_observations.update(new_observations)
                if not done:
                    if self.frame_observer is not None and new_observations and _operation_sequence_summary(
                            new_observations,self.operation.get('has_baseline',True))[0]:
                        publish()
                    elif refresh_pending and monotonic()>=next_refresh:
                        publish()
                    continue
                fallback=[]
                for future in done:
                    group=pending.pop(future)
                    try:result=future.result()
                    except native_unit.NativeUnitCancelled:raise
                    except Exception as error:result=self._interval_record(group,'failed',error_type=type(error).__name__,error=str(error))
                    identity,=group['target_ids']
                    if self.frame_budget and result['status']=='not_investigated':
                        investigation_count-=1
                        deferred+=1
                    results[identity]=self._frame_interval_result(identity,result)
                    if identity in waiting:fallback.extend(release(identity))
                if fallback:submit(fallback)
                publish(force=not pending)
        return [results[i] for i in targets]

    def restore_frame_reports(self,published,*,cancelled):
        """Restore saved investigation outputs before dispatch or Trace acquisition."""
        progress=self.directory/'frame-progress.json'
        checked={}
        targets=set(self.dispatch_targets)
        focused_pairs=getattr(self,'focused_native_pairs',())
        reference_windows=getattr(self,'operation_reference_search',{})
        if self.frame_decisions is not None:
            from .summary_trace_intervals import plan_interval_groups
            groups,_=plan_interval_groups(self._interval_inputs(),self.dispatch_targets)
            expected_groups={g['target_ids'][0]:g for g in groups}
        def matches_planned_windows(identity,result):
            if result.get('guest_frame_input') != self.guest_frame_input:
                return False
            if self.frame_decisions is not None:
                group=expected_groups.get(identity)
                return (group is not None and result.get('investigation_id')==group['id']
                        and result.get('frame_decision')==group['frame_decision']
                        and result.get('windows')==group['windows'])
            expected=reference_windows.get(identity)
            if identity in focused_pairs:
                review=result.get('matching_review')
                current=self.reviews[identity]
                if review and (review['decision']!=current['decision']
                               or (review.get('candidate_observation_id') or '')!=(current.get('candidate_observation_id') or '')):
                    return False
                expected=self.operation_search[identity]
            elif expected is not None and result.get('context_basis')!='operation_reference':
                return False
            if expected is None:return True
            windows={window['source_id']:(window['start_ns'],window['end_ns']) for window in result.get('windows',())}
            return windows=={sid:tuple(bounds) for sid,bounds in expected.items()}
        def available(frame):
            version = frame.get('prompt_version')
            if version is not None and version != FRAME_PROMPT_VERSION:
                return False
            windows = ((frame.get('investigation_json') or {}).get('workbench_frame') or {}).get('windows') or {}
            if any((window or {}).get('rule') in RETIRED_JANK_WINDOWS for window in windows.values()):
                return False
            if version is None:
                ids = frame.get('investigation_target_ids') or [frame.get('target_observation_id')]
                if any((self.rows.get(i, {}).get('scope') or {}).get('analysis_window_basis')
                       in (JANK_MARKER_WINDOW, *RETIRED_JANK_WINDOWS) for i in ids):
                    return False
            if not _workbench_conclusion_available(frame):return False
            saved=frame.get('report') or {};expected=saved.get('html_sha256')
            if saved.get('html_path') and expected:
                path=Path(saved['html_path']);key=(path,expected)
                if key not in checked:
                    try:checked[key]=path.stat().st_size>0 and digest(path)==expected
                    except OSError:checked[key]=False
                if checked[key]:return True
            for name in (frame.get('investigation_json_path'),saved.get('markdown_path')):
                if name and Path(name).is_file() and Path(name).stat().st_size:return True
            receipt=frame.get('investigation_json') or {}
            return bool(receipt.get('roots') or receipt.get('comparisons') or receipt.get('lock_work') or
                receipt.get('workbench_frame'))
        candidates=[[published[i] for i in self.dispatch_targets if i in published]]
        if progress.is_file():candidates.append(json.loads(progress.read_text('utf8')).get('frames',()))
        for frame in (frame for batch in candidates for frame in batch):
            check_cancelled(cancelled)
            identity=frame['target_observation_id']
            members=frame.get('investigation_target_ids')
            if (identity in targets and identity not in self.completed_frames
                    and (not members or members==[identity])
                    and matches_planned_windows(identity,frame) and available(frame)):
                if 'preanalysis_root_groups' not in frame and (groups:=self.preanalysis_root_groups(identity)):
                    frame=dict(frame,preanalysis_root_groups=groups)
                self.completed_frames[identity]=frame
        # The interval receipt commits before the frame progress snapshot.
        for marker in (self.directory/'intervals').glob('*/completed.json'):
            if targets<=self.completed_frames.keys():break
            check_cancelled(cancelled)
            saved=json.loads(marker.read_text('utf8'))
            members=saved.get('investigation_target_ids') or ()
            if len(members)!=1:continue
            identity,=members
            if (identity in targets and identity not in self.completed_frames
                    and matches_planned_windows(identity,saved) and available(saved)):
                self.completed_frames[identity]=self._frame_interval_result(identity,saved)

        # A stopped caller may leave the agent's output before it commits either receipt.
        if targets<=self.completed_frames.keys():return
        from itertools import chain
        from .summary_trace_intervals import plan_interval_groups
        requests=sorted((self.directory/'intervals').glob('*/attempt-*/request.json'),reverse=True)
        if self.directory.name.startswith('operation-summary-'):
            # Operation summary paths also encode the model and presentation policy.
            def previous_requests():
                size=self.facts_path.stat().st_size
                for directory in self.directory.parent.glob('operation-summary-*'):
                    check_cancelled(cancelled)
                    if directory==self.directory:continue
                    facts=directory/'input.jsonl'
                    if facts.is_file() and facts.stat().st_size==size and digest(facts)==self.input_sha256:
                        yield from sorted((directory/'intervals').glob('*/attempt-*/request.json'),reverse=True)
            requests=chain(requests,previous_requests())
        for request in requests:
            check_cancelled(cancelled)
            packet=json.loads(request.read_text('utf8'))
            if len(packet['frames'])!=1 or packet.get('prompt_version')!=FRAME_PROMPT_VERSION:continue
            identity,=packet['frames']
            if identity not in targets or identity in self.completed_frames:continue
            if ((packet.get('operation') or {}).get('operation_id')!=self.operation['operation_id']
                    or (packet.get('preanalysis') or {}).get('source_facts_sha256')!=self.input_sha256):
                continue
            groups,_=plan_interval_groups(self._interval_inputs(),packet['frames'])
            group=next((g for g in groups if g['id']==packet['investigation_id']),None)
            if group is None:continue
            clips=packet['clips']
            if len(clips)!=len(group['windows']) or any(
                    any(clip.get(key)!=value for key,value in window.items())
                    for clip,window in zip(clips,group['windows'])):
                continue
            frame_scope=packet.get('frame_scope')
            handoff = None
            transport = packet.get('workbench_frame')
            if transport:
                path = request.parent.parent / 'workbench-frame.json'
                if not path.is_file() or digest(path) != transport.get('sha256'):
                    continue
                handoff = json.loads(path.read_text('utf-8'))
                if (handoff.get('investigation_id') != group['id'] or
                        handoff.get('jank_frame_period_ms') != self.jank_frame_period_ms):
                    continue
            elif frame_scope is not None and frame_scope!=_interval_frame_scope(
                    group,clips,[self.rows[i] for i in group['frame_ids']]):
                continue
            output=_saved_interval_output(request.parent,clips,frame_scope=frame_scope,
                selection_targets=() if handoff else [self.frame(identity)],handoff=handoff,observation_id=identity)
            if output is None:continue
            binding_error=output.get('frame_binding_error')
            if handoff and not _workbench_conclusion_available(output):continue
            directory=request.parent.parent
            attempts=directory/'attempts.json'
            structured=output['investigation_json']
            degraded=(binding_error or structured.get('frame_evidence_gaps')
                      or structured.get('rejected_roots') or structured.get('rejected_comparisons'))
            saved=self._interval_record(group,'partial' if degraded else 'succeeded',clips=clips,request_mode=packet['request_mode'],
                prompt_version=packet['prompt_version'],recovered_from=str(request.parent),
                attempts=json.loads(attempts.read_text('utf8')) if attempts.is_file() else [])
            saved.update(output)
            atomic_json(directory/'completed.json',saved,ensure_ascii=False)
            self.completed_frames[identity]=self._frame_interval_result(identity,saved)
            if targets<=self.completed_frames.keys():break


def invoke_framewise_summary(settings,directory,packet,timeout,cancelled,*,task_name,scans,plan):
    from .summary_agent import invoke_summary
    directory=Path(directory);deadline=float('inf') if timeout is None else monotonic()+timeout
    atomic_json(directory/'request.json',{k:v for k,v in packet.items() if k!='operation_resources'},ensure_ascii=False)
    pre=directory/'preanalysis';pre.mkdir(parents=True,exist_ok=True)
    quick_packet=dict(packet,summary_architecture='langchain-codrax-cooperation/1')
    error=None;report=None;receipt={};refined_frame_review=None
    control_rows={}
    def check():
        check_cancelled(cancelled)
        if monotonic()>=deadline:raise TimeoutError('operation summary deadline exceeded')
    try:
        reused=getattr(plan,'reuse_operation',None)
        if plan.resume_investigation or not plan.matching_review_enabled:
            plan.use_native_matching(persist=not plan.resume_investigation)
            focused_pairs=getattr(plan,'focused_native_pairs',())
            receipt=dict(matching_review_status='skipped_native',model_calls=0)
            frozen=plan.deterministic_frame_review
            if frozen is not None:
                control_rows=frozen['control_rows']
                plan.rows.update(control_rows)
                plan.reviews.update((identity,review) for identity,review in frozen['reviews'].items()
                                    if identity not in focused_pairs)
                plan.candidate_review_rows=frozen['rows']
            elif plan.resume_investigation:
                matching=directory/'frame-matching-review.json'
                if matching.is_file():
                    saved=json.loads(matching.read_text('utf8'))
                    if saved['input_sha256']==plan.input_sha256:
                        plan.reviews.update((r['target_observation_id'],r) for r in saved['reviews']
                                            if r['target_observation_id'] in plan.reviews
                                            and r['target_observation_id'] not in focused_pairs)
            if (not plan.resume_investigation and plan.candidate_review_enabled and settings and frozen is None
                    and not getattr(plan,'focused_investigation',False)):
                from .operation_frame_review import review_operation_frames
                before=set(plan.rows)
                plan.candidate_review_rows=review_operation_frames(plan,None,check)
                control_rows={key:row for key,row in plan.rows.items() if key not in before}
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
    # A stage review may have no admitted pair while the wider operation
    # investigation still has a saved reference inside its permitted window.
    for identity,candidate in plan.candidates.items():
        review=plan.reviews.get(identity)
        if (review and (plan.rows[identity].get('comparison') or {}).get('reference_only')
                and not review.get('candidate_observation_id') and not review.get('candidate_observation_ids')):
            plan.reviews[identity]=dict(review,decision='reference_only',candidate_observation_id=candidate)
    matching_complete=plan.ready
    if not matching_complete:plan.finish_unconfirmed('匹配复核未完成；已有基线保留作参考，原本无基线的帧按单帧调查。')
    if plan.decide_frames is not None:
        plan.frame_decisions=plan.decide_frames()
    if plan.resume_investigation:
        plan.restore_frame_reports(plan.published_frames,cancelled=cancelled)
    if plan.report_observer is not None:
        def observe_frames(completed):
            by_id={frame['target_observation_id']:frame for frame in completed}
            frames=[by_id.get(i) or plan.record(i,'pending',error='调查尚未完成。') for i in plan.dispatch_targets]
            projected=assemble_framewise(directory,report or dict(answer={},display_answer={}),receipt,
                                         frames,plan,matching_complete,error,'','',preview=True)
            plan.report_observer(projected)
        plan.frame_observer=observe_frames
    investigation_deadline=float('inf') if timeout is None else monotonic()+timeout
    try:
        frames=plan.run(investigation_deadline,cancelled)
    except native_unit.NativeUnitCancelled:raise
    except Exception as exc:
        frames=[plan.completed_frames.get(i) or plan.record(i,'failed',error='分析失败：'+str(exc)) for i in plan.dispatch_targets]
    if (not plan.resume_investigation and not plan.matching_review_enabled and plan.candidate_review_enabled and settings
            and not getattr(plan,'focused_investigation',False)):
        from .operation_frame_review import review_operation_frames, verified_candidate_signature
        review_plan=copy(plan)
        review_plan.rows=plan.rows.copy()
        review_plan.reviews=plan.reviews.copy()
        try:
            check()
            refined_rows=review_operation_frames(review_plan,settings,check)
            measurements_changed=(verified_candidate_signature(refined_rows) !=
                                  verified_candidate_signature(plan.candidate_review_rows))
            def preferences(rows):
                return {row['observation_id']:row['preferred_candidate'] for row in rows
                        if 'preferred_candidate' in row}

            if measurements_changed or preferences(refined_rows)!=preferences(plan.candidate_review_rows):
                refined_frame_review=dict(rows=refined_rows,reviews=review_plan.reviews,
                    measurements_changed=measurements_changed, control_rows=dict(control_rows, **{
                        key:row for key,row in review_plan.rows.items() if key not in plan.rows}))
        except native_unit.NativeUnitCancelled:raise
        except Exception as exc:
            check_cancelled(cancelled)
            receipt['candidate_refinement_error']=dict(error_type=type(exc).__name__,error=str(exc))
    # The frame renderer owns both documents. A preliminary render here would
    # be overwritten before publication and is never part of the response.
    assembled=assemble_framewise(directory,report or {},receipt,frames,plan,matching_complete,error,'','')
    if refined_frame_review is not None:
        assembled['refined_frame_review']=refined_frame_review
    return assembled


def _saved_operation_duration_ms(plan,execution,side):
    import math
    cases={plan.sources.get(plan.rows[i]['source_id'],{}).get('test_case_name') for i in plan.targets}
    if not cases:
        cases.add(plan.operation.get('test_scene_name'))
    sources=[source for source in plan.sources.values() if source.get('test_case_execution_id')==execution and source.get('side')==side and source.get('test_case_name') in cases]
    durations_us=set()
    # Native findings retain the canonical, clock-aligned operation bounds even
    # when the report manifest no longer carries the input scope catalogue.
    source_ids={source['source_id'] for source in sources if source.get('source_id')}
    for row in plan.rows.values():
        if row.get('source_id') not in source_ids or row.get('side')!=side:continue
        scope=row.get('scope') or {}
        if scope.get('test_case_execution_id') not in (None,execution):continue
        start,end=scope.get('operation_start_us'),scope.get('operation_end_us')
        if type(start) in (int,float) and type(end) in (int,float) and math.isfinite(start) and math.isfinite(end) and end>start:
            durations_us.add(end-start)
    if not durations_us:
        from .local_tools import _source_matches
        decisions=[item for item in (getattr(plan,'report_execution_flow',None) or {}).get('executions',())
                   if item['execution_id']==execution]
        if len(decisions)==1 and (duration:=decisions[0].get('duration_comparison')):
            bounds=decisions[0].get('operation_boundaries',{})
            if not any(boundary.get('basis')=='capture_envelope' for boundary in bounds.values()):
                return duration[side+'_ns']/1e6
        for source in sources:
            for scope in plan.operation_scopes:
                if (scope.get('operation_window_basis')=='capture_envelope' or
                        scope.get('operation_name')!=plan.operation.get('atom_scene_operation') or
                        not _source_matches(scope,source,identity=dict(test_case_name=source.get('test_case_name') or '',
                            test_case_execution_id=str(execution)))):continue
                start,end=scope.get('start_us'),scope.get('end_us')
                if type(start) in (int,float) and type(end) in (int,float) and math.isfinite(start) and math.isfinite(end) and end>start:
                    durations_us.add(end-start)
    if durations_us:
        shortest_us=min(durations_us)
        # Trace fragments have different clock origins. The native projection
        # floors starts and ceils ends to whole microseconds.
        if max(durations_us)-shortest_us<=1:
            return shortest_us/1000
    return None


def case_operation_coverage_notes(coverage, format_id=str):
    if not coverage or not any(row['not_reached_ids'] for row in coverage.values()):
        return []
    shared=coverage['target']['execution_ids']==coverage['baseline']['execution_ids']
    notes=[]
    for side,label in (('target','目标'),('baseline','基线')):
        total=len(coverage[side]['execution_ids'])
        missing=coverage[side]['not_reached_ids']
        if not missing:
            notes.append(f'{label} {total} 次均覆盖该操作。')
            continue
        prefix=(f'该用例共执行 {total} 次，{label} ' if shared and side=='target'
                else f'{label}执行 {total} 次，其中 ')
        ids='、'.join(format_id(identity) for identity in missing)
        note=f'{prefix}{len(missing)} 次（{ids}）未执行到当前操作'
        if reached:=total-len(missing):
            note+=f'，其余 {reached} 次覆盖该操作'
        notes.append(note+'。')
    return notes


def operation_phase_coverage_notes(flow):
    unmatched = {}
    for row in (flow or {}).get('executions', ()):
        observed = (row.get('counts') or {}).get('target', 0)
        comparable = row.get('comparable_counts')
        if comparable is None and observed:
            unmatched[row['execution_id']] = None
    if not unmatched:
        return []
    labels = '、'.join(str(identity) if identity is not None else '身份未保存' for identity in unmatched)
    return [f'有目标丢帧且缺少已核实可比阶段的执行 ID：{labels}。']


def comparison_coverage(plan,*,single_version_view=False,include_markdown=True,include_html=True):
    """Project saved execution coverage, without scanning Trace or inferring causes."""
    has_baseline=plan.operation.get('has_baseline',True)
    case_coverage=plan.case_operation_coverage if has_baseline and not single_version_view else None
    unreached={side:set(row['not_reached_ids']) for side,row in (case_coverage or {}).items()}
    unreached_ids=set().union(*unreached.values())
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
        if single_version_view:
            source_ids={plan.rows[i]['source_id'] for i in plan.targets}
            source_ids.update(scope.get('source_id') for scope in plan.operation_scopes
                if scope.get('side')=='target'
                and scope.get('operation_name')==plan.operation.get('atom_scene_operation')
                and scope.get('test_case_name')==plan.operation.get('test_scene_name')
                and scope.get('application_name') in (None,plan.operation.get('app_name')))
            sources=[plan.sources[source_id] for source_id in plan.sources
                if source_id in source_ids and plan.sources[source_id].get('side')=='target']
        else:
            sources=[source for source in plan.sources.values() if source.get('test_case_name') in cases
                and (has_baseline or source.get('side')=='target')]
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
    summary_parts.append((('' if single_version_view else '目标侧 ')+'%d 次执行涉及丢帧'%len(groups),False))
    if missing:
        summary_parts.append(('基线缺少 %d 次对应执行，涉及目标 %d 帧'%(len(missing),value['missing_baseline_target_frames']),True))
    executions=[]
    if counts:
        single_complete=(single_version_view and plan.operation.get('count_comparison_available')
            and counts['totals']['target_frames']==plan.operation['target_count'])
        for row in counts['executions']:
            if not (single_complete or row['target_frames'] or row['baseline_frames'] or row['execution_id'] in groups):continue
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
    if has_baseline and not unreached_ids:
        summary_parts.append(('共有执行 %d 次'%value['common_executions'],False))
    if case_coverage:
        value['case_operation_coverage']=case_coverage
        shown_ids={str(row['execution_id']) for row in executions}
        for identity in sorted(unreached_ids-shown_ids):
            target_exists=identity in case_coverage['target']['execution_ids']
            baseline_exists=identity in case_coverage['baseline']['execution_ids']
            executions.append(dict(execution_id=identity,execution_label=identity,
                category='common' if target_exists and baseline_exists else 'target_only' if target_exists else 'baseline_only',
                target_frames=None,baseline_frames=None,
                target_operation_ms=_saved_operation_duration_ms(plan,identity,'target') if target_exists else None,
                baseline_operation_ms=_saved_operation_duration_ms(plan,identity,'baseline') if baseline_exists else None,
                comparable_frame_delta=None))
    if not include_html:
        return value,'',''
    rows=[];lines=[]
    missing_execution_ids={row['execution_id'] for row in missing}
    def duration(value):return '%.3f'%value if value is not None else '未提供'
    for row in executions:
        identity=str(row['execution_id'])
        target_not_reached=identity in unreached.get('target',())
        baseline_not_reached=identity in unreached.get('baseline',())
        common=row['category']=='common';target_present=row['category']!='baseline_only';baseline_present=row['category']!='target_only'
        state='有同执行基线；帧配对以复核为准' if common else '测试执行覆盖差异：'+('基线无对应执行' if target_present else '目标无对应执行')
        if not has_baseline:state='单版本；基线不适用'
        if common and row['execution_id'] in {r['execution_id'] for r in incomplete}:state='同执行基线存在；本操作/帧对照证据未保存'
        cells=[row['execution_label'],str(row['target_frames']) if target_present and row.get('target_frames') is not None else '未提供' if target_present else '不适用',
            str(row['baseline_frames']) if baseline_present and row.get('baseline_frames') is not None else '未提供' if baseline_present else '不适用',
            (str(row['frame_delta']) if common and row.get('frame_delta') is not None else
             '未提供' if common else '不适用'),
            duration(row['target_operation_ms']) if target_present else '不适用',duration(row['baseline_operation_ms']) if baseline_present else '不适用',state]
        if single_version_view:
            cells=[cells[0],cells[1],cells[4]]
        if target_not_reached or baseline_not_reached:
            label='两侧均' if target_not_reached and baseline_not_reached else '目标' if target_not_reached else '基线'
            cells[-1]=label+'未执行到当前操作'
            cells[3]='不适用'
            for column,not_reached in ((1,target_not_reached),(2,baseline_not_reached)):
                if not_reached:
                    cells[column]=cells[column+3]='不适用'
        if not baseline_present and not target_not_reached and row['execution_id'] in missing_execution_ids:
            leading=''.join('<td>'+escape(cell)+'</td>' for cell in cells[:2])
            rows.append('<tr>'+leading+'<td colspan="5"><strong style="color:#b91c1c">'+escape(state)+'</strong></td></tr>')
            cells[-1]='**'+state+'**'
        else:
            rows.append('<tr>'+''.join('<td>'+escape(cell)+'</td>' for cell in cells)+'</tr>')
        if include_markdown:
            lines.append('| '+' | '.join(cell.replace('|','\\|').replace('\n',' ') for cell in cells)+' |')
    incomplete_count=sum(str(row['execution_id']) not in unreached_ids for row in incomplete)
    if incomplete_count:
        summary_parts.append(('%d 次共有执行缺少本操作的帧对照证据'%incomplete_count,False))
    html_summary='；'.join(
        '<strong style="color:#b91c1c">'+escape(part)+'</strong>' if highlight else escape(part)
        for part,highlight in summary_parts)+'。'
    title='测试任务执行覆盖' if single_version_view else '测试任务执行与对照覆盖'
    case_notes=''.join(case_operation_coverage_notes(case_coverage,lambda identity:f'<code>{escape(identity)}</code>'))
    html=f'<details class="execution-coverage"><summary><h3 style="display:inline">{title}</h3></summary>'
    if case_notes:html+=f'<p>{case_notes}</p>'
    html+=f'<p>{html_summary}</p>'
    headers=(['原始执行标识','丢帧数','操作时长（ms）'] if single_version_view else
             ['原始执行标识','目标丢帧','基线丢帧','差值','目标操作时长（ms）','基线操作时长（ms）','对照状态'])
    if rows:
        widths=(60,15,25) if single_version_view else (29,7,7,9,13,13,22)
        columns='<colgroup>'+''.join('<col style="width:'+str(width)+'%">' for width in widths)+'</colgroup>'
        html+='<table style="table-layout:fixed;overflow-wrap:anywhere">'+columns+'<thead><tr>'+''.join('<th>'+name+'</th>' for name in headers)+'</tr></thead><tbody>'+''.join(rows)+'</tbody></table>'
    html+='</details>'
    if not include_markdown:
        return value,html,''
    summary='；'.join('**'+part+'**' if highlight else part for part,highlight in summary_parts)+'。'
    case_notes=''.join(case_operation_coverage_notes(case_coverage,escape))
    if case_notes:summary=case_notes+'\n\n'+summary
    markdown=f'### {title}\n\n'+summary+'\n\n| '+' | '.join(headers)+' |\n| '+' | '.join(['---']*len(headers))+' |\n'+'\n'.join(lines)+'\n\n'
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
    plan.frame_decisions=analysis.get('frame_decisions')
    if plan.frame_decisions and plan.frame_decisions['input_sha256']!=checksum:
        raise ValueError('调查计划与保存的操作帧输入不一致')
    plan.case_operation_coverage=(analysis.get('comparison_coverage') or {}).get('case_operation_coverage')
    plan.operation_observations=analysis.get('operation_observations') or {}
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
    from .summary_investigation_json import read_frame_selections
    attempts=defaultdict(list)
    for frame in frames:
        saved=frame.get('report') or {}
        if not frame.get('codrax_frame_selection') and frame.get('clips'):
            if path:=frame.get('investigation_json_path') or saved.get('html_path') or saved.get('markdown_path'):
                attempts[Path(path).parent].append(frame)
    selections={}
    for attempt,members in attempts.items():
        check()
        selections.update(read_frame_selections(attempt,members[0]['clips'],[frame['target_frame'] for frame in members]))
    frames=[dict(frame,codrax_frame_selection=selections[frame['target_observation_id']])
            if frame['target_observation_id'] in selections else frame for frame in frames]
    check();directory.mkdir(parents=True,exist_ok=True)
    matching_complete=(not operation.get('has_baseline',True) or bool(review and review.get('complete') is True and plan.ready))
    report=assemble_framewise(directory,dict(answer={},display_answer={}),{},frames,plan,matching_complete,None,'','')
    check()
    if digest(facts)!=checksum or any(digest(path)!=expected for path,expected in verified_files):
        raise ValueError('saved operation evidence changed during host reprojection')
    from .operation_agent_summary import _analysis
    projected=_analysis(report,directory)
    host_fields=('html','comparison_coverage','retained_statistics','generation_in_progress','auxiliary_conclusion',
                 'frame_comparisons')
    return dict(analysis,**{key:projected[key] for key in host_fields},
        host_projection=dict(input_sha256=checksum,original_frame_reports_verified=True,
            matching_review_source='saved_matching_receipt' if review is not None else 'saved_frame_results',
            matching_review_complete=matching_complete,
            **{key:report[key] for key in ('html_path','html_sha256','markdown_path','markdown_sha256')}))


def _main_thread_state_increase(target,baseline):
    states={'running':'运行','runnable':'就绪待调度','sleep':'可中断睡眠','d':'不可中断睡眠'}
    measurements=[]
    for row in (target,baseline):
        metrics=row.get('frame_metrics') or row
        if metrics.get('scheduler_accounting')!='main_thread_time':return ''
        main=next((thread for thread in metrics.get('scheduler_threads') or ()
            if thread.get('role')=='main' and thread.get('available') is True),None)
        if main is None:return ''
        measurements.append({item['name']:item['value'] for item in main['metrics']
            if item.get('name') in states and item.get('unit','').strip()=='ms'})
    current,previous=measurements
    comparable=[(current[key]-previous[key],key) for key in states if key in current and key in previous]
    delta,key=max(comparable,default=(0,''))
    if delta<=0:return ''
    return (f'主线程{states[key]} {current[key]:.3f} 对 {previous[key]:.3f} ms'
        f'（{delta:+.3f} ms）')


def _frame_timing_summary(plan,*,include_markdown=True):
    """Show the largest slower and faster differences among retained pairs."""
    slower=faster=None
    for identity in plan.targets:
        review=plan.reviews.get(identity) or {}
        if review.get('decision')!='retain':continue
        target=plan.rows[identity]
        baseline=plan.rows[review['candidate_observation_id']]
        target_ns=target['end_ns']-target['start_ns']
        baseline_ns=baseline['end_ns']-baseline['start_ns']
        delta=target_ns-baseline_ns
        entry=(delta,target_ns,baseline_ns,target,baseline)
        if delta>0 and (slower is None or delta>slower[0]):slower=entry
        if delta<0 and (faster is None or delta<faster[0]):faster=entry
    if slower is None and faster is None:return '',''

    rows=[]
    for direction,entry in (('目标更慢',slower),('目标更快',faster)):
        if entry is None:continue
        delta,target_ns,baseline_ns,target,baseline=entry
        target_name=(target.get('frame_metrics') or {}).get('function_name')
        baseline_name=(baseline.get('frame_metrics') or {}).get('function_name') or baseline.get('function_name')
        point=str(target_name or baseline_name or '对照帧')
        if target_name and baseline_name and target_name!=baseline_name:
            point=f'目标 {target_name} / 基线 {baseline_name}'
        target_frame=plan.frame(target['observation_id'])
        baseline_frame=plan.frame(baseline['observation_id'])
        target_vsync=target_frame['vsync_id']
        baseline_vsync=baseline_frame['vsync_id']
        roots=target.get('conclusions') or []
        root=roots[0].get('root_cause') if roots else None
        if root:point+=f'\n目标预分析首因：{root}'
        if delta>0:
            state_increase=_main_thread_state_increase(target,baseline)
            if state_increase:point+='\n'+state_increase
        rows.append((direction,point,f'{target_ns/1e6:.3f} ms',f'{baseline_ns/1e6:.3f} ms',
            f'{delta/1e6:+.3f} ms',f'{target_vsync if target_vsync is not None else "未提供"} / '
            f'{baseline_vsync if baseline_vsync is not None else "未提供"}'))
    headers=('结果','帧内点位','目标帧时长','基线帧时长','差值','VSync（目标 / 基线）')
    table='<thead><tr>'+''.join(f'<th scope="col">{header}</th>' for header in headers)+'</tr></thead>'
    body=[]
    for direction,point,target,baseline,delta,vsync in rows:
        style=' style="color:#b91c1c"' if direction=='目标更慢' else ''
        body.append(f'<tr><th scope="row"{style}>{direction}</th><td>{escape(point).replace(chr(10),"<br>")}</td>'
            f'<td>{target}</td><td>{baseline}</td><td{style}><strong>{delta}</strong></td><td>{escape(vsync)}</td></tr>')
    html=('<details><summary><h3 style="display:inline">对照帧时长差异</h3></summary><table>'
        +table+'<tbody>'+''.join(body)+'</tbody></table></details>')
    if not include_markdown:
        return html,''
    markdown='### 对照帧时长差异\n\n| '+' | '.join(headers)+' |\n| '+' | '.join(['---']*len(headers))+' |\n'
    for row in rows:
        markdown+='| '+' | '.join(value.replace('|','\\|').replace('\n','<br>') for value in row)+' |\n'
    return html,markdown+'\n'


def _operation_sequence_summary(observations,has_baseline,*,include_markdown=True):
    """Project only observed clusters or worse counts in comparable windows."""
    findings=[]
    for identity in sorted(observations):
        observation=observations[identity]
        sides={side['side']:side for side in observation['sides']}
        target=sides.get('target')
        if target is None:continue
        baseline=sides.get('baseline')
        counts=target['counts'];longest=counts['longest_observed_jank_run']
        shift=None
        if has_baseline:
            if (not observation.get('comparable_stage',observation.get('confirmed_pair',False)) or baseline is None
                    or target['incomplete'] or baseline['incomplete']):continue
            other=baseline['counts']
            for current,previous in zip(target['timing_buckets'],baseline['timing_buckets']):
                if current is None or previous is None:continue
                delta=current['median_ns']-previous['median_ns']
                if (delta>=max(8_000_000,previous['median_ns']/2)
                        and current['p90_ns']-previous['p90_ns']>=max(8_000_000,previous['p90_ns']/2)
                        and (shift is None or delta>shift[0])):
                    shift=(delta,current,previous)
            worse_jank=counts['jank']>other['jank'] or longest>other['longest_observed_jank_run']
            if not worse_jank and shift is None:continue
        elif longest<2:continue
        else:worse_jank=True

        timeline=[]
        for side in sides.values():
            label='目标' if side['side']=='target' else '基线'
            observed=side['counts'];span=(side['end_ns']-side['start_ns'])/1e6
            timeline.append(f'{label} {side["trace_name"]} · 线程 {side["thread_id"]} · {span:.3f} ms'
                f' · 正常 {observed["normal"]} · 丢帧 {observed["jank"]} · 待确认 {observed["unknown"]}'
                f' · 最长连续丢帧记录 {observed["longest_observed_jank_run"]}'
                +(' · 覆盖不完整' if side['incomplete'] else ''))
            samples=side['jank_samples']
            if samples:
                first=(samples[0]['start_ns']-side['start_ns'])/1e6
                timeline.append(f'{label}首条丢帧记录在窗口起点后 {first:.3f} ms')
            if len(samples)>1:
                first,second=samples[:2]
                gap=(second['start_ns']-first['start_ns'])/1e6
                timeline.append(f'{label}前两条丢帧记录起点相隔 {gap:.3f} ms'
                    f' · 其间正常 {second["normal_records_since_previous_jank"]} 条'
                    f' · 待确认 {second["unknown_records_since_previous_jank"]} 条')
        segments=[]
        for sample in target['jank_samples'] if worse_jank else ():
            contiguous=(sample['normal_records_since_previous_jank']==0
                and sample['unknown_records_since_previous_jank']==0)
            if contiguous and segments:
                segments[-1][1]=sample
            else:
                segments.append([sample,sample])
        if longest>1:
            segments=[segment for segment in segments if segment[0] is not segment[1]]
        location=[]
        for first,last in segments[:3]:
            start=(first['start_ns']-target['start_ns'])/1e6
            end=(last['end_ns']-target['start_ns'])/1e6
            refs=str(first['frame_id']) if first is last else f'{first["frame_id"]} 至 {last["frame_id"]}'
            preceding=[(event[f'{edge}_ns'],event[f'{edge}_name']) for event in target['events']
                for edge in ('first','last') if event[f'{edge}_ns']<=first['start_ns']]
            event_note=''
            if preceding:
                stamp,name=max(preceding)
                event_note=f' · {name} 后 {(first["start_ns"]-stamp)/1e6:.3f} ms'
            location.append(f'目标操作起点后 {start:.3f}–{end:.3f} ms · VSync {refs}'+event_note)
        if shift is not None:
            delta,current,previous=shift
            start=(current['start_ns']-target['start_ns'])/1e6
            end=(current['end_ns']-target['start_ns'])/1e6
            location.append(f'目标操作起点后 {start:.3f}–{end:.3f} ms · 正常帧时长中位数 '
                f'{current["median_ns"]/1e6:.3f} 对 {previous["median_ns"]/1e6:.3f} ms（{delta/1e6:+.3f} ms）'
                f' · 样本 {current["count"]} / {previous["count"]} 帧（目标 / 基线）')
        findings.append((timeline,location))
    if not findings:return '',''
    html='<details><summary><h3 style="display:inline">绘帧时序与异常时段</h3></summary>'
    markdown='### 绘帧时序与异常时段\n\n' if include_markdown else ''
    for timeline,location in findings:
        for title,lines in (('绘帧时序',timeline),('异常时段样本',location)):
            if not lines:continue
            html+=f'<h4>{title}</h4><ul>'+''.join(f'<li>{escape(line)}</li>' for line in lines)+'</ul>'
            if include_markdown:
                markdown+=f'#### {title}\n\n'+''.join(f'- {line}\n' for line in lines)+'\n'
    return html+'</details>',markdown


def wait_threads_html(records):
    """Show thread names across saved target frames, keeping each TID and role local."""
    threads=defaultdict(dict)
    covered=set()
    for index,app,link,peers in records:
        for peer in peers:
            frame=(index,peer['frame'])
            covered.add(frame)
            name=peer['name'] or f"TID {peer['tid']}"
            key=(peer['role'],app,peer['layer'],name)
            frames=threads[key].setdefault(frame,dict(link=link,vsync=peer['vsync'],ids={},owners={},activity={}))
            if peer['tid'] is not None:
                frames['ids'][str(peer['tid'])]=None
            if peer.get('owner_tid_raw'):
                frames['owners'][str(peer['owner_tid_raw'])]=None
            if peer.get('activity'):
                activity=peer['activity']
                if peer.get('runnable_ns'):
                    activity+=f"（Runnable {peer['runnable_ns']/1e6:.3f} ms）"
                frames['activity'][activity]=None
    if not threads:
        return ''
    roles={key[0] for key in threads}
    labels='、'.join(role for role in ('持锁线程','依赖线程','唤醒关联线程') if role in roles)
    context=len({key[1:3] for key in threads})>1
    lines=[]
    ordered=sorted(threads.items(),key=lambda p:(p[0][0]=='唤醒关联线程',-len(p[1]),p[0][3]))
    for (role,app,layer,name),frames in ordered:
        scope=' · '.join(filter(None,(app,layer))) if context else ''
        details=[]
        for f in frames.values():
            prefix='宿主唤醒 TID ' if layer=='guest' and role=='唤醒关联线程' else 'TID '
            tid=prefix+', '.join(f['ids']) if f['ids'] else ''
            vsync=f"VSync {f['vsync']}" if f['vsync'] is not None else ''
            raw='锁标记原始 owner TID '+', '.join(f['owners']) if f['owners'] else ''
            activity='、'.join(f['activity'])
            details.append(' · '.join(filter(None,(f['link'],escape(vsync),escape(tid),escape(activity),escape(raw)))))
        relation='关联' if role=='唤醒关联线程' else '影响'
        lines.append(f'<li><strong>{escape(name)}</strong>　{role} · {relation} {len(frames)} 帧'
                     +(' · '+escape(scope) if scope else '')+'<br>'+'<br>'.join(details)+'</li>')
    note='按线程名统计目标帧，同帧可涉及多个线程，帧数不可相加。'
    if '唤醒关联线程' in roles:
        note+='按等待结束时的唤醒关系推断疑似阻塞线程，不能确认持锁者身份。原始 owner TID 来自锁标记。'
    preview=''
    if len(roles)==1 and not context:
        preview='、'.join(f'{escape(key[3])}（{len(frames)} 帧）' for key,frames in ordered[:2])
        if len(ordered)>2:
            preview+='等'
    return (f'<details class="wait-threads"><summary>{labels}明细　{preview} · 覆盖目标 {len(covered)} 帧</summary>'
            f'<p>{note}</p><ul>'+''.join(lines)+'</ul></details>')


def _render_framewise(plan,frames,*,single_version_sections=False,include_markdown=True,include_html=True):
    from .compact_summary import generation_state
    from .summary_statistics import SavedStatistics,ms
    from .legacy_report_adapter import _frame_display_name
    population=getattr(plan,'report_population',None) or plan
    has_baseline=population.operation.get('has_baseline',True)
    saved_statistics=SavedStatistics()
    saved_statistics.set_baseline_scope(population.operation)
    for row in population.rows.values():saved_statistics.add(row)
    statistics=saved_statistics.display_groups(list(saved_statistics.roots))
    group_keys={id(group):key for key,group in zip(saved_statistics.groups,statistics)}
    def difference_order(group):
        delta=(group['statistics'].get('baseline_comparison') or {}).get('frame_delta')
        return (delta is None,-delta if delta is not None else 0)
    statistics.sort(key=difference_order)
    if not include_html:
        coverage,_,_=comparison_coverage(population,single_version_view=single_version_sections,
            include_markdown=False,include_html=False)
        return '','',statistics,coverage,[],False
    # Use the same saved physical-frame memberships as the native counts. Do not
    # sample IDs or deduplicate by VSync: different traces/threads may reuse it.
    frame_evidence={};frame_platforms={};frame_card_keys={}
    for observation,index in saved_statistics.observations.items():
        frame_evidence.setdefault(index,saved_statistics.known[observation])
        row=population.rows.get(observation) or {}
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
            if include_markdown:labels.append(label)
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
            title=group['display_title']
            title_html=(f'<details class="root-cause-variants"><summary>{escape(title)}（{len(names)} 条）</summary><ul>'
                +''.join(f'<li>{escape(name)}</li>' for name in names)+'</ul></details>')
        if group.get('wait_threads'):
            title_html+=wait_threads_html([(0,'','',group['wait_threads'])])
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
        if include_markdown:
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
    blocks=[];frame_markdown=[];projected=[];shared_blocks={};linked_frames={}
    saved_documents={}
    report_policy='<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:">'
    for frame in frames:
        frame=dict(frame)
        frame.update(project_saved_report(frame.get('report') or {},saved_documents))
        projected.append(frame)
        target=frame['target_frame']
        source_sha=(plan.sources.get(target['source_id']) or {}).get('sha256')
        selection=frame.get('codrax_frame_selection') or {}
        baselines=[selection['baseline']] if selection.get('baseline') else frame.get('baseline_frames') or []
        same_source=bool(source_sha and baselines and all((plan.sources.get(value['source_id']) or {}).get('sha256')==source_sha for value in baselines))
        source_note='保存清单中目标与基线原 Trace 的 SHA256 相同，本对不构成独立版本样本，不能据此推断版本劣化。' if same_source else ''
        if source_note:frame['source_identity_note']=source_note
        def vsync(value):
            identity=value.get('vsync_id')
            return str(identity) if identity is not None else '未记录'
        label='目标 VSync '+vsync(target)
        if baselines:
            label+=' · 基线 VSync '+', '.join(vsync(value) for value in baselines)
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
            document=frame['answer_html']
            head=re.match(r'\s*(?:<!doctype\b[^>]*>\s*)?(?:<html\b[^>]*>\s*)?<head\b[^>]*>',document,re.I)
            doctype=re.match(r'\s*<!doctype\b[^>]*>',document,re.I)
            offset=head.end() if head else doctype.end() if doctype else 0
            document=document[:offset]+report_policy+document[offset:]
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
    if plan.frame_decisions is not None:
        scope_note+='本操作共 %d 个候选帧，工作台补查后按需选择 %d 帧。未选帧保留预分析。'%(
            len(plan.frame_decisions['decisions']),len(plan.dispatch_targets))
    elif plan.investigation_scope=='paired':
        scope_note+='仅包含复核后的匹配/参考帧对，其他 %d 个目标帧未纳入本轮，不据此认定版本劣化原因。'%(len(plan.targets)-len(frames))
    elif plan.investigation_scope=='eligible':
        excluded=[i for i in plan.targets if plan.execution_difference(i) is not None]
        scope_note+='已排除 %d 个测试执行覆盖不同的目标帧；其余目标帧全部调查，有可用对照时分析差异，没有对照时调查单帧。'%len(excluded)
    navigation="""<style>
.root-cause-table-wrap{overflow-x:auto}
.root-cause-table{table-layout:fixed;min-width:38rem;margin:0}
.root-cause-table th,.root-cause-table td{padding:10px;vertical-align:top;text-align:left;overflow-wrap:anywhere}
.root-cause-table tbody+tbody tr:first-child>*{border-top-color:#aab7c9}
.root-cause-table tbody th{background:transparent}
.root-cause-table .root-cause-title{font-weight:600}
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
    coverage,coverage_html,coverage_markdown=comparison_coverage(population,single_version_view=single_version_sections,
        include_markdown=include_markdown)
    def count_label(value):return str(value) if type(value) is int else '未提供'
    target_total=population.operation.get('target_count');baseline_total=population.operation.get('baseline_count')
    is_partial=population is not plan and (target_total,baseline_total)!=(
        plan.operation['target_count'],plan.operation['baseline_count'])
    totals=['目标 '+count_label(target_total)+' 帧']
    differences=[]
    if has_baseline:
        totals.append('基线 '+count_label(baseline_total)+' 帧')
        if is_partial:
            raw_delta=population.operation.get('frame_count_delta')
            differences.append('原始差值 '+('%+d'%raw_delta if type(raw_delta) is int else '未提供'))
        elif coverage['common_executions']==0 and 'raw_frame_count_delta' in coverage:
            differences.append('同执行差值不可用')
            differences.append('原始差值 %+d'%coverage['raw_frame_count_delta'])
        else:
            delta=coverage.get('comparable_frame_count_delta',population.operation.get('frame_count_delta'))
            differences.append('差值 '+('%+d'%delta if type(delta) is int else '未提供'))
            if coverage.get('excluded_test_execution_frames'):
                differences[-1]+='（排除测试用例执行差异 %d 帧）'%coverage['excluded_test_execution_frames']
                differences.append('原始差值 %+d'%coverage['raw_frame_count_delta'])
    total_items=['<strong>'+escape(value)+'</strong>' for value in totals]
    total_items.extend('<strong style="color:#b91c1c">'+escape(value)+'</strong>' for value in differences)
    phase_notes=operation_phase_coverage_notes(getattr(plan,'report_execution_flow',None))
    if is_partial:
        phase_notes.insert(0,'已核实可比阶段内，目标 %d 帧，基线 %d 帧。'%(
            plan.operation['target_count'],plan.operation['baseline_count']))
    phase_text=''.join(phase_notes)
    phase_html=f'<p class="operation-phase-coverage">{escape(phase_text)}</p>' if phase_text else ''
    totals_html='<div class="operation-statistics-totals">'+' · '.join(total_items)+'</div>'
    startup_comparison=_startup_comparison_text(plan.operation)
    startup_html=f'<p><strong>{escape(startup_comparison)}</strong></p>' if startup_comparison else ''
    difference_html,difference_markdown=_frame_timing_summary(plan,include_markdown=include_markdown) if has_baseline else ('','')
    sequence_html,sequence_markdown=_operation_sequence_summary(plan.operation_observations,has_baseline,
        include_markdown=include_markdown)
    review_html=review_markdown=''
    if plan.candidate_review_rows:
        review_html='<h3>帧匹配复核</h3><table><thead><tr><th>执行</th><th>帧</th><th>原参考</th><th>核验结果</th><th>Trace 依据</th></tr></thead><tbody>'
        review_markdown='\n\n### 帧匹配复核\n\n| 执行 | 帧 | 原参考 | 核验结果 | Trace 依据 |\n| --- | --- | --- | --- | --- | --- |\n'
        labels={'retain':'一对一','comparable_group':'候选组','single_control':'单样本对照',
                'reference_only':'仅供参考','unreviewed':'未完成'}
        for row in plan.candidate_review_rows:
            candidates='、'.join(str(candidate['frame_id']) for candidate in row['admitted'])
            counts=('（排除 '+str(len(row['rejected']))+' 个提议）') if row['rejected'] else ''
            points='、'.join(point['name'] for point in row.get('source_points', [])
                            if point['name'].startswith(('VRI[','transact[','animation#action:')) or
                            point['name'] in ('traversal','postAndWait'))
            here,previous=row.get('window_update_number'),row.get('previous_window_update_number')
            if here and previous and here!=previous:
                points=f'本帧是第 {here} 次窗口更新，原参考是第 {previous} 次。'+points
            cells=(str(row['execution_id']),('目标 ' if row['side']=='target' else '基线 ')+str(row['frame_id']),
                   str(row['previous_frame_id']) if row['previous_frame_id'] is not None else '—',
                   labels[row['decision']]+(' '+candidates if candidates else '')+counts,points or '—')
            review_html+='<tr>'+''.join('<td>'+escape(cell)+'</td>' for cell in cells)+'</tr>'
            review_markdown+='| '+' | '.join(cell.replace('|','\\|').replace('\n',' ') for cell in cells)+' |\n'
        review_html+='</tbody></table>'
    # The saved quick-analysis prose belongs to a previous run. Only retain its
    # shared deterministic statistics implementation in this presentation.
    auxiliary_content=(coverage_html+statistics_html if single_version_sections else
        totals_html+startup_html+coverage_html+statistics_html+phase_html+difference_html+sequence_html+review_html)
    auxiliary='<section><h2>辅助统计与快速分析</h2>'+auxiliary_content+'</section>'
    html='<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><style>body{font:14px/1.75 system-ui,sans-serif;margin:20px;color:#172033;background:#fff}h2{font-size:21px;margin:24px 0 12px}h3{font-size:17px}table{border-collapse:collapse;width:100%;margin:12px 0}th,td{border:1px solid #dce2eb;padding:8px;text-align:left}th{background:#f3f6fa}.operation-statistics-totals{padding:12px;background:#f3f6fa;border-radius:6px}details{margin:14px 0}summary{cursor:pointer;font-weight:600}button{padding:5px 10px;cursor:pointer}iframe{background:#fff}</style></head><body>'+auxiliary+addition+navigation+'</body></html>'
    if not include_markdown:
        return html,'',statistics,coverage,projected,generation_in_progress
    markdown_headers=['二级分类',*metric_labels,*(label for _,label in frame_columns)]
    markdown_header='| '+' | '.join(markdown_headers)+' |\n| '+' | '.join(['---']*len(markdown_headers))+' |\n'
    statistics_markdown='### 预分析根因统计\n\n'+statistics_note+'\n\n'+''.join(
        f'#### {section}\n\n'+markdown_header+'\n'.join(lines)+'\n\n'
        for section,(_,lines) in statistic_sections.items())
    startup_markdown=f'**{startup_comparison}**\n\n' if startup_comparison else ''
    markdown=(coverage_markdown+statistics_markdown if single_version_sections else
        '# 辅助统计与快速分析\n\n'+' · '.join(totals+differences)+'\n\n'+startup_markdown+coverage_markdown+statistics_markdown+
        (escape(phase_text)+'\n\n' if phase_text else '')+difference_markdown+sequence_markdown+review_markdown)
    if plan.investigation_scope!='statistics_only':markdown+='\n\n# '+section_title+'\n\n'+scope_note+'\n\n'+'\n\n'.join(frame_markdown)
    return html,markdown,statistics,coverage,projected,generation_in_progress


def render_operation_statistics(plan,*,single_version_sections=False,include_html=True):
    """Render the operation drawer from saved facts without publishing an intermediate report."""
    single_version_sections=single_version_sections or plan.operation.get('has_baseline') is False
    html,_,statistics,coverage,_,_=_render_framewise(plan,(),single_version_sections=single_version_sections,
        include_markdown=False,include_html=include_html)
    result=dict(comparison_coverage=coverage,retained_statistics=statistics)
    if include_html:
        result['html']=html
    return result


def assemble_framewise(directory,report,receipt,frames,plan,matching_complete,error,html,markdown,*,single_version_sections=False,preview=False):
    """Publish the saved-result projection, including its immutable progress snapshots."""
    directory=Path(directory)
    html,markdown,statistics,coverage,projected,generation_in_progress=_render_framewise(
        plan,frames,single_version_sections=single_version_sections)
    planning=receipt.get('operation_planning')
    if planning:
        from .operation_summary_tools import behavior_measurements
        status={'full_path_fallback':'规划未完成，转入全帧调查','round_budget':'规划轮数已用尽',
                'admitted_actions_exhausted':'所有候选帧均已批查并尝试单帧诊断',
                'planner_finished':'规划器结束调查','no_eligible_frames':'没有准入帧'}[planning['status']]
        lines=[]
        for frame in frames:
            identity=frame['target_observation_id']
            batch=planning.get('checks',{}).get(identity)
            if batch is None:continue
            measured=behavior_measurements(batch)
            point=(frame.get('target_frame') or {}).get('vsync_id')
            label=str(identity) if point is None else f'VSync {point}（{identity}）'
            items=[f'{row["layer"]}/{row["category"]} {row["count"]} 次（{row["coverage"]}）'
                   for row in measured.get('observations',())]
            lines.append(label+'：'+('，'.join(items) if items else '缺少可用的分类覆盖记录'))
        reports=[frame for frame in frames if frame.get('report')]
        note=f'{status}。候选 {len(frames)} 帧，已交付单帧报告 {len(reports)} 帧，取得批查回执 {len(lines)} 帧。'
        unavailable=sum((frame.get('investigation_json') or {}).get('status') in ('unavailable','invalid')
                        for frame in reports)
        if unavailable:
            note+=f'其中 {unavailable} 份单帧报告缺少可用的结构化诊断回执。'
        if gaps:=planning.get('preanalysis_groups_without_diagnosis'):
            uncovered={identity for group in gaps for identity in group['frames']}
            note+=f'仍有 {len(gaps)} 类预分析线索没有代表帧完成诊断，涉及 {len(uncovered)} 个不同候选帧。'
        detail=('<details><summary>工作台批查范围</summary><ul>'+
                ''.join('<li>'+escape(line)+'</li>' for line in lines)+'</ul></details>') if lines else ''
        html=html.removesuffix('</body></html>')+'<p>'+escape(note)+'</p>'+detail+'</body></html>'
        markdown+='\n\n'+note+''.join('\n\n'+line for line in lines)
    if preview:
        # Match atomic_text followed by read_text, including embedded Windows
        # reports whose original CRLF is translated on write as well as read.
        if os.linesep=='\n':html=html.replace('\r\n','\n')
        paths=dict(progress_html=html.replace('\r','\n'))
    else:
        paths=dict(html_path=str(directory/'report.html'),markdown_path=str(directory/'report.md'))
        atomic_text(paths['html_path'],html);atomic_text(paths['markdown_path'],markdown)
        paths.update(html_sha256=digest(paths['html_path']),markdown_sha256=digest(paths['markdown_path']))
    planned_finish=planning and planning['status']=='planner_finished'
    complete=matching_complete and all(f['status']=='succeeded' or
        (planned_finish and f['status']=='not_investigated') for f in frames)
    frames=projected
    investigations={}
    for frame in frames:
        if frame.get('report'):
            identity=frame.get('investigation_id') or frame['comparison_id']
            investigations.setdefault(identity,dict(investigation_id=identity,operation_ids=[plan.operation['operation_id']],
                status=frame['status'],report=frame['report'],target_observation_ids=frame.get('investigation_target_ids') or [frame['target_observation_id']]))
    candidates_complete=bool(plan.candidate_review_rows) and all(
        row['decision']!='unreviewed' for row in plan.candidate_review_rows)
    response=dict(receipt,transport='framewise-standard-request/1',summary_architecture=ARCHITECTURE,frame_comparisons=frames,
        frame_candidate_reviews=plan.candidate_review_rows,
        frame_matching_review_complete=candidates_complete if plan.candidate_review_enabled else matching_complete,
        final_review_scope='candidate_verification' if plan.candidate_review_enabled else 'matching_review_only' if plan.matching_review_enabled else 'native_matching_only',
        matching_review_status=(('candidate_verification' if candidates_complete else 'candidate_partial') if plan.candidate_review_enabled else
                                'enabled' if plan.matching_review_enabled else 'skipped_native'),
        frame_investigation_scope=plan.investigation_scope,investigation_target_count=len(frames),
        codrax_investigations=list(investigations.values()),
        retained_statistics=statistics,comparison_coverage=coverage,operation_observations=plan.operation_observations,
        generation_in_progress=generation_in_progress,
        synthesis_status='complete' if complete else 'partial',preanalysis_error=error)
    if plan.frame_decisions is not None:
        response['frame_decisions']=plan.frame_decisions
    response.update(answer={},display_answer={})
    # Full frames are committed in the operation receipt.
    if not preview:
        atomic_json(directory/'response.json',{k:v for k,v in response.items() if k!='frame_comparisons'},ensure_ascii=False)
    return dict(report,**paths,**{k:v for k,v in response.items() if k not in ('answer','display_answer')},
        answer=response['answer'],display_answer=response['display_answer'])
