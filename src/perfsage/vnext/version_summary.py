"""Compose version operation results; direct LLM synthesis remains for Fence."""
from pathlib import Path
import json
import logging
import os
from time import perf_counter

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from .summary_llm import REPORT_TIMEOUT_SECONDS,invoke_summary,model_settings,model_identity,policy_identity
from .artifact_io import write_text_chunks
from .contracts import stable_id
from .execution_control import check_cancelled
from .importer import digest
from .summary_statistics import cause_ref,root_group_ref

SCHEMA='version-jank-summary/7-direct-llm'
LOG=logging.getLogger(__name__)


def _reuse_saved_rollup_parts(run,directory):
    """Reuse content-addressed receipts; the caller revalidates each binding."""
    import hashlib
    import shutil
    from .summary_llm import _json
    root=Path(run).resolve()/'operation-summaries'
    target=Path(directory).resolve()
    if os.name=='nt':
        root=Path('\\\\?\\'+str(root));target=Path('\\\\?\\'+str(target))
    target.mkdir(parents=True,exist_ok=True)
    for pattern in ('version-investigation-*/reduction/p-*.json','version-retry-*/version-investigation-*/reduction/p-*.json'):
        for source in root.glob(pattern):
            destination=target/source.name
            if source==destination:continue
            saved=json.loads(source.read_text('utf8'))
            if (source.name!='p-'+saved['identity'][:16]+'.json' or
                    saved['answer_sha256']!=hashlib.sha256(_json(saved['answer']).encode('utf8')).hexdigest()):
                raise ValueError('saved version rollup part changed: '+source.name)
            if destination.exists():
                if json.loads(destination.read_text('utf8'))!=saved:
                    raise ValueError('conflicting saved version rollup part: '+source.name)
            else:shutil.copyfile(source,destination)


def _large_saved_rollup(context,directory,packet,settings,cancelled):
    """Reuse the existing bounded map/reduce writer for large saved answers."""
    from . import summary_llm
    from .summary_llm import _json,render_saved_summary
    from .summary_statistics import evidence_label
    path=directory/'saved-codrax-results.jsonl';labels={};evidence={};count=0
    sources={item['source_id']:item for item in context.manifest.get('sources') or []}
    with path.open('w',encoding='utf8') as stream:
        header=dict(record_kind='header',input_coverage='saved_codrax_answers_and_auxiliary_statistics',
            has_baseline=packet['has_baseline'],overview=packet.get('version_overview'),
            operation_coverage=[dict(operation_id=op['operation_id'],operation=op.get('operation'),
                status=op.get('status'),statistics=op.get('auxiliary_statistics'),
                execution_coverage=op.get('execution_coverage'),
                successful_frames=sum(f.get('status')=='succeeded' for f in op.get('frame_results') or []),
                unavailable_frames=sum(f.get('status')!='succeeded' for f in op.get('frame_results') or []))
                for op in packet['operation_summaries']])
        stream.write(_json(header)+'\n');count+=1
        for operation in packet['operation_summaries']:
            for frame in operation.get('frame_results') or []:
                check_cancelled(cancelled)
                target=frame.get('target_frame') or {};identity=target.get('observation_id')
                text=frame.get('answer_markdown')
                available=frame.get('status')=='succeeded' and isinstance(text,str) and bool(text.strip())
                shared=frame.get('status')=='succeeded' and bool(frame.get('shared_answer_from'))
                row=dict(record_kind='saved_codrax_answer' if available else 'saved_codrax_answer_reference' if shared else 'unavailable_frame_analysis',
                    operation=operation.get('operation'),comparison_id=frame.get('comparison_id'),
                    target_frame=target,baseline_frames=frame.get('baseline_frames'),
                    matching_review=frame.get('matching_review'),status=frame.get('status'),
                    answer_markdown=text if available else '',error=frame.get('error'))
                if frame.get('investigation_id'):
                    row.update(investigation_id=frame['investigation_id'],shared_answer_from=frame.get('shared_answer_from'),
                        investigation_target_ids=frame.get('investigation_target_ids') or [])
                if available or shared:
                    row.update({key:target[key] for key in ('observation_id','source_id','side','thread_id','start_ns','end_ns')})
                    source=sources.get(target['source_id']) or {}
                    scope=dict(target,frame_metrics=dict(vsync_id=target.get('vsync_id')),
                        trace_name=Path(source.get('path') or target['source_id']).name)
                    evidence[identity]=scope
                    labels[identity]=' / '.join(str((operation.get('operation') or {}).get(k) or '') for k in
                        ('app_name','test_scene_name','atom_scene_operation'))+' · '+evidence_label(scope)
                stream.write(_json(row)+'\n');count+=1
    derived=dict(analysis_task='version_investigation_summary',summary_from_operations_only=True,
        run_id=packet['run_id'],has_baseline=packet['has_baseline'],evidence_path=str(path),
        input_sha256=digest(path),input_bytes=path.stat().st_size,input_record_count=count)
    _reuse_saved_rollup_parts(context.run,directory/'reduction')
    report=summary_llm.invoke_summary(settings,directory/'reduction',derived,REPORT_TIMEOUT_SECONDS,cancelled,
        task_name='saved Codrax version rollup')
    display=dict(report['display_answer'],presentation='compact/1',hide_priorities=True,
        has_baseline=packet['has_baseline'])
    import re
    pattern=re.compile('|'.join(re.escape(ref) for ref in sorted(labels,key=len,reverse=True))) if labels else None
    def human(text):return pattern.sub(lambda match:labels[match[0]],text) if pattern else text
    for key in ('summary','other_issues','limitations'):display[key]=human(display[key])
    display['highlights']=[human(text) for text in display['highlights']]
    for issue in display['issues']:
        issue['evidence_labels']=[labels[ref] for ref in issue['evidence_refs']]
        for key in ('title','detail','recommendation'):issue[key]=human(issue[key])
    projected=render_saved_summary(directory/'reduction',display,evidence,operation=False)
    return dict(report,**projected,display_answer=display,synthesis_status='complete',
        generation_mode='bounded_saved_codrax_rollup')


def saved_operation_rollup(result,error):
    """Publish saved operation conclusions when cross-operation synthesis fails.

    This is an explicitly partial index, never a substitute causal investigation.
    Native counts and the existing per-operation report remain untouched.
    """
    from html import escape
    rows=(result['overview'].get('operation_comparison') or {}).get('rows') or []
    sections=[];coverage=[]
    for row in rows:
        analysis=row.get('agent_analysis') or {}
        if not analysis:continue
        label=' / '.join(str(row.get(key) or '') for key in ('app_name','test_scene_name','atom_scene_operation'))
        text=(analysis.get('synthesis') or {}).get('summary') or analysis.get('summary') or analysis.get('conclusion')
        if analysis.get('summary_architecture')=='langchain-framewise-codrax/1':text=analysis.get('conclusion')
        usable=analysis.get('status')=='succeeded' and analysis.get('synthesis_status')!='unavailable' and bool(text)
        coverage.append(dict(operation=label,status='available' if usable else 'unavailable',
            synthesis_status=analysis.get('synthesis_status','complete') if usable else 'unavailable'))
        sections.append('<li><strong>'+escape(label)+'</strong><p>'+escape(str(text) if usable else
            '本操作总结生成失败；已保存的逐帧调查与原生统计仍可查看。')+'</p></li>')
    available=sum(item['status']=='available' for item in coverage)
    if not available:
        return dict(status='failed',schema=SCHEMA,error='version_summary_investigation_failed',
            synthesis_status='unavailable',operation_coverage=coverage,error_type=type(error).__name__)
    notice='跨操作综合生成失败。以下仅汇集已保存的操作结论，未形成新的版本级根因判断；缺失项已标明。'
    return dict(status='succeeded',schema=SCHEMA,synthesis_status='partial',
        generation_mode='saved_operation_rollup',input_coverage='available_saved_operation_summaries',
        operation_coverage=coverage,available_operations=available,unavailable_operations=len(coverage)-available,
        error_type=type(error).__name__,html='<section><h3>版本总结（部分结果）</h3><p>'+notice+'</p><ul>'+''.join(sections)+'</ul></section>')

def add_investigation(context,result,facts,settings,*,cancelled=lambda:False,scans=None,investigations=None):
    """Keep completed operation summaries when version preparation/publication fails."""
    if not _version_scope(context.manifest):return result
    try:
        return _add_investigation(context,result,facts,settings,cancelled=cancelled,scans=scans,investigations=investigations)
    except native_unit.NativeUnitCancelled:raise
    except Exception as error:
        check_cancelled(cancelled)
        LOG.exception('stage=version_investigation status=failed phase=prepare_or_publish')
        return dict(result,overview=dict(result['overview'],agent_version_summary=saved_operation_rollup(result,error)))


def _add_investigation(context,result,facts,settings,*,cancelled=lambda:False,scans=None,investigations=None):
    from .summary_trace_intervals import version_frame_results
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
                synthesis=(row.get('agent_analysis') or {}).get('synthesis'),
                auxiliary_statistics=(row.get('agent_analysis') or {}).get('retained_statistics') or [],
                execution_coverage=(row.get('agent_analysis') or {}).get('comparison_coverage') or {},
                frame_results=version_frame_results((row.get('agent_analysis') or {}).get('frame_comparisons') or []),
                codrax_investigations=(row.get('agent_analysis') or {}).get('codrax_investigations') or []) for row in operation_rows if row.get('agent_analysis')]
    summary_only=(context.manifest.get('config',{}).get('summary_architecture')=='langchain-framewise-codrax/1' or
        any((row.get('agent_analysis') or {}).get('summary_architecture')=='langchain-framewise-codrax/1' for row in operation_rows))
    if summary_only and not summaries:
        from html import escape
        counts=overview.get('version_comparison') or {}
        labels=[('目标丢帧','target_frame_count')]
        if (result.get('report_layout') or {}).get('has_baseline') is not False:
            labels.extend([('基线丢帧','baseline_frame_count'),('原始差值','frame_count_delta')])
        text='；'.join(label+' '+str(counts.get(key,'未提供')) for label,key in labels)
        summary=dict(status='succeeded',schema=SCHEMA,transport='saved-operation-statistics/1',
            generation_mode='no_operation_investigations',input_coverage='saved_operation_statistics_only',
            operation_count=len(operation_rows),investigated_operation_count=0,
            html='<section><h3>调查范围说明</h3><p>本轮没有已保存的操作调查结果，仅展示预分析统计：'+escape(text)+
                '。</p><p>未生成逐帧根因汇总，不能据此判断没有性能问题。</p></section>')
        return dict(result,overview=dict(overview,agent_version_summary=summary))
    comparison={key:value for key,value in (overview.get('operation_comparison') or {}).items() if key!='rows'}
    global_overview=dict(version_comparison=overview.get('version_comparison'),operation_comparison=comparison)
    has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False
    if investigations is not None and has_baseline:
        counts=investigations.execution_coverage()
        counts={k:v for k,v in counts.items() if k!='executions'}
        expected=global_overview.get('version_comparison') or {}
        counts['report_totals_match']=(counts['totals']['target_frames']==expected.get('target_frame_count') and
            counts['totals']['baseline_frames']==expected.get('baseline_frame_count'))
        global_overview['execution_coverage_comparison']=counts
    identity=stable_id('version-investigation',dict(schema=summary_agent.SCHEMA,input_sha256=checksum,
        operations=summaries,overview=global_overview,has_baseline=has_baseline,
        model=model_identity(settings) if settings else None,policy=summary_agent.policy_identity(version=True),
        **(dict(rollup_guide_sha256=digest(Path(__file__).with_name('guides')/'version-operation-summary.md')) if summary_only else {}),
        investigation=investigations.identity() if investigations is not None else None))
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
        if saved['summary'].get('status')=='succeeded' and saved['summary'].get('synthesis_status','complete')=='complete':
            return dict(result,overview=dict(overview,agent_version_summary=saved['summary']))
    packet=dict(schema=summary_agent.SCHEMA,analysis_task='version_investigation_summary',run_id=context.manifest['run_id'],
        evidence_path=str(frozen),input_sha256=checksum,input_bytes=frozen.stat().st_size,input_record_count=count,
        has_baseline=has_baseline,
        version_overview=global_overview,operation_summaries=summaries,summary_from_operations_only=summary_only)
    report=None;error=None
    try:
        if summary_only and len(summary_agent._json(summaries).encode('utf8'))>summary_agent.TOOL_BYTES:
            (directory/'reduction').mkdir(exist_ok=True)
            atomic_json(directory/'request.json',packet,ensure_ascii=False)
            report=_large_saved_rollup(context,directory,packet,settings,cancelled)
        else:
            report=summary_agent.invoke_summary(settings,directory,packet,REPORT_TIMEOUT_SECONDS,cancelled,task_name='version investigation',scans=scans,
                **({'investigations':investigations} if investigations is not None else {}))
        summary=dict(status='succeeded',schema=summary_agent.SCHEMA,transport=report['transport'],
            html=Path(report['html_path']).read_bytes().decode('utf-8'),synthesis=report['answer'],agent_status=report.get('agent_status'),
            generation_mode=report.get('generation_mode'),comparison_scope=report.get('comparison_scope'),
            input_coverage='saved_operation_statistics_and_codrax_results' if summary_only else 'all_saved_frame_records',operation_count=len(operation_rows),
            investigated_operation_count=len(summaries),
            codrax_investigations=report.get('codrax_investigations') or [])
        if summary_only:summary['operation_rollup_policy']=summary_agent.OPERATION_ROLLUP_POLICY
        if report.get('synthesis_status','complete')!='complete':
            summary['synthesis_status']=report['synthesis_status']
        if report.get('synthesis_status')=='unavailable':
            summary=saved_operation_rollup(result,RuntimeError('version investigation unavailable'))
    except native_unit.NativeUnitCancelled:raise
    except Exception as exc:
        check_cancelled(cancelled);error=dict(type=type(exc).__name__,message=str(exc))
        LOG.warning('version investigation failed: %s',exc)
        summary=saved_operation_rollup(result,exc)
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
    from ..analysis.result_formatting import saved_io_objects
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
        if cause.get('root_cause_id')=='io_blocking':
            objects=saved_io_objects(cause)
            if objects:
                value['io_objects']=[{key:obj[key] for key in (
                    'file','file_identity_kind','count','impact_duration_ns','impact_ns','estimated')
                    if key in obj} for obj in objects]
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
    for key in ('operation_alignment','baseline_operation_alignment'):
        if key in page:value[key]=page[key]
        elif key in row:value[key]=row[key]
    value['summary_context']=frame.get('summary_context') or dict(status='unavailable',input_coverage='unknown')
    # Reuse saved paired causes, never observational delta summaries, without
    # transporting large investigation/Trace trees.
    cause_keys=('root_cause','root_cause_id','rank','status','evidence','impact_duration_ns','function',
        'scheduler_state','impact_admission','causal_claim','target_contribution_ns',
        'baseline_contribution_ns','contribution_delta_ns','code_guidance')
    baseline=page.get('baseline')
    if baseline:
        value['baseline']={key:baseline[key] for key in ('vsync_id','trace_name','frame_status','frame_duration_ms',
            'function_name','scheduler_states','scheduler_accounting','scheduler_threads',
            'observation_id','source_id','thread_id','start_ns','end_ns','count') if key in baseline}
        value['baseline']['summary_context']=baseline.get('summary_context') or dict(status='unavailable',input_coverage='unknown')
        if baseline.get('scope'):value['baseline']['scope']=baseline['scope']
        value['baseline']['analysis_results']=_summary_causes(baseline.get('analysis_results') or [])
    value['difference_results']=[{key:c[key] for key in cause_keys if key in c}
        for c in page.get('difference_results') or []]
    value['difference_investigation']=page.get('difference_investigation')
    return value


def _version_scope(manifest):
    """Version synthesis requires business scope, not an implementation choice."""
    config=manifest.get('config',{})
    return (config.get('report_summary_scope')=='version' or
        (config.get('prepared_local_tools') or {}).get('source_kind')=='version' or any(
        source.get('acquisition_ref') or source.get('acquired_ref') for source in manifest.get('sources',[])))


def _eligible(manifest,result):
    if result.get('kind')=='startup':return False
    if result.get('kind')=='fence-gap':return True
    if not result.get('frame_card_schema'):return False
    config=manifest.get('config',{})
    if config.get('summary_architecture')=='langchain-framewise-codrax/1' and (result.get('overview',{}).get('operation_comparison') or {}).get('status')=='available':return True
    return _version_scope(manifest)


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
    if manifest.get('config',{}).get('analysis_intensity')=='low':return result
    if not _eligible(manifest,result):return result
    if result.get('kind')!='fence-gap' and not _version_scope(manifest):return result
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
