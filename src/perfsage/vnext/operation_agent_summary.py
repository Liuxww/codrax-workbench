"""Bounded operation investigations followed by reuse-first version synthesis."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from contextlib import ExitStack
from html.parser import HTMLParser
from pathlib import Path
from threading import Event
import json
import logging
import os
import re
import tempfile

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from . import version_summary
from .summary_llm import ISSUE_IMPACT_TABLE_STYLE,REPORT_TIMEOUT_SECONDS,model_settings,model_identity
from .summary_agent import invoke_summary,policy_identity
from .artifact_io import write_text_chunks
from .contracts import stable_id
from .execution_control import check_cancelled
from .importer import digest
from .operation_count_projection import operation_key

SCHEMA='operation-agent-summary/17-startup-state-comparison'
LOG=logging.getLogger(__name__)


def select(overview,*,has_baseline=True):
    comparison=overview.get('operation_comparison') or {}
    if comparison.get('status')!='available':return []
    metric='frame_count_delta' if has_baseline else 'target_count'
    rows=[row for row in comparison.get('rows',[]) if (row.get(metric) or 0)>0]
    rows.sort(key=lambda r:(-r[metric],r['baseline_count'] if has_baseline else 0,r['app_name'],r['test_scene_name'],r['atom_scene_operation']))
    limit=min(5,len(rows))
    version_delta=(overview.get('version_comparison') or {}).get('frame_count_delta')
    if has_baseline and version_delta is not None and version_delta>0:
        cumulative=sum(row[metric] for row in rows[:limit])
        while limit<len(rows) and cumulative<=version_delta:
            cumulative+=rows[limit][metric]
            limit+=1
    fields=('app_name','test_scene_name','atom_scene_operation','target_count')
    if has_baseline:fields+=('baseline_count','frame_count_delta')
    return [dict({key:row[key] for key in fields},
        **({'startup_state_comparison':row['startup_state_comparison']} if row.get('startup_state_comparison') else {}),
        **({} if has_baseline else dict(has_baseline=False)),
        operation_id=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation'])),rank=i+1,
        count_comparison_available=bool(comparison.get('count_comparison_available')),
        comparison_scope=('complete_version' if has_baseline else 'single_version') if comparison.get('count_comparison_available') else 'observed_records_only')
        for i,row in enumerate(rows[:limit])]


def _clean(overview):
    clean={key:value for key,value in overview.items() if key!='agent_version_summary'}
    comparison=clean.get('operation_comparison')
    if comparison:
        clean['operation_comparison']={key:value for key,value in comparison.items() if key!='agent_analysis_enabled'}
        clean['operation_comparison']['rows']=[{key:value for key,value in row.items() if key!='agent_analysis'} for row in comparison['rows']]
    return clean


def _attach(result,selected,analyses):
    overview=result['overview'];comparison=overview.get('operation_comparison')
    if not comparison:return result
    ranks={row['operation_id']:row['rank'] for row in selected};rows=[]
    for row in comparison['rows']:
        key=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
        clean={k:v for k,v in row.items() if k!='agent_analysis'}
        if key in ranks:clean['agent_analysis']=dict(analyses.get(key) or dict(status='failed'),rank=ranks[key])
        rows.append(clean)
    return dict(result,overview=dict(overview,operation_comparison=dict(comparison,rows=rows,agent_analysis_enabled=True)))


def _prepare(context,result,selected,check,*,include_version=False):
    root=context.run/'operation-summaries';root.mkdir(parents=True,exist_ok=True)
    records=result['findings'];summary=getattr(records,'summary_records',None)
    names={source['source_id']:str(source.get('capture_name') or source.get('path') or '').replace('\\','/').rsplit('/',1)[-1]
        for source in result.get('sources',context.manifest.get('sources',[])) if source.get('source_id')}
    with ExitStack() as stack:
        streams={row['operation_id']:stack.enter_context(tempfile.TemporaryFile(mode='w+t',encoding='utf-8',newline='\n',dir=root)) for row in selected}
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
            streams[row['operation_id']].write(json.dumps(dict(record_kind='header',schema=SCHEMA,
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
                streams[key].write(line);counts[key]+=1
        paths={}
        for key,stream in streams.items():
            check();stream.seek(0);path=root/('input-'+key+'.jsonl')
            write_text_chunks(path,lambda stream=stream:iter(stream));paths[key]=(path,counts[key])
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
    return dict(status='succeeded',title='操作丢帧总结' if (report.get('display_answer') or {}).get('has_baseline') is False else '操作劣化对比',conclusion=text,html=html,issues=(report.get('display_answer') or answer or {}).get('issues') or [])


def _run(context,operation,path,count,config,stopped,scans=None):
    check=lambda:check_cancelled(stopped)
    check();checksum=digest(path)
    has_baseline=operation.get('has_baseline',True)
    identity=stable_id('operation-summary',dict(schema=SCHEMA,input_sha256=checksum,model=model_identity(config),policy=policy_identity()))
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
            return analysis
    packet=dict(schema=SCHEMA,analysis_task='operation_degradation_comparison' if has_baseline else 'operation_jank_summary',run_id=context.manifest['run_id'],
        operation={key:value for key,value in operation.items() if key!='rank'},evidence_path=str(frozen),
        input_delivery='inline_jsonl',
        effective_timeout_seconds=REPORT_TIMEOUT_SECONDS,
        input_bytes=frozen.stat().st_size,input_record_count=count,input_sha256=checksum)
    report=None;error=None
    try:
        from .phase_progress import PhaseProgress
        with PhaseProgress('operation_agent_summary',heartbeat_seconds=None,operation_id=operation['operation_id'],endpoint=config['endpoints'][0]['id']):
            report=invoke_summary(config,directory,packet,REPORT_TIMEOUT_SECONDS,stopped,task_name='operation comparison' if has_baseline else 'operation summary',scans=scans)
        if digest(frozen)!=checksum:raise ValueError('operation input changed during agent execution')
        analysis=dict(_analysis(report,directory),transport=report.get('transport','evidence-summary-agent/1'),
            synthesis=report.get('answer') or {},summary=(report.get('display_answer') or {}).get('summary'))
        if report.get('synthesis_status','complete')!='complete':
            analysis['synthesis_status']=report['synthesis_status']
    except native_unit.NativeUnitCancelled:raise
    except Exception as exc:
        check();analysis=dict(status='failed');error=dict(type=type(exc).__name__,message=str(exc))
        LOG.warning('operation summary failed: %s',exc)
    with context.publication_guard():
        check();atomic_json(marker,dict(identity=identity,report=report,analysis=analysis,error=error),ensure_ascii=False,allow_nan=False)
    return analysis


def add_summaries(context,result,*,cancelled=lambda:False):
    """Optional narratives cannot prevent publication of the native report."""
    from .run_control import cancellation_requested
    def check():check_cancelled(lambda:cancelled() or cancellation_requested(context.run))
    try:
        check()
        return _add_summaries(context,result,cancelled=cancelled)
    except native_unit.NativeUnitCancelled:raise
    except Exception as error:
        check()
        LOG.exception('stage=report_summary status=failed phase=prepare_or_publish')
        overview=_clean(result['overview'])
        return dict(result,overview=dict(overview,agent_version_summary=dict(status='failed',
            error_type=type(error).__name__,error=str(error))))


def _add_summaries(context,result,*,cancelled=lambda:False):
    if not version_summary._eligible(context.manifest,result) or result.get('kind')=='fence-gap':
        return version_summary.add_summary(context,result,cancelled=cancelled)
    selected=select(result['overview'],has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False)
    base=dict(result,overview=_clean(result['overview']))
    try:config=model_settings(context)
    except Exception:
        return dict(base,overview=dict(_attach(base,selected,{})['overview'],
            agent_version_summary=dict(status='failed',error='summary_model_unavailable')))
    stop=Event()
    from .run_control import cancellation_requested
    def stopped():return stop.is_set() or cancelled() or cancellation_requested(context.run)
    check=lambda:check_cancelled(stopped)
    paths,version_facts=_prepare(context,base,selected,check,include_version=True)
    analyses={}
    from .summary_scan import SummaryFrameScans
    scans=SummaryFrameScans(context.manifest.get('sources',[]),context.manifest.get('config',{}))
    pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='report-summary')
    futures={}
    try:
        for operation in selected:
            path,count=paths[operation['operation_id']]
            futures[pool.submit(_run,context,operation,path,count,config,stopped,scans)]=operation
        for future in as_completed(futures):
            operation=futures[future]
            try:
                analyses[operation['operation_id']]=future.result()
            except native_unit.NativeUnitCancelled:
                stop.set();raise
            except Exception as exc:
                LOG.warning('operation summary unavailable: %s',exc);analyses[operation['operation_id']]=dict(status='failed')
        check()
        return version_summary.add_investigation(context,_attach(base,selected,analyses),version_facts,config,cancelled=stopped,scans=scans)
    finally:
        stop.set()
        for future in futures:future.cancel()
        pool.shutdown(wait=True)
        scans.close()
