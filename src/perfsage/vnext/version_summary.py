"""Compose version operation results; direct LLM synthesis remains for Fence."""
from pathlib import Path
import json
import logging
import os
from time import perf_counter

from jinja2 import Template

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from .summary_llm import ISSUE_IMPACT_TABLE_STYLE,REPORT_TIMEOUT_SECONDS,invoke_summary,model_settings,model_identity,policy_identity
from .artifact_io import write_text_chunks
from .contracts import stable_id
from .execution_control import check_cancelled
from .importer import digest
from .summary_statistics import cause_ref,root_group_ref,impact_label,baseline_impact_label,frame_delta_label,ms

SCHEMA='version-jank-summary/7-direct-llm'
LOG=logging.getLogger(__name__)

OPERATION_REPORT=Template('''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{font:15px/1.8 system-ui,"Microsoft YaHei",sans-serif;margin:24px;color:#243247}h2{font-size:19px;margin-top:28px}h3{font-size:16px}.counts{background:#f1f5fa;padding:12px}.priority{color:#ae3c20}code{overflow-wrap:anywhere}.scope{color:#53657a}</style>
''' + ISSUE_IMPACT_TABLE_STYLE + '''<p class="counts">丢帧 {{ totals.target_frame_count | default('未提供') }} 帧{% if has_baseline %}；增量 {{ totals.frame_count_delta | default('未提供') }} 帧{% endif %}。</p>
<p class="scope">{% if has_baseline %}正增量操作优先选择TOP5；版本整体劣化时，继续选择后续操作，直到累计增量超过版本总增量或正增量操作耗尽。{% else %}以下为TOP5操作。{% endif %}每个操作最多展示3个问题；操作按{% if has_baseline %}丢帧增量{% else %}丢帧数量{% endif %}降序，组内按P1/P2/P3排序。未纳入或未生成总结不代表没有问题。</p>
{% if comparison.count_comparison_available is defined and not comparison.count_comparison_available %}<p class="scope">仅限已分析范围，不代表完整版本{% if has_baseline %}对比{% else %}数量{% endif %}。</p>{% endif %}
{% for row in operations %}<section><h2>{{ row.app_name }} / {{ row.test_scene_name }} / {{ row.atom_scene_operation }}</h2>
<p class="counts">丢帧 {{ row.target_count }} 帧{% if has_baseline %}，增加 {{ row.frame_count_delta }} 帧{% endif %}。</p>
{% if row.agent_analysis.status != 'succeeded' %}<p>操作总结未生成。</p>
{% elif row.issues %}{% for issue in row.issues %}<h3><span class="priority">{{ issue.priority }}</span> {{ issue.title }}——{{ impact_label(issue.statistics | default({})) }}</h3><p><strong>问题：</strong>{{ issue.detail }}</p>
{% if issue.statistics is defined %}<table><thead><tr><th>问题</th><th>{{ '目标影响' if has_baseline else '当前影响' }}</th>{% if has_baseline %}<th>基线影响</th><th>问题帧数差</th>{% endif %}</tr></thead><tbody><tr><td>{{ issue.title }}</td><td>{{ impact_label(issue.statistics) }}</td>{% if has_baseline %}<td>{{ baseline_impact_label(issue.statistics) }}</td><td>{{ frame_delta_label(issue.statistics) }}</td>{% endif %}</tr></tbody></table>{% if issue.statistics.roots|length > 1 %}{% for root in issue.statistics.roots %}<p>{{ root.name }}{% if root.function %} · {{ root.function }}{% endif %}：{{ impact_label(root) }}。</p>{% endfor %}{% endif %}{% endif %}
<p><strong>优化建议：</strong>{{ issue.recommendation }}</p><p class="scope">证据：{{ issue.evidence_labels | default(['真实 Vsync ID 未提供']) | join('；') }}</p>{% endfor %}
{% else %}<p>{{ row.agent_analysis.conclusion | default('暂无可展示的问题详情。') }}</p>{% endif %}</section>
{% else %}<p>暂无可拼接的操作总结。</p>{% endfor %}</html>''',autoescape=True)


def _operation_summary(result,cancelled):
    started=perf_counter();check_cancelled(cancelled)
    overview=result['overview'];comparison=overview.get('operation_comparison') or {}
    rows=[row for row in comparison.get('rows',[]) if 'agent_analysis' in row]
    has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False
    rows.sort(key=lambda row:(-row['frame_count_delta' if has_baseline else 'target_count'],row['baseline_count'] if has_baseline else 0,row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
    operations=[]
    for row in rows:
        check_cancelled(cancelled)
        issues=sorted(row['agent_analysis'].get('issues') or [],key=lambda issue:{'P1':1,'P2':2,'P3':3}.get(issue.get('priority'),4))
        operations.append(dict(row,issues=issues[:3]))
    html=OPERATION_REPORT.render(totals=overview.get('version_comparison') or {},comparison=comparison,operations=operations,has_baseline=has_baseline,impact_label=impact_label,baseline_impact_label=baseline_impact_label,frame_delta_label=frame_delta_label,ms=ms)
    check_cancelled(cancelled)
    summary=dict(status='succeeded',schema='version-operation-summary/8-llm-ranked-baseline-table',transport='operation_results',html=html,
        input_coverage='selected_operation_summaries',operation_count=len(operations),
        elapsed_ms=round((perf_counter()-started)*1000,3))
    return dict(result,overview=dict(overview,agent_version_summary=summary))

def add_investigation(context,result,facts,settings,*,cancelled=lambda:False,scans=None):
    """Keep completed operation summaries when version preparation/publication fails."""
    try:
        return _add_investigation(context,result,facts,settings,cancelled=cancelled,scans=scans)
    except native_unit.NativeUnitCancelled:raise
    except Exception as error:
        check_cancelled(cancelled)
        LOG.exception('stage=version_investigation status=failed phase=prepare_or_publish')
        return dict(result,overview=dict(result['overview'],agent_version_summary=dict(status='failed',
            error_type=type(error).__name__,error=str(error))))


def _add_investigation(context,result,facts,settings,*,cancelled=lambda:False,scans=None):
    """Synthesize across all saved operations, not only displayed TOP3 issues."""
    from . import summary_agent
    check_cancelled(cancelled)
    path,count=facts
    checksum=digest(path)
    overview=result['overview']
    operation_rows=(overview.get('operation_comparison') or {}).get('rows') or []
    summaries=[dict(operation_id=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation'])),
        operation={key:row.get(key) for key in
        ('app_name','test_scene_name','atom_scene_operation','target_count','baseline_count','frame_count_delta')},
        status=(row.get('agent_analysis') or {}).get('status','not_selected'),
        synthesis=(row.get('agent_analysis') or {}).get('synthesis')) for row in operation_rows if row.get('agent_analysis')]
    comparison={key:value for key,value in (overview.get('operation_comparison') or {}).items() if key!='rows'}
    global_overview=dict(version_comparison=overview.get('version_comparison'),operation_comparison=comparison)
    has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False
    identity=stable_id('version-investigation',dict(schema=summary_agent.SCHEMA,input_sha256=checksum,
        operations=summaries,overview=global_overview,has_baseline=has_baseline,
        model=model_identity(settings),policy=summary_agent.policy_identity(version=True)))
    directory=path.parent/identity;directory.mkdir(parents=True,exist_ok=True)
    marker=directory/'completed.json';frozen=directory/'input.jsonl'
    if frozen.exists() and digest(frozen)!=checksum:raise ValueError('version frozen summary facts changed')
    os.replace(str(path),str(frozen))
    if marker.is_file():
        saved=json.loads(marker.read_text('utf-8'))
        if saved['identity']!=identity:raise ValueError('version summary identity changed')
        report=saved.get('report')
        if report and any(digest(report[key+'_path'])!=report[key+'_sha256'] for key in ('html','markdown')):
            raise ValueError('version saved report changed')
        if saved['summary'].get('status')=='succeeded':
            return dict(result,overview=dict(overview,agent_version_summary=saved['summary']))
    packet=dict(schema=summary_agent.SCHEMA,analysis_task='version_investigation_summary',run_id=context.manifest['run_id'],
        evidence_path=str(frozen),input_sha256=checksum,input_bytes=frozen.stat().st_size,input_record_count=count,
        has_baseline=has_baseline,
        version_overview=global_overview,operation_summaries=summaries)
    report=None;error=None
    try:
        report=summary_agent.invoke_summary(settings,directory,packet,REPORT_TIMEOUT_SECONDS,cancelled,task_name='version investigation',scans=scans)
        summary=dict(status='succeeded',schema=summary_agent.SCHEMA,transport=report['transport'],
            html=Path(report['html_path']).read_text('utf-8'),synthesis=report['answer'],
            input_coverage='all_saved_frame_records',operation_count=len(operation_rows))
    except native_unit.NativeUnitCancelled:raise
    except Exception as exc:
        check_cancelled(cancelled);error=dict(type=type(exc).__name__,message=str(exc))
        LOG.warning('version investigation failed: %s',exc)
        summary=dict(status='failed',schema=summary_agent.SCHEMA,error='version_summary_investigation_failed')
    with context.publication_guard():
        check_cancelled(cancelled)
        atomic_json(marker,dict(identity=identity,summary=summary,report=report,error=error),ensure_ascii=False)
    return dict(result,overview=dict(overview,agent_version_summary=summary))


def _header_context(header):
    """Fixed metadata for the saved request receipt, without large issue lists."""
    comparison=(header.get('overview') or {}).get('version_comparison') or {}
    return dict({key:header[key] for key in ('analysis_kind','analysis_status','input_coverage')},
        version_comparison={key:comparison[key] for key in ('target_frame_count','baseline_frame_count',
            'frame_count_delta','frame_count_delta_ratio','count_comparison_available') if key in comparison})


def _summary_causes(causes):
    """Keep saved root identity and impact equally for either report side."""
    result=[]
    for cause in causes:
        value={key:cause[key] for key in ('root_cause','root_cause_id','rank','status','evidence',
            'impact_duration_ns','impact_duration_ms','scheduler_state','impact_admission','impact_kind',
            'causal_qualifier','impact_caliber','code_guidance','function','primary_function','resource_name',
            'thread_name','priority','causal_claim','target_contribution_ns','baseline_contribution_ns',
            'contribution_delta_ns','thread_id','thread_role','root_cause_thread_id','root_cause_scope',
            'measurement_basis','impact_is_additive','investigation_parent','original_root_cause_id',
            'original_root_cause_ids','source') if key in cause}
        measured=cause.get('state_hypothesis') or {}
        if isinstance(measured,dict):
            scope={key:measured[key] for key in ('source_id','thread_id','thread_role','root_cause_scope',
                'start_ns','end_ns','state','unknown_ns','measurement_basis') if key in measured}
            if scope:value['measurement_scope']=scope
        function=cause.get('function') or cause.get('primary_function') or (cause.get('function_detail') or {}).get('name')
        if function:value['function']=function
        value['root_cause_ref']=cause_ref(value);value['root_group_ref']=root_group_ref(value)
        result.append(value)
    return result


def _frame(row):
    from .operation_count_projection import operation_key
    page=row.get('frame_card') or {};frame=page.get('target') or {}
    app,case,operation=operation_key(row)
    value={key:row[key] for key in ('observation_id','source_id','side','thread_id','start_ns','end_ns','metric_kind','count') if key in row}
    value.update(record_kind='frame',application=app,test_case=case,trace_name=frame.get('trace_name') or row.get('trace_id'),
        operation=operation,comparison=page.get('baseline_match'),
        frame_metrics={key:frame[key] for key in ('vsync_id','frame_duration_ms','scheduler_states','metrics','function_name',
            'scheduler_accounting','scheduler_threads') if key in frame},
        optimization_proposals=frame.get('optimization_proposals') or [],
        conclusions=_summary_causes(frame.get('analysis_results') or []),
        agent_investigation=frame.get('agent_investigation'),agent_candidates=frame.get('llm_candidates') or [])
    value['scope']={key:value for key,value in (row.get('scope') or {}).items() if key in (
        'test_case_execution_id','operation_index','operation_type','operation_start_us','operation_end_us',
        'page_name','platform','frame_type','frame_types')}
    value['summary_context']=frame.get('summary_context') or dict(status='unavailable',input_coverage='unknown')
    # Reuse saved paired causes, never observational delta summaries, without
    # transporting large investigation/Trace trees.
    cause_keys=('root_cause','root_cause_id','rank','status','evidence','impact_duration_ns',
        'scheduler_state','impact_admission','causal_claim','target_contribution_ns',
        'baseline_contribution_ns','contribution_delta_ns','code_guidance')
    baseline=page.get('baseline')
    if baseline:
        value['baseline']={key:baseline[key] for key in ('vsync_id','trace_name','frame_status','frame_duration_ms',
            'function_name','scheduler_states','scheduler_accounting','scheduler_threads',
            'observation_id','source_id','thread_id','start_ns','end_ns','count') if key in baseline}
        value['baseline']['summary_context']=baseline.get('summary_context') or dict(status='unavailable',input_coverage='unknown')
        value['baseline']['analysis_results']=_summary_causes(baseline.get('analysis_results') or [])
    value['difference_results']=[{key:c[key] for key in cause_keys if key in c}
        for c in page.get('difference_results') or []]
    value['difference_investigation']=page.get('difference_investigation')
    return value


def _eligible(manifest,result):
    if result.get('kind')=='startup':return False
    if result.get('kind')=='fence-gap':return True
    if not result.get('frame_card_schema'):return False
    config=manifest.get('config',{})
    return (config.get('report_summary_scope')=='version' or
        (config.get('prepared_local_tools') or {}).get('source_kind')=='version' or any(
        source.get('acquisition_ref') or source.get('acquired_ref') for source in manifest.get('sources',[])))


def _window(row):
    window=row.get('window') or {}
    return dict(record_kind='window',window_id=row.get('window_id'),
        source_id=row.get('window_source_id') or (row.get('raw_trace_window') or {}).get('source_id'),
        window={key:window[key] for key in ('row','application_name','app_name','platform','test_case_name','pid','start_ms','end_ms') if key in window},
        status=row.get('status'),skipped_invalid=row.get('skipped_invalid'),error=row.get('error'),
        frame_decision=row.get('frame_decision'),explanations=row.get('explanations') or [],
        explanation_diagnostics=row.get('explanation_diagnostics') or [])


def add_summary(context,result,*,cancelled=lambda:False):
    """Preserve numerical/native results even if optional narrative generation fails."""
    manifest=context.manifest
    if not _eligible(manifest,result):return result
    if result.get('kind')!='fence-gap':
        from .operation_agent_summary import add_summaries
        return add_summaries(context,result,cancelled=cancelled)
    fence=result.get('kind')=='fence-gap'
    if fence:
        from .window_report import build_fence_window_payload
        # Preserve the established model input; alignment is a UI projection.
        overview=build_fence_window_payload(result,align_issue_list=False)['overview']
    else:overview=result['overview']
    from .run_control import cancellation_requested
    def stopped():return cancelled() or cancellation_requested(context.run)
    def check():check_cancelled(stopped)
    check();root=context.run/'version-summary';root.mkdir(parents=True,exist_ok=True)
    evidence=root/'input.jsonl'
    rows=result['windows'] if fence else result['findings'];summary_rows=getattr(rows,'summary_records',None)
    coverage='all_saved_window_records' if fence else 'all_completed_frame_records' if summary_rows else 'published_frame_records_only'
    header=dict(record_kind='header',schema=SCHEMA,analysis_kind='fence-gap' if fence else 'version',
        analysis_fingerprint=context.analysis_fingerprint if fence else result['analysis_fingerprint'],
        input_coverage=coverage,analysis_status=result['status'],coverage=result.get('coverage'),delivery=result.get('delivery'),
        overview={key:value for key,value in overview.items() if key!='agent_version_summary'},
        sources=[{key:source[key] for key in ('source_id','side','status','error','error_code','analysis_skipped',
                    'skipped_invalid','target_detection_status','test_case_name','capture_name') if key in source}
                 for source in result.get('sources',manifest.get('sources',[]))])
    input_record_count=1
    def lines():
        nonlocal input_record_count
        yield json.dumps(header,ensure_ascii=False,allow_nan=False)+'\n'
        for row in summary_rows() if summary_rows else rows:
            check();input_record_count+=1
            yield json.dumps((_window if fence else _frame)(row),ensure_ascii=False,allow_nan=False)+'\n'
    write_text_chunks(evidence,lines)
    marker=None
    try:
        config=model_settings(context)
        identity=stable_id('version-summary',dict(schema=SCHEMA,input_sha256=digest(evidence),
            model=model_identity(config),policy=policy_identity()))
        directory=root/identity;directory.mkdir(parents=True,exist_ok=True)
        marker=directory/'completed.json'
        frozen=directory/'input.jsonl'
        if frozen.exists() and digest(frozen)!=digest(evidence):raise ValueError('version summary saved input changed')
        os.replace(str(evidence),str(frozen));evidence=frozen
        if marker.is_file():
            saved=json.loads(marker.read_text(encoding='utf-8'))
            if saved['identity']!=identity:raise ValueError('version summary frozen input/agent identity changed')
            if saved.get('report'):
                report=saved['report']
                if digest(report['html_path'])!=report['html_sha256'] or digest(report['markdown_path'])!=report['markdown_sha256']:
                    raise ValueError('version summary saved report changed')
            summary=saved['summary']
            if saved.get('report'):summary=dict(summary,html=Path(saved['report']['html_path']).read_text(encoding='utf-8-sig'))
        else:
            from .phase_progress import PhaseProgress
            packet=dict(schema=SCHEMA,analysis_task='fence_window_summary' if fence else 'version_jank_summary',run_id=manifest['run_id'],
                evidence_path=str(evidence),input_sha256=digest(evidence),input_coverage=coverage,
                input_delivery='inline_jsonl',
                effective_timeout_seconds=REPORT_TIMEOUT_SECONDS,
                input_bytes=evidence.stat().st_size,input_record_count=input_record_count,header_context=_header_context(header))
            started=perf_counter()
            try:
                with PhaseProgress('version_agent_summary',heartbeat_seconds=None,run_id=manifest['run_id']):
                    report=invoke_summary(config,directory,packet,REPORT_TIMEOUT_SECONDS,stopped,
                        task_name='Fence summary' if fence else 'version summary')
                if digest(evidence)!=packet['input_sha256']:raise ValueError('version summary input changed during agent execution')
                summary=dict(status='succeeded',html=Path(report['html_path']).read_text(encoding='utf-8-sig'),
                    input_sha256=packet['input_sha256'],input_coverage=coverage,endpoint_id=report['endpoint_id'],
                    transport='direct_llm',model=report.get('model'),
                    input_bytes=packet['input_bytes'],input_record_count=packet['input_record_count'],input_delivery=packet['input_delivery'],
                    elapsed_ms=round((perf_counter()-started)*1000,3))
            except native_unit.NativeUnitCancelled:raise
            except Exception as error:
                LOG.warning('stage=version_agent_summary status=failed run_id=%s phase=generate error_type=%s reason=%s',
                    manifest['run_id'],type(error).__name__,error,exc_info=True)
                check();report=None
                summary=dict(status='failed',error_type=type(error).__name__,error=str(error),
                    input_sha256=packet['input_sha256'],input_coverage=coverage,elapsed_ms=round((perf_counter()-started)*1000,3))
            with context.publication_guard():
                check();atomic_json(marker,dict(identity=identity,report=report,summary=summary),ensure_ascii=False,allow_nan=False)
    except native_unit.NativeUnitCancelled:raise
    except Exception as error:
        LOG.warning('stage=version_agent_summary status=failed run_id=%s phase=prepare_or_checkpoint error_type=%s reason=%s',
            manifest['run_id'],type(error).__name__,error,exc_info=True)
        if marker is not None and marker.exists():raise  # Never overwrite or reuse a corrupted frozen summary.
        check();summary=dict(status='failed',error_type=type(error).__name__,error=str(error),input_coverage=coverage)
    return dict(result,overview=dict(overview,agent_version_summary=dict(summary,schema=SCHEMA,transport='direct_llm')))
