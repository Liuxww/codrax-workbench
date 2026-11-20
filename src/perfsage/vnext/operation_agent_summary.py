"""Bounded operation investigations followed by reuse-first version synthesis."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from collections import OrderedDict
from contextlib import ExitStack
from html.parser import HTMLParser
from pathlib import Path
from threading import Event,RLock
import json
import logging
import os
import re
import tempfile

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from . import version_summary
from .summary_llm import ISSUE_IMPACT_TABLE_STYLE,OPERATION_TIMEOUT_SECONDS as REPORT_TIMEOUT_SECONDS,model_settings,model_identity
from .summary_agent import invoke_summary,policy_identity
from .artifact_io import write_text_chunks
from .contracts import stable_id
from .execution_control import check_cancelled
from .importer import digest
from .operation_count_projection import operation_key

SCHEMA='operation-agent-summary/21-strict-correspondence'
LOG=logging.getLogger(__name__)


def select(overview,*,has_baseline=True,intensity='medium',statistics_only=False):
    comparison=overview.get('operation_comparison') or {}
    if comparison.get('status')!='available':return []
    metric='frame_count_delta' if has_baseline else 'target_count'
    rows=comparison.get('rows',[])
    if not statistics_only:
        rows=sorted((row for row in rows if (row.get(metric) or 0)>0),
            key=lambda r:(-r[metric],r['baseline_count'] if has_baseline else 0,r['app_name'],r['test_scene_name'],r['atom_scene_operation']))
        limit=len(rows) if intensity=='high' else min(5,len(rows))
        version_delta=(overview.get('version_comparison') or {}).get('frame_count_delta')
        if has_baseline and version_delta is not None and version_delta>0:
            cumulative=sum(row[metric] for row in rows[:limit])
            while limit<len(rows) and cumulative<=version_delta:
                cumulative+=rows[limit][metric]
                limit+=1
        rows=rows[:limit]
    fields=('app_name','test_scene_name','atom_scene_operation','target_count')
    if has_baseline:fields+=('baseline_count','frame_count_delta')
    return [dict({key:row[key] for key in fields},
        **({'startup_state_comparison':row['startup_state_comparison']} if row.get('startup_state_comparison') else {}),
        **({} if has_baseline else dict(has_baseline=False)),
        operation_id=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation'])),rank=i+1,
        count_comparison_available=bool(comparison.get('count_comparison_available')),
        comparison_scope=('complete_version' if has_baseline else 'single_version') if comparison.get('count_comparison_available') else 'observed_records_only')
        for i,row in enumerate(rows)]


def _clean(overview):
    clean={key:value for key,value in overview.items() if key!='agent_version_summary'}
    comparison=clean.get('operation_comparison')
    if comparison:
        clean['operation_comparison']={key:value for key,value in comparison.items() if key!='agent_analysis_enabled'}
        clean['operation_comparison']['rows']=[{key:value for key,value in row.items()
            if key not in ('agent_analysis','operation_statistics','operation_evidence')} for row in comparison['rows']]
    return clean


def _attach(result,selected,analyses,*,revise=False):
    overview=result['overview'];comparison=overview.get('operation_comparison')
    if not comparison:return result
    if revise:
        from .operation_ledger import revise_summary
    ranks={row['operation_id']:row['rank'] for row in selected};rows=[]
    for row in comparison['rows']:
        key=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
        clean={k:v for k,v in row.items() if k!='agent_analysis'}
        if key in ranks:clean['agent_analysis']=dict(analyses.get(key) or dict(status='pending'),rank=ranks[key])
        analysis=clean.get('agent_analysis') or {}
        evidence=clean.get('operation_evidence')
        if revise and evidence and evidence.get('summary_html'):
            summary=revise_summary(evidence['summary_html'],analysis.get('frame_comparisons') or ())
            if summary!=evidence['summary_html']:
                clean['operation_evidence']=dict(evidence,summary_html=summary,summary_revision=2)
        if analysis.get('summary_architecture')=='langchain-framewise-codrax/1' and analysis.get('html'):
            clean.pop('operation_statistics',None)
        rows.append(clean)
    return dict(result,overview=dict(overview,operation_comparison=dict(comparison,rows=rows,agent_analysis_enabled=True)))


def pending_summary_snapshot(result,configuration):
    """Mark only scheduled operations in a transient publication projection."""
    if configuration.get('summary_architecture')!='langchain-framewise-codrax/1' or configuration.get('analysis_intensity')=='low':return result
    overview=result.get('overview') or {};comparison=overview.get('operation_comparison') or {}
    selected=select(overview,has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False,
        intensity=configuration.get('analysis_intensity','medium'))
    identities={row['operation_id'] for row in selected};rows=[]
    for row in comparison.get('rows') or []:
        identity=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
        rows.append(dict(row,agent_analysis=dict(status='pending',generation_in_progress=True))
            if identity in identities and not row.get('agent_analysis') else row)
    return dict(result,overview=dict(overview,operation_comparison=dict(comparison,rows=rows))) if identities else result


def _prepare(context,result,selected,check,*,include_version=False,root=None):
    root=context.run/'operation-summaries' if root is None else Path(root)
    root.mkdir(parents=True,exist_ok=True)
    records=result['findings'];summary=getattr(records,'summary_records',None)
    names={source['source_id']:str(source.get('capture_name') or source.get('path') or '').replace('\\','/').rsplit('/',1)[-1]
        for source in result.get('sources',context.manifest.get('sources',[])) if source.get('source_id')}
    with ExitStack() as stack:
        scratch=Path(stack.enter_context(tempfile.TemporaryDirectory(dir=root)))
        streams={row['operation_id']:scratch/(row['operation_id']+'.jsonl') for row in selected}
        opened=OrderedDict()
        def close_streams():
            while opened:opened.popitem(last=False)[1].close()
        stack.callback(close_streams)
        def stream_for(key):
            # High intensity can select every operation. Bound descriptors while
            # preserving one pass over saved facts and their original order.
            stream=opened.pop(key,None)
            if stream is None:
                if len(opened)>=32:opened.popitem(last=False)[1].close()
                stream=streams[key].open('a',encoding='utf-8',newline='\n')
            opened[key]=stream
            return stream
        version=stack.enter_context(tempfile.TemporaryFile(mode='w+t',encoding='utf-8',newline='\n',dir=root)) if include_version else None
        version_count=1
        if version:
            version.write(json.dumps(dict(record_kind='header',schema=SCHEMA,analysis_status=result.get('status'),
                coverage=result.get('coverage'),analysis_fingerprint=result['analysis_fingerprint'],
                operations=[dict({key:value for key,value in row.items() if key not in ('agent_analysis',)},
                    operation_id=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation'])))
                    for row in (result['overview'].get('operation_comparison') or {}).get('rows',[])]),ensure_ascii=False)+'\n')
        counts={key:1 for key in streams}
        for row in selected:
            operation={key:value for key,value in row.items() if key!='rank'}
            stream_for(row['operation_id']).write(json.dumps(dict(record_kind='header',schema=SCHEMA,
                operation=operation,analysis_status=result.get('status'),coverage=result.get('coverage'),
                analysis_fingerprint=result['analysis_fingerprint']),ensure_ascii=False)+'\n')
        for row in summary() if summary else records:
            check()
            key=stable_id('operation',operation_key(row))
            if key not in streams and version is None:continue
            value=version_summary._frame(row);app,case,operation=operation_key(row)
            if names.get(row.get('source_id')):value['trace_name']=names[row['source_id']]
            baseline=value.get('baseline') or {}
            if names.get(baseline.get('source_id')):baseline['trace_name']=names[baseline['source_id']]
            value.update(application=app,test_case=case,operation=operation,operation_id=key)
            line=json.dumps(value,ensure_ascii=False,allow_nan=False)+'\n'
            if version:
                version.write(line);version_count+=1
            if key in streams:
                stream_for(key).write(line);counts[key]+=1
        paths={}
        close_streams()
        for key,temporary in streams.items():
            check();path=root/('input-'+key+'.jsonl')
            with temporary.open(encoding='utf-8') as stream:
                write_text_chunks(path,lambda:iter(stream))
            paths[key]=(path,counts[key])
        if version:
            check();version.seek(0);version_path=root/'version-input.jsonl'
            write_text_chunks(version_path,lambda:iter(version))
    return (paths,(version_path,version_count)) if include_version else paths


class _Paragraphs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True);self.skip=0;self.current=None;self.paragraphs=[];self.text=[]
    def handle_starttag(self,tag,attrs):
        if tag in ('head','style','script'):self.skip+=1
        if not self.skip and tag=='p':self.current=[]
    def handle_data(self,data):
        if not self.skip:
            self.text.append(data)
            if self.current is not None:self.current.append(data)
    def handle_endtag(self,tag):
        if tag=='p' and self.current is not None:
            value=re.sub(r'\s+',' ',''.join(self.current)).strip()
            if value:self.paragraphs.append(value)
            self.current=None
        if tag in ('head','style','script') and self.skip:self.skip-=1


def _analysis(report,directory):
    if report.get('transport') == 'codrax-original-summary/1':
        return dict(status='succeeded', title='操作对应情况' if report.get('generation_mode')=='deterministic_no_correspondence' else '操作丢帧总结' if (report.get('display_answer') or {}).get('has_baseline') is False else '操作劣化对比',
            conclusion='原始根因统计与 agent 分析', html=Path(report['html_path']).read_bytes().decode('utf-8'),
            issues=(report.get('display_answer') or {}).get('issues') or [], agent_status=report.get('agent_status'),
            generation_mode=report.get('generation_mode'),comparison_scope=report.get('comparison_scope'),
            frame_comparisons=report.get('frame_comparisons') or [],
            frame_comparison_diagnostics=report.get('frame_comparison_diagnostics') or [])
    from perfsage.startup_report_projection import without_request_html
    html=without_request_html(Path(report['html_path']).read_text(encoding='utf-8-sig'))
    parser=_Paragraphs();parser.feed(html);parser.close()
    text=next(iter(parser.paragraphs),re.sub(r'\s+',' ',''.join(parser.text)).strip())
    if not text or str(directory.parent).replace('\\','/').casefold() in text.replace('\\','/').casefold():
        raise ValueError('operation agent did not produce a public answer')
    answer=report.get('answer')
    # Older completed direct reports already have a structured response receipt.
    # Reproject it without another model request; legacy HTML keeps its conclusion.
    response=directory/'response.json'
    if answer is None and response.is_file():answer=json.loads(response.read_text('utf-8'))['answer']
    value=dict(status='succeeded',title='操作丢帧总结' if (report.get('display_answer') or {}).get('has_baseline') is False else '操作劣化对比',conclusion=text,html=html,issues=(report.get('display_answer') or answer or {}).get('issues') or [])
    if report.get('summary_architecture')=='langchain-framewise-codrax/1':
        value.update(summary_architecture=report['summary_architecture'],frame_comparisons=report.get('frame_comparisons') or [])
        value['comparison_coverage']=report.get('comparison_coverage') or {}
        value['retained_statistics']=report.get('retained_statistics') or []
        value['generation_in_progress']=report.get('generation_in_progress') is True
        frames=value['frame_comparisons']
        ready=sum(bool(row.get('answer_markdown')) for row in frames)
        failed=sum(row.get('status') in ('failed','timed_out') for row in frames)
        value['auxiliary_conclusion']=text
        intervals={frame['investigation_id']:frame for frame in frames if frame.get('investigation_id')}
        if intervals:
            ready_intervals=sum(bool(frame.get('answer_markdown')) for frame in intervals.values())
            value['conclusion']='Codrax 区间调查：已回收 %d/%d 份区间结论，覆盖 %d/%d 个目标帧，%d 帧调查失败；区间原文为主要分析内容，快速分析与原生统计仅作辅助。'%(ready_intervals,len(intervals),ready,len(frames),failed)
        else:value['conclusion']='Codrax 逐帧调查：已回收 %d/%d 份原始结论，%d 帧分析失败；逐帧原文为主要分析内容，快速分析与原生统计仅作辅助。'%(ready,len(frames),failed)
    return value


def _run(context,operation,path,count,config,stopped,scans=None,investigations=None,on_progress=None):
    check=lambda:check_cancelled(stopped)
    check();checksum=digest(path)
    has_baseline=operation.get('has_baseline',True)
    from .summary_framewise import ARCHITECTURE,FRAME_PROMPT_VERSION
    framewise=context.manifest.get('config',{}).get('summary_architecture')==ARCHITECTURE
    strategy=dict(architecture=ARCHITECTURE,prompt_version=FRAME_PROMPT_VERSION,
        matching_review='skipped_native/1',
        guides=[digest(Path(__file__).with_name('guides')/name) for name in ('trace-difference-request.md','single-trace-interval-request.md')]) if framewise else None
    identity=stable_id('operation-summary',dict(schema=SCHEMA,input_sha256=checksum,model=model_identity(config) if config else None,policy=policy_identity(),
        **(dict(strategy=strategy) if strategy else {}),
        investigation=investigations.identity() if investigations is not None else None))
    directory=path.parent/identity;directory.mkdir(parents=True,exist_ok=True)
    marker=directory/'completed.json';frozen=directory/'input.jsonl'
    if frozen.exists() and digest(frozen)!=checksum:raise ValueError('operation frozen input changed')
    os.replace(str(path),str(frozen))
    if marker.is_file():
        saved=json.loads(marker.read_text('utf-8'))
        if saved['identity']!=identity:raise ValueError('operation summary identity changed')
        report=saved.get('report')
        if report and any(digest(report[key+'_path'])!=report[key+'_sha256'] for key in ('html','markdown')):
            raise ValueError('operation saved report changed')
        analysis=saved['analysis']
        if report and 'issues' not in analysis:analysis=dict(analysis,**_analysis(report,directory))
        html=analysis.get('html') or ''
        # Publish older direct summaries with the current table style, keeping the saved receipt intact.
        if '<table><thead><tr><th>问题</th>' in html and ISSUE_IMPACT_TABLE_STYLE not in html:
            analysis=dict(analysis,html=html.replace('</style>','</style>'+ISSUE_IMPACT_TABLE_STYLE,1))
        if analysis.get('status')=='succeeded' and analysis.get('synthesis_status','complete')=='complete':
            coverage=analysis.get('comparison_coverage') or {}
            if framewise and coverage.get('common_executions')==0 and 'comparable_frame_count_delta' in coverage:
                from .summary_framewise import reproject_saved_operation
                with tempfile.TemporaryDirectory(dir=directory,prefix='coverage-projection-') as projection:
                    return reproject_saved_operation(projection,context.manifest,analysis,cancelled=stopped)
            return analysis
    packet=dict(schema=SCHEMA,analysis_task='operation_degradation_comparison' if has_baseline else 'operation_jank_summary',run_id=context.manifest['run_id'],
        operation={key:value for key,value in operation.items() if key!='rank'},evidence_path=str(frozen),
        input_delivery='inline_jsonl',
        effective_timeout_seconds=REPORT_TIMEOUT_SECONDS,
        input_bytes=frozen.stat().st_size,input_record_count=count,input_sha256=checksum)
    report=None;error=None
    try:
        if framewise:
            from .summary_framewise import FramewisePlan
            from .codrax_runner import validate_config
            endpoints=validate_config(dict(context.manifest['config'].get('codrax') or {},enabled=True))['executables']
            investigations=FramewisePlan(directory,context.manifest,operation,frozen,endpoints)
            investigations.matching_review_enabled=False
            investigations.source_inputs=getattr(scans,'source_inputs',None)
            packet['summary_architecture']=ARCHITECTURE
            if on_progress is not None:
                def observe(report):
                    partial=dict(_analysis(report,Path(report['html_path']).parent),transport=report['transport'],
                        synthesis={},synthesis_status='partial',codrax_investigations=report['codrax_investigations'])
                    on_progress(partial)
                investigations.report_observer=observe
        from .phase_progress import PhaseProgress
        with PhaseProgress('operation_agent_summary',heartbeat_seconds=None,operation_id=operation['operation_id'],endpoint=config['endpoints'][0]['id'] if config else 'codrax'):
            report=invoke_summary(config,directory,packet,REPORT_TIMEOUT_SECONDS,stopped,task_name='operation comparison' if has_baseline else 'operation summary',scans=scans,
                **({'investigations':investigations} if investigations is not None else {}))
        if digest(frozen)!=checksum:raise ValueError('operation input changed during agent execution')
        analysis=dict(_analysis(report,directory),transport=report.get('transport','evidence-summary-agent/1'),
            synthesis=report.get('answer') or {},summary=(report.get('display_answer') or {}).get('summary'),
            codrax_investigations=report.get('codrax_investigations') or [],
            saved_input_path=str(frozen),saved_input_sha256=checksum)
        if report.get('synthesis_status','complete')!='complete':
            analysis['synthesis_status']=report['synthesis_status']
    except native_unit.NativeUnitCancelled:raise
    except Exception as exc:
        check();analysis=dict(status='failed');error=dict(type=type(exc).__name__,message=str(exc))
        LOG.warning('operation summary failed: %s',exc)
    with context.publication_guard():
        check();atomic_json(marker,dict(identity=identity,report=report,analysis=analysis,error=error),ensure_ascii=False,allow_nan=False)
    return analysis


def add_summaries(context,result,*,cancelled=lambda:False,on_progress=None,statistics_only=False):
    """Optional narratives cannot prevent publication of the native report."""
    from .run_control import cancellation_requested
    statistics_only=statistics_only or context.manifest.get('config',{}).get('analysis_intensity')=='low'
    def check():check_cancelled(lambda:cancelled() or cancellation_requested(context.run))
    try:
        check()
        if statistics_only:
            base=dict(result,overview=_clean(result['overview']))
            operations=select(base['overview'],has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False,
                statistics_only=True)
            if not operations:return base
            return _attach_statistics(context,base,operations,_prepare(context,base,operations,check),check)
        return _add_summaries(context,result,cancelled=cancelled,on_progress=on_progress)
    except native_unit.NativeUnitCancelled:raise
    except Exception as error:
        check()
        LOG.exception('stage=report_summary status=failed phase=prepare_or_publish')
        overview=_clean(result['overview'])
        if statistics_only:return dict(result,overview=overview)
        if result.get('kind')!='fence-gap' and not version_summary._version_scope(context.manifest):
            selected=select(overview,has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False,
                intensity=context.manifest.get('config',{}).get('analysis_intensity','medium'))
            return _attach(dict(result,overview=overview),selected,
                {row['operation_id']:dict(status='failed',error_type=type(error).__name__,error=str(error)) for row in selected})
        return dict(result,overview=dict(overview,agent_version_summary=dict(status='failed',
            error_type=type(error).__name__,error=str(error))))


def _attach_statistics(context,result,operations,paths,check,*,investigate=False,allow_trace=True):
    from .summary_framewise import FramewisePlan,assemble_framewise
    from .operation_evidence import compare
    from . import operation_ledger
    if not operations:return result
    statistics={}
    evidence={}
    ledgers={}
    summary_facts={}
    for operation in operations:
        check()
        identity=operation['operation_id'];path,_=paths[identity]
        try:
            directory=path.parent/('statistics-'+identity);directory.mkdir(exist_ok=True)
            plan=FramewisePlan(directory,context.manifest,operation,path,[]);plan.investigation_scope='statistics_only'
            if operation.get('has_baseline',True):
                plan.use_native_matching(persist=False)
            report=assemble_framewise(directory,dict(answer={},display_answer={}),{},[],plan,True,None,'','')
            statistics[identity]=dict(html=Path(report['html_path']).read_text('utf-8'),
                comparison_coverage=report['comparison_coverage'],retained_statistics=report['retained_statistics'])
            summary_facts[identity]=dict(operation=operation,coverage=report['comparison_coverage'],
                saved_frames=operation_ledger.saved_summary_frames(plan))
            if investigate and (operation.get('frame_count_delta') or 0)>0:
                packet=operation_ledger.build(context,plan,operation,check)
                if packet is not None:
                    ledger_path=directory/'operation-evidence-ledger.json'
                    check()
                    atomic_json(ledger_path,packet,ensure_ascii=False,allow_nan=False)
                    ledgers[identity]=(ledger_path,packet['test'])
            comparison=compare(context,plan,operation,check,allow_trace=allow_trace)
            if comparison is not None:
                evidence[identity]=comparison
        except native_unit.NativeUnitCancelled:raise
        except Exception:
            check();LOG.exception('stage=operation_statistics status=failed operation_id=%s',identity)
    operation_ledger.adjust_tests([dict(test=test) for _,test in ledgers.values()])
    for identity,(path,test) in ledgers.items():
        check()
        with path.open(encoding='utf-8') as stream:
            packet=json.load(stream)
        if packet['test']!=test:
            packet['test']=test
            atomic_json(path,packet,ensure_ascii=False,allow_nan=False)
        saved=evidence.setdefault(identity,{})
        saved['summary_html'],saved['details_html']=operation_ledger.render_sections(
            packet,preanalysis_statistics=statistics[identity]['retained_statistics'],**summary_facts[identity])
        saved['ledger']=dict(schema=packet['schema'],
                             path=path.relative_to(context.run).as_posix(),
                             reconciliation=packet['reconciliation'],test=packet['test'],
                             trace_reads=packet['trace_reads'])
    for identity,statistic in statistics.items():
        if identity not in ledgers:
            saved=evidence.setdefault(identity,{})
            saved['summary_html'], saved['details_html']=operation_ledger.render_sections(
                preanalysis_statistics=statistic['retained_statistics'],**summary_facts[identity])
    overview=result['overview'];comparison=overview['operation_comparison'];rows=[]
    for row in comparison['rows']:
        identity=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
        if identity in statistics:row=dict(row,operation_statistics=statistics[identity])
        if identity in evidence:row=dict(row,operation_evidence=evidence[identity])
        rows.append(row)
    return dict(result,overview=dict(overview,operation_comparison=dict(comparison,rows=rows)))


def _add_summaries(context,result,*,cancelled=lambda:False,on_progress=None):
    if not version_summary._eligible(context.manifest,result) or result.get('kind')=='fence-gap':
        return version_summary.add_summary(context,result,cancelled=cancelled)
    has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False
    selected=select(result['overview'],has_baseline=has_baseline,
        intensity=context.manifest.get('config',{}).get('analysis_intensity','medium'))
    base=dict(result,overview=_clean(result['overview']))
    version_requested=version_summary._version_scope(context.manifest)
    from .summary_framewise import ARCHITECTURE
    framewise=context.manifest.get('config',{}).get('summary_architecture')==ARCHITECTURE
    operations=select(base['overview'],has_baseline=has_baseline,statistics_only=True) if framewise else []
    inputs={row['operation_id']:row for row in operations}
    inputs.update((row['operation_id'],row) for row in selected)
    # Missing model configuration must not discard deterministic statistics or
    # completed Codrax results; downstream failures remain explicit receipts.
    try:config=model_settings(context)
    except Exception:config=None
    if not framewise and config is None and not selected:
        if not version_requested:return base
        return dict(base,overview=dict(base['overview'],agent_version_summary=dict(status='failed',
            error='summary_model_unavailable',synthesis_status='unavailable')))
    stop=Event()
    from .run_control import cancellation_requested
    def stopped():return stop.is_set() or cancelled() or cancellation_requested(context.run)
    check=lambda:check_cancelled(stopped)
    if version_requested:
        paths,version_facts=_prepare(context,base,inputs.values(),check,include_version=True)
    else:
        paths=_prepare(context,base,inputs.values(),check);version_facts=None
    initial_investigation=has_baseline and framewise
    base=_attach_statistics(context,base,operations,paths,check,
        investigate=initial_investigation,allow_trace=not initial_investigation)
    analyses={}
    publication_lock=RLock();completed_operations=set()
    def publish_progress(snapshot=None):
        if on_progress is None:return True
        if snapshot is None:snapshot=_attach(base,selected,dict(analyses))
        try:return on_progress(snapshot,finished=len(completed_operations),total=len(selected)) is not False
        except native_unit.NativeUnitCancelled:raise
        except Exception:
            check();LOG.exception('stage=summary_refresh status=deferred')
            return False
    def observe_operation(operation,analysis):
        with publication_lock:
            analyses[operation['operation_id']]=analysis
            publish_progress()
    if framewise and not publish_progress() and initial_investigation:
        return base
    from .summary_scan import SummaryFrameScans
    scans=SummaryFrameScans(context.manifest.get('sources',[]),context.manifest.get('config',{}))
    from .summary_sources import SummarySourceInputs
    scans.source_inputs=SummarySourceInputs(context.run,context.manifest,getattr(context,'source_lifecycle',None))
    from .summary_codrax import CodraxSummaryInvestigations
    investigations=None if framewise else CodraxSummaryInvestigations(context.run,context.manifest,version_facts[0],selected,
        result.get('sources') or [],stopped,has_baseline=has_baseline)
    from perfsage.codrax_capacity import endpoint_pool_capacity
    from .codrax_runner import validate_config
    try:
        endpoints=validate_config(dict(context.manifest['config'].get('codrax') or {},enabled=False))['executables']
        slots=endpoint_pool_capacity(endpoints)
    except (ValueError,TypeError,OSError):
        # Keep configuration failures inside the existing per-operation result
        # path so saved statistics and the version report can still publish.
        slots=0
    concurrency=max(1,min(len(selected),slots))
    LOG.info('stage=operation_summary_admission operations=%d codrax_slots=%d concurrency=%d',
        len(selected),slots,concurrency)
    pool=ThreadPoolExecutor(max_workers=concurrency,thread_name_prefix='report-summary')
    futures={}
    try:
        for operation in selected:
            path,count=paths[operation['operation_id']]
            kwargs=dict(on_progress=lambda analysis,op=operation:observe_operation(op,analysis)) if framewise and on_progress is not None else {}
            futures[pool.submit(_run,context,operation,path,count,config,stopped,scans,investigations,**kwargs)]=operation
        for future in as_completed(futures):
            operation=futures[future]
            try:
                analysis=future.result()
            except native_unit.NativeUnitCancelled:
                stop.set();raise
            except Exception as exc:
                LOG.warning('operation summary unavailable: %s',exc);analysis=dict(status='failed')
            with publication_lock:
                analyses[operation['operation_id']]=analysis
                completed_operations.add(operation['operation_id'])
                publish_progress()
        check()
        combined=_attach(base,selected,analyses,revise=framewise)
        if not version_requested:return combined
        if any((row.get('operation_evidence') or {}).get('summary_revision')==2
               for row in combined['overview']['operation_comparison']['rows']):
            publish_progress(combined)
        try:
            return version_summary.add_investigation(context,combined,version_facts,config,cancelled=stopped,
                scans=None if framewise else scans,investigations=investigations)
        except native_unit.NativeUnitCancelled:raise
        except Exception as error:
            check();LOG.exception('stage=version_summary status=failed')
            return dict(combined,overview=dict(combined['overview'],agent_version_summary=dict(status='failed',
                error_type=type(error).__name__,error=str(error))))
    finally:
        stop.set()
        for future in futures:future.cancel()
        pool.shutdown(wait=True)
        scans.close()
        if investigations is not None:investigations.close()
