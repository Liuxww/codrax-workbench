"""Bounded operation investigations followed by reuse-first version synthesis."""
from .run_pipeline import summary_directory, summary_worker
from concurrent.futures import ThreadPoolExecutor,as_completed
from collections import OrderedDict, defaultdict
from contextlib import ExitStack
from html.parser import HTMLParser
from itertools import groupby
from pathlib import Path
from threading import Event,RLock
import json
import logging
import os
import re
import tempfile
from time import monotonic

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from . import version_summary
from .summary_llm import ISSUE_IMPACT_TABLE_STYLE,OPERATION_TIMEOUT_SECONDS as REPORT_TIMEOUT_SECONDS,model_settings,model_identity
from .summary_agent import invoke_summary,policy_identity
from .contracts import stable_id
from .execution_control import check_cancelled
from .importer import digest
from .operation_count_projection import application_aliases, business_step_key, business_step_keys, numbered_step_aliases, operation_key
from .operation_artifact_names import operation_artifact_directory, operation_artifact_name

SCHEMA='operation-agent-summary/21-strict-correspondence'
LOG=logging.getLogger(__name__)
COMPARISON_SUMMARY_STAGES = [1, 2, 6]
OPERATION_PROSE_WORKERS = 6


def _failed_operation(row, phase, error):
    LOG.exception('stage=operation_prose phase=%s status=failed operation=%s error_type=%s',
                  phase, row['atom_scene_operation'], type(error).__name__)
    evidence = row.get('operation_evidence') or {}
    summary = evidence.get('operation_summary') or {}
    attempt = dict(phase=phase, status='failed', error_type=type(error).__name__, error=str(error))
    return dict(row, operation_evidence=dict(evidence, operation_summary=dict(summary, last_attempt=attempt)))


def map_operation_rows(rows, edit, *, candidates, phase, slots=None):
    """Finish a batch in report order before publishing or reviewing it."""
    def compose(row):
        try:
            return edit(row)
        except native_unit.NativeUnitCancelled:
            raise
        except Exception as error:
            return _failed_operation(row, phase, error)

    compose = summary_worker(compose, slots)
    workers = min(OPERATION_PROSE_WORKERS, candidates)
    started = monotonic()
    if workers < 2:
        updated = list(map(compose, rows))
    else:
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='operation-prose') as pool:
            updated = list(pool.map(compose, rows))
    LOG.info('stage=operation_prose phase=%s candidates=%d workers=%d elapsed_s=%.3f',
             phase, candidates, workers, monotonic() - started)
    return updated


def revise_while_investigating(result, investigate, revise, check, *, slots=None):
    """Submit terminal operation receipts immediately, then publish in report order."""
    from .finding_evidence import operation_key as identity

    by_id = {identity(row): row for row in result['overview']['operation_comparison']['rows']}
    revisions = {}
    revise = summary_worker(revise, slots)
    started = monotonic()
    with ThreadPoolExecutor(max_workers=OPERATION_PROSE_WORKERS, thread_name_prefix='operation-prose') as pool:
        def completed(key, analysis):
            check()
            if key in by_id:
                revisions[key] = pool.submit(revise, by_id[key], key, analysis)

        result = investigate(completed)
        check()
        overview = result['overview']
        comparison = overview['operation_comparison']
        rows = []
        for row in comparison['rows']:
            future = revisions.get(identity(row))
            try:
                rows.append(future.result() if future else row)
            except native_unit.NativeUnitCancelled:
                raise
            except Exception as error:
                # Keep the completed investigation and the previous draft.
                rows.append(_failed_operation(row, 'revised', error))
        check()
    LOG.info('stage=investigation_and_revision operations=%d elapsed_s=%.3f', len(revisions), monotonic()-started)
    return dict(result, overview=dict(overview, operation_comparison=dict(comparison, rows=rows)))


def _statistics_workers(context):
    admission=getattr(context,'compute_admission',None)
    return min(64,admission.capacity) if admission is not None else getattr(context,'workers',1)


def _within_operation_budget(intensity, count, cumulative, version_delta, delta):
    return (intensity=='high' or count<5 or
            (version_delta>0 and cumulative<=version_delta and delta>0))


def select(overview,*,has_baseline=True,intensity='medium',statistics_only=False):
    comparison=overview.get('operation_comparison') or {}
    if comparison.get('status')!='available':return []
    metric='frame_count_delta' if has_baseline else 'target_count'
    rows=comparison.get('rows',[])
    def has_index_gaps(row):
        return any(item.get('missing_ranges') for item in row.get('unbound_executions',()))

    if not statistics_only:
        def eligible(row):
            if has_baseline and row.get('execution_alerts'):return True
            if row.get('unbound_executions') and row['target_count']:return True
            if (row.get(metric) or 0)>0:return True
            ledger=(row.get('operation_evidence') or {}).get('comparison_ledger') or {}
            return has_baseline and row.get(metric)==0 and (
                ledger.get('transitions',{}).get('target_only_jank') or any(
                    item['direction']=='target' and item['kind']=='performance' for item in ledger.get('findings', ())))
        rows=sorted((row for row in rows if eligible(row)),
            key=lambda r:(not (r.get('execution_alerts') or has_index_gaps(r)),
                -r[metric],r['baseline_count'] if has_baseline else 0,r['app_name'],r['test_scene_name'],r['atom_scene_operation']))
        version_delta=((overview.get('version_comparison') or {}).get('frame_count_delta') or 0) if has_baseline else 0
        selected=[]
        cumulative=0
        for row in rows:
            if not _within_operation_budget(intensity,len(selected),cumulative,version_delta,row[metric]):
                break
            selected.append(row)
            cumulative+=max(0,row[metric])
        rows=selected
    fields=('app_name','test_scene_name','atom_scene_operation','target_count')
    if has_baseline:fields+=('baseline_count','frame_count_delta')
    return [dict({key:row[key] for key in fields},
        **({'app_aliases':row['app_aliases']} if not has_baseline and row.get('app_aliases') else {}),
        **({'startup_state_comparison':row['startup_state_comparison']} if row.get('startup_state_comparison') else {}),
        **({'execution_alerts':row['execution_alerts']} if row.get('execution_alerts') else {}),
        **(dict(unbound=True,index_gaps=has_index_gaps(row)) if row.get('unbound_executions') else {}),
        **({'threshold_sensitivity':row['threshold_sensitivity']} if row.get('threshold_sensitivity') else {}),
        **({} if has_baseline else dict(has_baseline=False)),
        operation_id=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation'])),rank=i+1,
        count_comparison_available=bool(comparison.get('count_comparison_available')),
        comparison_scope=('complete_version' if has_baseline else 'single_version') if comparison.get('count_comparison_available') else 'observed_records_only')
        for i,row in enumerate(rows)]


def _clean(overview):
    clean={key:value for key,value in overview.items()
           if key not in ('agent_version_summary','operation_summary_deep_pending','operation_summary_completed_stages')}
    comparison=clean.get('operation_comparison')
    if comparison:
        clean['operation_comparison']={key:value for key,value in comparison.items() if key!='agent_analysis_enabled'}
        clean['operation_comparison']['rows']=[{key:value for key,value in row.items()
            if key not in ('agent_analysis','operation_statistics','operation_evidence')} for row in comparison['rows']]
    return clean


def _attach_analysis(row,receipt,rank):
    clean={k:v for k,v in row.items() if k!='agent_analysis'}
    if rank is not None:
        analysis=dict(receipt or dict(status='pending'),rank=rank)
        clean['agent_analysis']=analysis
        if revision:=analysis.pop('operation_evidence_revision',None):
            evidence=dict(clean.get('operation_evidence') or {},**revision)
            if 'comparison_ledger' in revision:
                for field in ('targeted_resources_path','comparison_ledger_path','frame_work_path'):
                    if field not in revision:evidence.pop(field,None)
            if 'summary_html' in revision and (review:=evidence.get('application_name_inference')):
                from .operation_behavior_report import append_application_review
                evidence['summary_html']=append_application_review(evidence['summary_html'],review)
            clean['operation_evidence']=evidence
    return clean


def _attach(result,selected,analyses,*,revise=False,keep_statistics=False):
    overview=result['overview'];comparison=overview.get('operation_comparison')
    if not comparison:return result
    if revise:
        from .operation_ledger import revise_native_stage_observations, revise_summary
    ranks={row['operation_id']:row['rank'] for row in selected};rows=[]
    for row in comparison['rows']:
        key=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
        clean=_attach_analysis(row,analyses.get(key),ranks.get(key))
        analysis=clean.get('agent_analysis') or {}
        evidence=clean.get('operation_evidence')
        if revise and evidence and evidence.get('summary_html'):
            if 'comparison_ledger' in evidence:
                clean['operation_evidence']=revise_native_stage_observations(evidence,analysis.get('operation_observations'))
            else:
                legacy_frames=(frame for frame in analysis.get('frame_comparisons') or ()
                               if 'investigation_json' not in frame)
                summary=revise_summary(evidence['summary_html'],legacy_frames)
                if summary!=evidence['summary_html']:
                    clean['operation_evidence']=dict(evidence,summary_html=summary,summary_revision=2)
        if not keep_statistics and analysis.get('summary_architecture')=='langchain-framewise-codrax/1' and analysis.get('html'):
            clean.pop('operation_statistics',None)
        rows.append(clean)
    return dict(result,overview=dict(overview,operation_comparison=dict(comparison,rows=rows,agent_analysis_enabled=True)))


def pending_summary_snapshot(result,configuration):
    """Mark only scheduled operations in a transient publication projection."""
    if configuration.get('summary_architecture')!='langchain-framewise-codrax/1' or configuration.get('analysis_intensity')=='low':return result
    overview=result.get('overview') or {}
    if overview.get('operation_summary_completed_stages')==COMPARISON_SUMMARY_STAGES:return result
    comparison=overview.get('operation_comparison') or {}
    selected=select(overview,has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False,
        intensity=configuration.get('analysis_intensity','medium'))
    identities={row['operation_id'] for row in selected};rows=[]
    for row in comparison.get('rows') or []:
        identity=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
        rows.append(dict(row,agent_analysis=dict(status='pending',generation_in_progress=True))
            if identity in identities and not row.get('agent_analysis') else row)
    return dict(result,overview=dict(overview,operation_comparison=dict(comparison,rows=rows))) if identities else result


def _prepare(context,result,selected,check,*,include_version=False,root=None,paired_differences=None,
             frame_questions=None,single_facts=None,supply_profiles=None,unpaired=None):
    from perfsage.memory_observation import MemoryObservation
    from .operation_ledger import summary_pair_differences
    from .workbench_frame_handoff import _frame_domain
    sources={source['source_id']:source for source in context.manifest.get('sources',())}
    # Import metadata may predate application-frame platform detection. Keep
    # each side's confirmed domain with the frozen frame, including embedded baselines.
    guest_sources={s['source_id']:s for s in result.get('sources',()) if s.get('frame_platform')=='guest'}
    root=summary_directory(context)/'operation-summaries' if root is None else Path(root)
    observation=MemoryObservation('summary_facts',context.manifest.get('run_id'),full=False,timing=True)
    observation.mark('start')
    root.mkdir(parents=True,exist_ok=True)
    records=result['findings'];summary=getattr(records,'summary_records',None)
    aliases=application_aliases(result['overview'].get('operation_comparison'))
    steps=result['overview'].get('business_step_pairs')
    bound=business_step_keys(steps) if steps is not None else None
    numbered_steps=numbered_step_aliases(steps or ())
    names={source['source_id']:str(source.get('capture_name') or source.get('path') or '').replace('\\','/').rsplit('/',1)[-1]
        for source in result.get('sources',context.manifest.get('sources',[])) if source.get('source_id')}
    with ExitStack() as stack:
        scratch=Path(stack.enter_context(tempfile.TemporaryDirectory(dir=root)))
        paths={row['operation_id']:root/('input-'+operation_artifact_name(row,row['operation_id'])+'.jsonl') for row in selected}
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
                stream=(scratch/paths[key].name).open('a',encoding='utf-8',buffering=65536)
            opened[key]=stream
            return stream
        version_path=root/'version-input.jsonl'
        version_temporary=scratch/version_path.name
        version=stack.enter_context(version_temporary.open('w',encoding='utf-8',buffering=65536)) if include_version else None
        version_count=1
        if version:
            version.write(json.dumps(dict(record_kind='header',schema=SCHEMA,analysis_status=result.get('status'),
                coverage=result.get('coverage'),analysis_fingerprint=result['analysis_fingerprint'],
                operations=[dict({key:value for key,value in row.items() if key not in ('agent_analysis',)},
                    operation_id=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation'])))
                    for row in (result['overview'].get('operation_comparison') or {}).get('rows',[])]),ensure_ascii=False)+'\n')
        counts={key:1 for key in paths}
        for row in selected:
            operation={key:value for key,value in row.items() if key!='rank'}
            stream_for(row['operation_id']).write(json.dumps(dict(record_kind='header',schema=SCHEMA,
                operation=operation,analysis_status=result.get('status'),coverage=result.get('coverage'),
                analysis_fingerprint=result['analysis_fingerprint']),ensure_ascii=False)+'\n')
        for row in summary() if summary else records:
            check()
            if bound is not None and business_step_key(row) not in bound:continue
            if single_facts is not None:single_facts.add(row)
            scope_key=operation_key(row,aliases,numbered_steps)
            key=stable_id('operation',scope_key)
            if key not in paths and version is None:continue
            value=version_summary._frame(row);app,case,operation=scope_key
            if names.get(row.get('source_id')):value['trace_name']=names[row['source_id']]
            baseline=value.get('baseline') or {}
            if guest_sources:
                for frame in (value, baseline):
                    scope=frame.get('scope') or {}
                    source=guest_sources.get(frame.get('source_id'))
                    if (source and not scope.get('application_environment')
                            and scope.get('platform') in ('android','aosp')
                            and _frame_domain(frame,source)=='guest'):
                        frame['scope']=dict(scope,application_environment='guest')
            if paired_differences is not None and key in paired_differences:
                paired_differences[key].extend(summary_pair_differences(value,sources,
                    point_followup=frame_questions is not None and key in paths))
            if supply_profiles is not None and key in paths and row.get('side')=='target':
                from .supply_breakdown import collect_frame
                collect_frame(supply_profiles,row,operation=key)
            if unpaired is not None and key in paths and key not in unpaired:
                from .operation_independent import needs_comparison
                if needs_comparison(value):
                    unpaired.add(key)
            if frame_questions is not None and key in paths:
                from .frame_followup import record_question
                record_question(frame_questions.setdefault(key,{}),value,sources[value['source_id']],
                    row.get('frame_result_complete'),(row.get('frame_card') or {}).get('difference_investigation'))
            if names.get(baseline.get('source_id')):baseline['trace_name']=names[baseline['source_id']]
            value.update(application=app,test_case=case,operation=operation,operation_id=key)
            line=json.dumps(value,ensure_ascii=False,allow_nan=False)+'\n'
            if version:
                version.write(line);version_count+=1
            if key in paths:
                stream_for(key).write(line);counts[key]+=1
        close_streams()
        if version:
            version.close()
        # Staging is on the destination filesystem. Publish each closed file
        # by rename, without copying it through a second temporary file.
        for path in paths.values():
            check()
            os.replace(scratch/path.name,path)
        if version:
            check()
            os.replace(version_temporary,version_path)
    paths={key:(path,counts[key]) for key,path in paths.items()}
    observation.mark('prepared')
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
    html=report['progress_html'] if 'progress_html' in report else Path(report['html_path']).read_text(encoding='utf-8-sig')
    framewise=report.get('summary_architecture')=='langchain-framewise-codrax/1'
    if not framewise:
        from perfsage.startup_report_projection import without_request_html
        html=without_request_html(html)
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
    if framewise:
        value.update(summary_architecture=report['summary_architecture'],frame_comparisons=report.get('frame_comparisons') or [])
        if report.get('frame_decisions') is not None:
            value['frame_decisions']=report['frame_decisions']
        if planning := report.get('operation_planning'):
            value['operation_planning']=planning
        value['comparison_coverage']=report.get('comparison_coverage') or {}
        value['retained_statistics']=report.get('retained_statistics') or []
        value['operation_observations']=report.get('operation_observations') or {}
        value['generation_in_progress']=report.get('generation_in_progress') is True
        frames=value['frame_comparisons']
        ready=sum(bool(row.get('answer_html') or row.get('answer_markdown')) for row in frames)
        failed=sum(row.get('status') in ('failed','timed_out') for row in frames)
        value['auxiliary_conclusion']=text
        intervals={frame['investigation_id']:frame for frame in frames if frame.get('investigation_id')}
        if intervals:
            ready_intervals=sum(bool(frame.get('answer_html') or frame.get('answer_markdown')) for frame in intervals.values())
            value['conclusion']='Codrax 区间调查：已回收 %d/%d 份区间结论，覆盖 %d/%d 个目标帧，%d 帧调查失败。'%(ready_intervals,len(intervals),ready,len(frames),failed)
        else:value['conclusion']='Codrax 逐帧调查：已回收 %d/%d 份原始结论，%d 帧分析失败。'%(ready,len(frames),failed)
    return value


def _run(context,operation,path,count,config,stopped,scans=None,investigations=None,on_progress=None,saved_investigation=None,
         representative_targets=frozenset(),decision_row=None,frame_manifest=None,draft=None):
    check=lambda:check_cancelled(stopped)
    check();checksum=digest(path)
    has_baseline=operation.get('has_baseline',True)
    from .summary_framewise import ARCHITECTURE,FRAME_PROMPT_VERSION,OPERATION_EVIDENCE_VERSION
    framewise=context.manifest.get('config',{}).get('summary_architecture')==ARCHITECTURE
    flow=operation.get('execution_flow')
    resource_facts=operation.get('operation_resource_facts')
    preanalysis_statistics=operation.get('operation_preanalysis_statistics',())
    review_snapshot=operation.get('frame_review_snapshot')
    operation_investigation=framewise and version_summary._version_scope(context.manifest)
    focused=bool(operation.get('focused_investigation'))
    review_candidates=bool(framewise and config and has_baseline and flow and flow.get('stages') and not focused)
    if review_candidates:
        from .operation_frame_review import REVIEW_POLICY
    strategy=dict(architecture=ARCHITECTURE,prompt_version=FRAME_PROMPT_VERSION,
        matching_review=REVIEW_POLICY if review_candidates else 'skipped_native/1',
        guides=[digest(Path(__file__).with_name('guides')/name) for name in ('trace-difference-request.md','single-trace-interval-request.md')]) if framewise else None
    if operation_investigation:
        strategy['operation_evidence']=OPERATION_EVIDENCE_VERSION
    if operation.get('focus_questions'):
        strategy['analysis_intent_id']=context.manifest['config'].get('analysis_intent_id') or context.manifest['config']['workbench_agent_policy']
        strategy['focus_questions']=operation['focus_questions']
    if decision_row is not None:
        from .frame_investigation import DEPTH_POLICY
        strategy['frame_decisions']=('frame-decisions/2' if context.manifest['config'].get('workbench_agent_policy')==DEPTH_POLICY
                                     else 'frame-decisions/1')
        if strategy['frame_decisions']=='frame-decisions/2':
            strategy['frame_review']='local-dependencies-and-exploration/1'
    if focused:
        strategy['focused_investigation']='operation-focus/5'
        if operation.get('attribution_targets'):
            strategy['attribution_targets']=operation['attribution_targets']
    if framewise and flow is not None:
        strategy['execution_flow']=dict(basis=flow.get('basis','operation_events/1'),windows=flow['windows'])
        reference_windows=[(item['execution_id'],item.get('occurrence'),item['reference_windows'])
            for execution in flow.get('executions', ()) for item in
            (execution,*execution.get('fragment_comparisons', ()),*execution.get('fragment_reference_ranges', ()))
            if item.get('reference_windows')]
        if reference_windows:
            strategy['execution_flow']['reference_windows']=reference_windows
            if focused:
                strategy['focused_reference_windows']='operation-reference/1'
        if review_candidates:
            strategy['execution_flow']['stages']=flow['stages']
            strategy['matching_guide']=digest(Path(__file__).with_name('guides')/'operation-comparison.md')
    if framewise and review_snapshot is not None:
        strategy['deterministic_review']=stable_id('operation-frame-review',review_snapshot)
        strategy['operation_conclusion_projection']='verified-pair-summary/12'
    if framewise and resource_facts:
        strategy['operation_resources']=stable_id('operation-resources',resource_facts)
    if framewise and preanalysis_statistics:
        strategy['operation_root_statistics']=stable_id('operation-root-statistics',preanalysis_statistics)
    identity=stable_id('operation-summary',dict(schema=SCHEMA,input_sha256=checksum,model=model_identity(config) if config else None,
        policy=policy_identity(comparison=has_baseline and not framewise),
        **(dict(strategy=strategy) if strategy else {}),
        investigation=investigations.identity() if investigations is not None else None))
    forecast=getattr(context,'operation_forecast',None)
    key=operation['operation_id']
    if draft is not None or (forecast and (context.report_platform,key) in forecast.reused):
        # Paired representative frames only affect scheduling order. The evidence,
        # operation windows and questions used for frame decisions must all match.
        evidence=decision_row['operation_evidence']
        follow=evidence.get('frame_followup') or {}
        investigation_id=stable_id('forecast-investigation',(
            identity,{k:v for k,v in operation.items() if k!='rank'},
            follow.get('reads',0),[{k:v for k,v in q.items() if k!='elapsed_ms'} for q in follow.get('questions',())],
            evidence['operation_summary']['input_id']))
        if draft is None:
            if predicted:=forecast.match_investigation(context.report_platform,key,investigation_id):
                check()
                return predicted
    if draft is not None:
        directory=draft.begin(context,investigation_id)
        LOG.warning('stage=operation_forecast status=deep_started op=%s platform=%s',key,context.report_platform)
    else:
        directory=operation_artifact_directory(path.parent,operation,identity);directory.mkdir(parents=True,exist_ok=True)
    marker=directory/'completed.json';frozen=directory/'input.jsonl'
    if frozen.exists() and digest(frozen)!=checksum:raise ValueError('operation frozen input changed')
    os.replace(str(path),str(frozen))
    if saved_investigation is None and marker.is_file():
        saved=json.loads(marker.read_text('utf-8'))
        if saved['identity']!=identity:raise ValueError('operation summary identity changed')
        report=saved.get('report')
        if report and any(digest(report[key+'_path'])!=report[key+'_sha256'] for key in ('html','markdown')):
            raise ValueError('operation saved report changed')
        analysis=saved['analysis']
        if report and 'issues' not in analysis:analysis=dict(analysis,**_analysis(report,directory))
        if report and analysis.get('summary_architecture')==ARCHITECTURE and 'html' not in analysis:
            analysis['html']=Path(report['html_path']).read_text(encoding='utf-8-sig')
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
    packet_operation={key:value for key,value in operation.items()
                      if key not in ('rank','operation_resource_facts','frame_review_snapshot',
                                     'operation_comparison_coverage','operation_preanalysis_statistics',
                                     'operation_frame_work_path')}
    if flow is not None and flow.get('basis')=='operation_behavior/1':
        packet_operation.pop('execution_flow')
    packet=dict(schema=SCHEMA,analysis_task='operation_degradation_comparison' if has_baseline else 'operation_jank_summary',run_id=context.manifest['run_id'],
        operation=packet_operation,evidence_path=str(frozen),
        input_delivery='inline_jsonl',
        effective_timeout_seconds=REPORT_TIMEOUT_SECONDS,
        input_bytes=frozen.stat().st_size,input_record_count=count,input_sha256=checksum)
    if resource_facts:
        packet['operation_resources']=resource_facts
    report=None;error=None
    try:
        if framewise:
            from .summary_framewise import FramewisePlan
            from .codrax_runner import validate_config
            codrax_config=context.manifest['config'].get('codrax') or {}
            endpoints=validate_config(dict(codrax_config,
                enabled=bool(codrax_config.get('executables')) or
                (saved_investigation is None and not (focused or review_candidates or review_snapshot is not None))))['executables']
            investigations=FramewisePlan(directory,frame_manifest or context.manifest,packet_operation,frozen,endpoints)
            investigations.representative_targets=representative_targets
            investigations.matching_review_enabled=False
            if operation.get('single_frame_only'):
                investigations.candidates={}
                if operation.get('unbound'):
                    investigations.investigation_scope='all'
                investigations.operation_configuration=None
            elif flow is not None:
                investigations.report_execution_flow=flow
                investigations.case_operation_coverage=flow.get('case_operation_coverage')
                from .operation_execution_flow import has_reference_windows, limit_to_comparable_flow
                investigations=limit_to_comparable_flow(investigations,flow,allow_operation_search=focused,
                                                        allow_reference_work=has_reference_windows(flow))
                if focused or review_candidates or review_snapshot is not None:
                    investigations.candidate_review_enabled=True
                    investigations.focused_investigation=focused
                    investigations.operation_configuration=context.manifest['config']
                    investigations.deterministic_frame_review=review_snapshot
            elif operation_investigation:
                investigations.operation_configuration=context.manifest['config']
            investigations.source_inputs=getattr(scans,'source_inputs',None)
            if decision_row is not None:
                from .frame_investigation import decide
                investigations.decide_frames=lambda:decide(investigations,decision_row,config,stopped,
                    (saved_investigation or {}).get('frame_decisions'))
            if saved_investigation is not None:
                investigations.resume_investigation=True
                investigations.published_frames={frame['target_observation_id']:frame
                    for frame in saved_investigation.get('frame_comparisons',())}
                investigations.operation_observations=dict(saved_investigation.get('operation_observations') or {})
            if resource_facts and scans is not None:
                from .summary_scan import SummaryFrameScans
                bounded_scans=SummaryFrameScans(context.manifest['sources'],context.manifest['config'],
                                               admitted_ranges=flow['windows'])
                bounded_scans.source_inputs=scans.source_inputs
                scans=bounded_scans
            packet['summary_architecture']=ARCHITECTURE
            if on_progress is not None:
                def observe(report):
                    partial=dict(_analysis(report,directory/'partial-report'),transport=report['transport'],
                        synthesis={},synthesis_status='partial',codrax_investigations=report['codrax_investigations'])
                    on_progress(partial)
                investigations.report_observer=observe
        from .phase_progress import PhaseProgress
        endpoint = ('pool' if len(config['endpoints'])>1 else config['endpoints'][0]['id']) if config else 'codrax'
        with PhaseProgress('operation_agent_summary',heartbeat_seconds=None,operation_id=operation['operation_id'],endpoint=endpoint):
            report=invoke_summary(config,directory,packet,REPORT_TIMEOUT_SECONDS,stopped,task_name='operation comparison' if has_baseline else 'operation summary',scans=scans,
                **({'investigations':investigations} if investigations is not None else {}))
        if digest(frozen)!=checksum:raise ValueError('operation input changed during agent execution')
        analysis=dict(_analysis(report,directory),transport=report.get('transport','evidence-summary-agent/1'),
            synthesis=report.get('answer') or {},summary=(report.get('display_answer') or {}).get('summary'),
            codrax_investigations=report.get('codrax_investigations') or [],
            saved_input_path=str(frozen),saved_input_sha256=checksum)
        if report.get('synthesis_status','complete')!='complete':
            analysis['synthesis_status']=report['synthesis_status']
        refined=report.get('refined_frame_review') if framewise else None
        if refined and not refined.get('measurements_changed',True):
            analysis['operation_evidence_revision']=dict(frame_review_snapshot=refined,summary_revision=2)
        elif refined:
            try:
                from . import operation_ledger, operation_resources
                investigations.rows.update(refined['control_rows'])
                investigations.reviews.update(refined['reviews'])
                previous_work=None
                if work_path := operation.get('operation_frame_work_path'):
                    previous_path=Path(context.run)/work_path
                    if previous_path.is_file():
                        try:
                            previous_work=json.loads(previous_path.read_text('utf-8'))
                        except (OSError,ValueError) as exc:
                            LOG.warning('stage=operation_frame_work_reuse status=unavailable error_type=%s',type(exc).__name__)
                updated=_measure_operation_comparison(context.run,investigations,packet_operation,
                    flow,resource_facts,refined,check,strict=True,previous_work=previous_work)
                summary,details=operation_ledger.render_sections(operation=packet_operation,
                    coverage=operation.get('operation_comparison_coverage'),execution_flow=flow,
                    ranked_evidence=updated['comparison_ledger'],resources=resource_facts,
                    preanalysis_statistics=preanalysis_statistics,
                    mechanism_frames=operation_ledger.saved_mechanism_frames(investigations,
                        operation_ledger.saved_summary_frames(investigations)))
                if resource_facts:
                    details+=operation_resources.render(resource_facts, execution_flow=flow)
                details+=updated.pop('file_io_html','')+updated.pop('runnable_html','')
                details+=updated.pop('resource_assessments_html','')
                analysis['operation_evidence_revision']=dict(updated,
                    summary_html=summary,details_html=details,summary_revision=2)
            except native_unit.NativeUnitCancelled:
                raise
            except Exception:
                check();LOG.exception('stage=operation_candidate_evidence_revision status=retained_first_summary')
    except native_unit.NativeUnitCancelled:raise
    except Exception as exc:
        check();analysis=dict(status='failed');error=dict(type=type(exc).__name__,message=str(exc))
        if saved_investigation:
            analysis=dict(saved_investigation,investigation_resume_error=error)
        LOG.warning('operation summary failed: %s',exc)
    with context.publication_guard():
        # Keep one structured investigation and reference the checked render.
        saved_report=report
        saved_analysis=analysis
        if report and analysis.get('summary_architecture')==ARCHITECTURE:
            saved_report={key:report[key] for key in ('html_path','html_sha256','markdown_path','markdown_sha256')}
            saved_analysis={key:value for key,value in analysis.items() if key!='html'}
        check();atomic_json(marker,dict(identity=identity,report=saved_report,analysis=saved_analysis,error=error),ensure_ascii=False,allow_nan=False)
        if (analysis.get('operation_planning') or {}).get('decisions'):
            (directory/'planning-progress.json').unlink(missing_ok=True)
    return analysis


def operation_sources(context,source_summaries=()):
    from .summary_sources import SummarySourceInputs
    inputs=SummarySourceInputs.for_context(context)
    inputs.bind_report_platform(getattr(context,'report_platform',None),source_summaries)
    return inputs


def add_summaries(context,result,*,cancelled=lambda:False,on_progress=None,statistics_only=False,resume_investigation=False):
    """Optional narratives cannot prevent publication of the native report."""
    from .run_control import cancellation_requested
    statistics_only=statistics_only or context.manifest.get('config',{}).get('analysis_intensity')=='low'
    recovery={}
    def check():check_cancelled(lambda:cancelled() or cancellation_requested(context.run))
    try:
        check()
        # A legacy final export may have reached disk before its terminal marker.
        # Without a new investigation endpoint there is no remaining work to dispatch.
        overview=result['overview']
        if (resume_investigation and overview.get('summary_levels_id')
                and (overview.get('main_agent') or {}).get('final')
                and (overview.get('agent_version_summary') or {}).get('status')=='succeeded'
                and not overview.get('operation_summary_deep_pending')
                and not (context.manifest['config'].get('codrax') or {}).get('executables')
                and getattr(context,'summary_model',None) and context.summary_model.get('enabled') is False):
            return result
        if (resume_investigation and not result['overview'].get('operation_summary_deep_pending')
                and (context.manifest['config'].get('summary_architecture')!='langchain-framewise-codrax/1'
                     or (result.get('report_layout') or {}).get('has_baseline') is False)):
            return _add_summaries(context,result,cancelled=cancelled,on_progress=on_progress,resume_investigation=True)
        from .single_version_summary import (SingleVersionFacts, add_summary as summarize_single,
                                             edit_summaries, eligible as single_version)
        if single_version(context.manifest,result):
            operations=select(result['overview'],has_baseline=False,statistics_only=True)
            facts=SingleVersionFacts(result,check)
            try:
                paths=_prepare(context,result,operations,check,single_facts=facts)
            except (native_unit.NativeUnitCancelled,native_unit.NativeUnitRejected):
                raise
            except (OSError,RuntimeError,ValueError):
                check()
                # Optional statistics may fail partway through a stream. Only
                # a complete traversal can feed the deterministic summary.
                LOG.exception('stage=single_version_operation_statistics status=prepare_failed')
                paths=facts=None
            result=summarize_single(context,result,check,facts=facts)
            del facts
            if paths is not None and operations:
                try:
                    result=attach_single_version_statistics(context,result,check,operations=operations,paths=paths)
                except native_unit.NativeUnitCancelled:
                    raise
                except (OSError,RuntimeError,ValueError):
                    check()
                    LOG.exception('stage=single_version_operation_statistics status=failed')
            return edit_summaries(context,result,check,on_progress=on_progress)
        if statistics_only:
            base=dict(result,overview=_clean(result['overview']))
            has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False
            operations=select(base['overview'],has_baseline=has_baseline,statistics_only=True)
            result=(_attach_statistics(context,base,operations,_prepare(context,base,operations,check),check,
                html_operations=()) if operations else base)
            if identity:=context.manifest['config'].get('analysis_intent_id'):
                from .analysis_focus import publish
                publish(result['overview'],dict(identity=identity,questions=[],selected=[],deferred=[],status='low',
                    policy=context.manifest['config'].get('workbench_agent_policy')),final=True)
            return result
        from .summary_framewise import ARCHITECTURE
        if ((result.get('report_layout') or {}).get('has_baseline') is not False and
                context.manifest['config'].get('summary_architecture')==ARCHITECTURE and
                result.get('kind')!='fence-gap'):
            forecast=getattr(context,'operation_forecast',None)
            platform=getattr(context,'report_platform',None)
            inputs=operation_sources(context,result.get('sources',()))
            with inputs.cached(workers=_statistics_workers(context)):
                completed=_add_summaries(context,result,cancelled=cancelled,on_progress=on_progress,source_inputs=inputs,
                                         resume_investigation=resume_investigation,recovery=recovery)
            return forecast.attach_supplements(platform,completed) if forecast else completed
        return _add_summaries(context,result,cancelled=cancelled,on_progress=on_progress)
    except native_unit.NativeUnitCancelled:raise
    except Exception as error:
        check()
        if resume_investigation:raise
        LOG.exception('stage=report_summary status=failed phase=prepare_or_publish')
        overview=_clean(result['overview'])
        overview.update(recovery)
        if statistics_only:return dict(result,overview=overview)
        if result.get('kind')!='fence-gap' and not version_summary._version_scope(context.manifest):
            selected=select(overview,has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False,
                intensity=context.manifest.get('config',{}).get('analysis_intensity','medium'))
            return _attach(dict(result,overview=overview),selected,
                {row['operation_id']:dict(status='failed',error_type=type(error).__name__,error=str(error)) for row in selected})
        return dict(result,overview=dict(overview,agent_version_summary=dict(status='failed',
            error_type=type(error).__name__,error=str(error))))


def attach_single_version_statistics(context,result,check,*,operations,paths):
    from .summary_framewise import FramewiseCatalog,FramewisePlan,render_operation_statistics

    overview=result['overview']
    comparison=overview['operation_comparison']
    catalog=FramewiseCatalog(context.manifest)

    def render(item):
        row,operation=item
        check()
        path,_=paths[operation['operation_id']]
        directory=operation_artifact_directory(path.parent,operation,'statistics-'+operation['operation_id'])
        plan=FramewisePlan(directory,context.manifest,operation,path,[],catalog)
        plan.investigation_scope='statistics_only'
        return dict(row,operation_statistics=render_operation_statistics(plan,single_version_sections=True))

    workers=min(len(operations),_statistics_workers(context))
    resources=getattr(context,'summary_resources',None)
    render=summary_worker(render,resources.statistics_slots if resources else None)
    items=zip(comparison['rows'],operations)
    if workers>1:
        with ThreadPoolExecutor(max_workers=workers,thread_name_prefix='summary-statistics') as pool:
            rows=list(pool.map(render,items))
    else:
        rows=list(map(render,items))
    return dict(result,overview=dict(overview,operation_comparison=dict(comparison,rows=rows)))


def _measure_operation_comparison(run,plan,operation,flow,resources,review,check,*,strict=False,previous_work=None,
                                  collect_background=None,batch_background=False):
    from . import operation_ledger, operation_radar_work, operation_resources
    from .operation_frame_work import build_frame_work_comparison

    reuse=dict(previous_work=previous_work) if previous_work is not None else {}
    inputs=plan.source_inputs
    stages=flow.get('stages', ())
    review_rows=review['rows']
    groups=[(flow,review_rows)]
    if not strict and previous_work is None and getattr(inputs,'shared_store',False):
        by_execution={}
        source_execution={}
        share_sources=False
        for stage in stages:
            execution=stage['execution_id']
            by_execution.setdefault(execution,[]).append(stage)
            for sid in stage['windows']:
                share_sources |= source_execution.setdefault(sid,execution)!=execution
        ordered=[(execution,list(rows)) for execution,rows in
                 groupby(review['rows'],key=lambda row:row['execution_id'])]
        # Keep per-source request bounds and the original verdict order. A Trace
        # shared by several executions still goes through one source batch.
        if (not share_sources and len(ordered)>1
                and len({execution for execution,_ in ordered})==len(ordered)):
            groups=[(dict(flow, stages=by_execution.get(execution,())),rows)
                    for execution,rows in ordered]
    work=dict(schema='operation-frame-work-comparison/1',rows=[],focus_windows=[],source_windows={})
    radar=[]
    frame_pairs,frame_findings=[],[]
    measurements=dict(pairs=[],samples={},shared_cpu={},reference_windows={})
    stage_scan={}
    measured=False
    queried_targeted=False
    single_group=len(groups)==1
    batch_background=batch_background and getattr(inputs,'shared_store',False)
    LOG.info('stage=operation_measurement_schedule operation_id=%s execution_batches=%d',operation.get('operation_id'),len(groups))
    for scoped_flow,rows in groups:
        local=build_frame_work_comparison(plan,check,frame_reviews=rows,**reuse)
        pairs,findings=operation_ledger.frame_step_evidence(plan,local,check)
        ledger_rows=plan.rows
        if not single_group:
            local_sources={sid for stage in scoped_flow['stages'] for sid in stage['windows']}
            ledger_rows={identity:row for identity,row in plan.rows.items() if row['source_id'] in local_sources}
        ledger=operation_ledger.comparison_ledger(operation,ledger_rows,pairs,findings,
                                                  execution_flow=scoped_flow,work=local)
        operation_ledger.supplement_render_waits(plan,local,ledger,check)
        radar_work=dict(local,rows=[row for row in local['rows'] if not row.get('reference_context_only')])
        radar_rows=operation_radar_work.collect(plan,radar_work,rows,check,ledger=ledger)
        operation_ledger.handoff_dependency_resources(local,ledger,radar_rows)
        radar.extend(radar_rows)
        frame_pairs.extend(pairs)
        frame_findings.extend(findings)
        if single_group:
            work=local
        else:
            work['rows'].extend(local['rows'])
            work['focus_windows'].extend(local['focus_windows'])
            work['source_windows'].update(local['source_windows'])
        if not any(row.get('candidates') or (row['side']=='target' and row.get('point_comparisons')) or
                   (row.get('reference_context_only') and row.get('stage_windows'))
                   for row in local['rows']):
            continue
        background_stages=()
        if batch_background:
            focused={(item['execution_id'],item['stage_index']) for item in local['focus_windows']}
            background_stages=[stage for stage in scoped_flow['stages']
                               if (stage['execution_id'],stage['index']) in focused]
        if single_group and not background_stages:
            measured=True
            continue
        try:
            batch=dict(background_stages=background_stages) if background_stages else {}
            result=operation_resources.measure_targeted(inputs,plan,scoped_flow,local,check,
                                                        background=resources,on_demand=True,**batch)
        except native_unit.NativeUnitCancelled:
            raise
        except (OSError, RuntimeError, ValueError):
            check()
            if strict:
                raise
            LOG.exception('stage=operation_targeted_resource_comparison operation_id=%s',operation['operation_id'])
            continue
        measured=True
        queried_targeted=True
        measurements['pairs'].extend(result['pairs'])
        measurements['samples'].update(result['samples'])
        measurements['shared_cpu'].update(result['shared_cpu'])
        measurements['reference_windows'].update(result.get('reference_windows', {}))
        for sid, scan in result.get('stage_scan',{}).items():
            stage_scan.setdefault(sid,{}).update(scan)
    # The live comparison consumes the full work set. Only the evidence used
    # by the report and by subsequent queries crosses the publication boundary.
    saved=dict(frame_review_snapshot=review)
    targeted=None
    if measured:
        try:
            targeted=(operation_resources.compare_targeted(inputs,plan,work,measurements,check) if queried_targeted
                      else operation_resources.collect_targeted(inputs,plan,flow,work,check,background=resources,on_demand=True))
            saved.update(file_io_html=operation_resources.render_file_io(targeted),
                         runnable_html=operation_resources.render_runnable(targeted),
                         resource_assessments_html=operation_resources.render_resource_assessments(targeted))
        except native_unit.NativeUnitCancelled:
            raise
        except (OSError, RuntimeError, ValueError):
            check()
            if strict:
                raise
            LOG.exception('stage=operation_targeted_resource_comparison operation_id=%s',operation['operation_id'])
    if collect_background is not None:
        focused={(item['execution_id'],item['stage_index']) for item in work['focus_windows']}
        stages=[stage for stage in stages if (stage['execution_id'],stage['index']) in focused]
        if stages:
            resources=collect_background(dict(flow,stages=stages),**(dict(stage_scan=stage_scan) if stage_scan else {}))
    pairs,findings=operation_ledger.step_evidence(plan,resources=resources,work=work,targeted=targeted,check=check,
                                               frame_evidence=(frame_pairs,frame_findings))
    ledger=operation_ledger.comparison_ledger(operation,plan.rows,pairs,findings,
        execution_flow=flow,work=work,targeted=targeted)
    ledger['radar_before_frame']=radar
    if targeted:
        operation_ledger.attach_dependency_resources(ledger,targeted)
    return dict(saved,comparison_ledger=ledger)


def _attach_statistics(context,result,operations,paths,check,*,investigate=False,allow_trace=True,source_inputs=None,
                       publish_first=None,behavior_only=False,behavior_operations=None,application_settings=None,
                       html_operations=None):
    from .summary_framewise import FramewiseCatalog,FramewisePlan,render_operation_statistics
    from .operation_evidence import compare
    from . import operation_ledger
    from functools import cache
    from .operation_execution_flow import ExecutionCatalog, has_reference_windows, limit_to_comparable_flow, review_execution_flow
    from .operation_radar import align_operation_events, collect_operation_captures
    from .summary_sources import SummarySourceInputs,map_summary_queries
    from .summary_statistics import SavedStatistics
    if not operations:return result
    catalog=FramewiseCatalog(context.manifest)
    workers=min(len(operations),_statistics_workers(context))
    if investigate:
        from . import operation_resources
    statistics={}
    evidence={}
    ledgers={}
    summary_facts={}
    first_pass_alignments={}
    alignments={stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation'])):
                row['operation_alignment'] for row in (result['overview'].get('operation_comparison') or {}).get('rows',())
                if row.get('operation_alignment')}
    sources = (source_inputs or SummarySourceInputs.for_context(context)
               if investigate and (behavior_operations is None or behavior_operations) else None)
    source_summaries = result.get('sources', ())
    bind_evidence = {source['source_id']: {(item['thread_id'],item['start_ns']):item
                                           for item in source['startup_bind_evidence']}
                     for source in source_summaries if source.get('startup_bind_evidence')}
    catalog_status = (context.manifest.get('local_tool_status') or {}).get('scope_catalog')
    executions=ExecutionCatalog(catalog.sources,source_summaries,catalog_status)
    step_pairs=result['overview'].get('business_step_pairs')
    steps_by_operation=defaultdict(dict)
    if step_pairs:
        aliases=application_aliases(result['overview']['operation_comparison'])
        for step in step_pairs:
            key=step['app_name'],step['test_scene_name'],step['atom_scene_operation'].rstrip()
            identity=stable_id('operation',aliases.get(key,key))
            steps_by_operation[identity].setdefault(str(step['execution_id']),[]).append(step)
    @cache
    def case_catalog(case):
        return executions.bind(case,catalog.by_case.get(case,()))

    depth_count=depth_delta=0
    intensity=context.manifest.get('config',{}).get('analysis_intensity','medium')
    medium=investigate and intensity=='medium'
    version_delta=(result['overview'].get('version_comparison') or {}).get('frame_count_delta') or 0
    if investigate:
        operations=sorted(operations,key=lambda row: (-(row.get('frame_count_delta') or 0),
            row.get('baseline_count') or 0,row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
    def prepare_operation(operation, *, lightweight=True, reuse=False, plan_queries=False, behavior_receipts=None):
        check()
        identity=operation['operation_id'];path,_=paths[identity]
        steps=steps_by_operation.get(identity,{}) if step_pairs is not None else None
        operation_sources=sources if behavior_operations is None or identity in behavior_operations else None
        flow=evidence.get(identity, {}).get('execution_flow') if reuse else None
        if reuse and (identity not in statistics or
                      (flow is not None and not flow['windows'] and not (investigate and has_reference_windows(flow)))):
            return None
        try:
            directory=operation_artifact_directory(path.parent,operation,'statistics-'+identity)
            plan=FramewisePlan(directory,context.manifest,operation,path,[],catalog);plan.investigation_scope='statistics_only'
            if operation.get('has_baseline',True) and not behavior_only:
                plan.use_native_matching(persist=False)
            if reuse:
                scoped=limit_to_comparable_flow(plan,flow) if flow is not None else plan
                return operation, scoped, flow, directory, plan

            startup_frames={}
            startup_evidence={}
            for finding in evidence.get(identity,{}).get('startup_frame_evidence',()):
                if finding['reason']!='startup_frame_scan_unavailable':
                    startup_evidence.setdefault(finding['source_id'],[]).append(finding)
            if operation_sources is not None:
                frame_ids={}
                for frame_id in plan.targets:
                    row=plan.rows[frame_id]
                    if row.get('metric_kind')!='jank':
                        continue
                    frame_ids[frame_id]=None
                    match=row.get('comparison') or {}
                    if (match.get('matched') or match.get('reference_only')) and frame_id in plan.candidates:
                        frame_ids[plan.candidates[frame_id]]=None
                for frame_id in frame_ids:
                    row=plan.rows[frame_id]
                    if not (row.get('thread_id') and row.get('start_ns')):
                        continue
                    platform=row.get('frame_platform') or row.get('platform') or (row.get('scope') or {}).get('platform')
                    startup_frames.setdefault(row['source_id'],[]).append(dict(
                        observation_id=frame_id,thread_id=row['thread_id'],start_ns=row['start_ns'],
                        platform={1:'aosp',2:'harmony'}.get(platform,platform or '')))
            # Reuse only complete positive receipts from this source's native frame catalogue.
            # A partial hit still needs the original batch so its window and order stay intact.
            for sid,frames in startup_frames.items():
                saved=bind_evidence.get(sid)
                if saved and sid in plan.sources and all(f['platform']=='aosp' and
                        (f['thread_id'],f['start_ns']) in saved for f in frames):
                    startup_evidence[sid]=[dict(saved[f['thread_id'],f['start_ns']],source_id=sid,
                        observation_id=f['observation_id'],side=plan.rows[f['observation_id']]['side']) for f in frames]
            pending={sid:frames for sid,frames in startup_frames.items() if sid not in startup_evidence}
            startup=dict(startup_frames=pending,startup_evidence=startup_evidence) if pending else {}
            if plan_queries:
                queries={}

                def collect_windows(bounds):
                    for sid,(start,end) in bounds.items():
                        queries[sid,start,end]=pending.get(sid)

                review_execution_flow(plan,plan_capture=collect_windows,case_catalog=case_catalog(operation['test_scene_name']),
                    catalog_status=catalog_status,high_level_behavior=True,business_steps=steps)
                for sid,frames in pending.items():
                    if sid not in plan.sources:
                        continue
                    stamps=[frame['start_ns'] for frame in frames]
                    queries[sid,min(stamps),max(stamps)+1]=frames
                return queries
            prefetched=dict(behavior_receipts=behavior_receipts) if behavior_receipts is not None else {}

            def align(target, baseline, bounds, *, operation_boundaries):
                try:
                    key=(identity,target,baseline,tuple(sorted(bounds.items())))
                    if not lightweight and key in first_pass_alignments:
                        return first_pass_alignments.pop(key)
                    result=align_operation_events(operation_sources, target, baseline, bounds, operation['app_name'], check,
                                                  behavior=True, operation_boundaries=operation_boundaries,
                                                  **(dict(operation_alignment=alignments[identity]) if identity in alignments else {}),
                                                  landmarks_without_store=lightweight, **startup, **prefetched)
                    if lightweight and behavior_receipts is None and result and result['schema']=='native-operation-behavior-comparison/1':
                        first_pass_alignments[key]=result
                    return result
                except native_unit.NativeUnitCancelled:
                    raise
                except (OSError, RuntimeError, ValueError):
                    check()
                    LOG.exception('stage=operation_event_alignment operation_id=%s target=%s baseline=%s',
                                  identity, target, baseline)
                    return None

            def collect(bounds, *, operation_boundaries=None):
                observations=[]
                for sid, span in bounds.items():
                    check()
                    try:
                        capture=collect_operation_captures(operation_sources,{sid:span},operation['app_name'],
                            lambda:(check() or False),operation_boundaries=operation_boundaries,
                            landmarks_without_store=lightweight, **startup, **prefetched)
                    except native_unit.NativeUnitCancelled:raise
                    except (OSError, RuntimeError, ValueError):
                        check()
                        LOG.exception('stage=operation_fragment_capture operation_id=%s source=%s',identity,sid)
                        capture=None
                    if isinstance(capture,list):
                        observations.extend(capture)
                    else:
                        observations.append(capture or dict(source_id=sid,reason='operation_events_unchecked'))
                return observations

            def review_applications(executions):
                import asyncio
                from .operation_behavior_report import application_mismatch_evidence, review_application_name
                from .operation_execution_flow import apply_application_review

                if lightweight and any(part.get('reason') == 'operation_behavior_followup_pending'
                        for item in executions for part in (item, *item.get('fragment_comparisons', ()))):
                    return
                candidates = tuple(application_mismatch_evidence(executions,check_shared=bool(operation.get('execution_alerts'))))
                if not candidates:
                    return
                try:
                    review = asyncio.run(review_application_name(operation, candidates, application_settings, check))
                except native_unit.NativeUnitCancelled:
                    raise
                except Exception:
                    check()
                    LOG.exception('stage=operation_application_review status=unavailable operation_id=%s', identity)
                    return
                if review:
                    apply_application_review(candidates, review)

            flow=(review_execution_flow(plan, align if operation_sources is not None else None,
                                        collect_captures=collect if operation_sources is not None else None,
                                        case_catalog=case_catalog(operation['test_scene_name']),catalog_status=catalog_status,
                                        high_level_behavior=operation_sources is not None, source_inputs=operation_sources,
                                        business_steps=steps,
                                        **({'review_applications':review_applications}
                                           if application_settings and operation_sources is not None else {}))
                  if operation.get('has_baseline',True) else None)
            for sid, frames in pending.items():
                if sid in plan.sources and sid not in startup_evidence:
                    stamps=[frame['start_ns'] for frame in frames]
                    collect({sid:(min(stamps),max(stamps)+1)})
            if startup_frames:
                evidence.setdefault(identity,{})['startup_frame_evidence']=[
                    frame for sid, frames in startup_frames.items() for frame in startup_evidence.get(sid, [
                        dict(frame,source_id=sid,side=plan.rows[frame['observation_id']]['side'],state='unknown',
                             reason='startup_frame_scan_unavailable') for frame in frames])]
            if flow is not None:
                from .operation_validity import restrict_pairs
                from .operation_behavior_report import target_frame_balance
                restrict_pairs(plan,flow)
                if balance := target_frame_balance(plan, flow):
                    evidence.setdefault(identity, {})['frame_count_balance'] = balance
                plan.report_execution_flow=flow
                plan.case_operation_coverage=flow.get('case_operation_coverage')
            report=render_operation_statistics(plan)
            statistics[identity]=report
            summary_groups=report['retained_statistics']
            unscoped_plan=plan
            if flow is not None:
                if lightweight and any(
                        part.get('reason')=='operation_behavior_followup_pending'
                        for row in flow['executions'] for part in (row, *row.get('fragment_comparisons', ()))):
                    flow['behavior_followup_pending']=True
                evidence.setdefault(identity,{})['execution_flow']=flow
                if behavior_only:
                    summary_facts[identity]=dict(operation=operation,coverage=report['comparison_coverage'],
                                                 execution_flow=flow)
                    return
                if not flow['windows'] and not (investigate and has_reference_windows(flow)):
                    summary_facts[identity]=dict(operation=operation,coverage=report['comparison_coverage'],
                                                execution_flow=flow,preanalysis_statistics=summary_groups)
                    return None
                plan=limit_to_comparable_flow(plan,flow)
                comparable=SavedStatistics()
                comparable.set_baseline_scope(plan.operation)
                for row in plan.rows.values():comparable.add(row)
                summary_groups=comparable.display_groups(list(comparable.roots))
                evidence[identity]['preanalysis_statistics']=summary_groups
            saved_frames=operation_ledger.saved_summary_frames(plan)
            summary_facts[identity]=dict(operation=operation,coverage=report['comparison_coverage'],
                saved_frames=saved_frames,execution_flow=flow,preanalysis_statistics=summary_groups)
            if flow is not None and operation.get('has_baseline',True):
                summary_facts[identity]['mechanism_frames']=operation_ledger.saved_mechanism_frames(plan,saved_frames)
            return operation, plan, flow, directory, unscoped_plan
        except native_unit.NativeUnitCancelled:raise
        except Exception:
            if behavior_only:raise
            check();LOG.exception('stage=operation_statistics status=failed operation_id=%s',identity)

    def with_operation_rows(rendered):
        from .operation_story import operation_intent
        overview=result['overview'];comparison=overview['operation_comparison'];rows=[]
        for row in comparison['rows']:
            identity=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
            if identity in statistics:row=dict(row,operation_statistics=statistics[identity])
            if identity in rendered:
                row=dict(row,operation_evidence=dict(rendered[identity],operation_intent=operation_intent(row)))
            rows.append(row)
        return dict(result,overview=dict(overview,operation_comparison=dict(comparison,rows=rows)))

    def publish_saved_findings():
        rendered={}
        for identity,facts in summary_facts.items():
            check()
            first_facts=dict(facts,preanalysis_statistics=statistics[identity]['retained_statistics'])
            summary_html,details_html=operation_ledger.render_sections(**first_facts)
            rendered[identity]=dict(evidence.get(identity, {}),summary_html=summary_html,details_html=details_html,
                                    preanalysis_statistics=first_facts['preanalysis_statistics'])
        publish_first(with_operation_rows(rendered))

    def prepare_followup(operation):
        flow=evidence.get(operation['operation_id'], {}).get('execution_flow') or {}
        if flow.get('behavior_followup_pending'):
            return prepare_operation(operation, lightweight=False)
        return prepare_operation(operation, reuse=True)

    def prepare_without_publication(operation, *, behavior_receipts=None):
        item=prepare_operation(operation,behavior_receipts=behavior_receipts)
        flow=evidence.get(operation['operation_id'], {}).get('execution_flow') or {}
        return (prepare_operation(operation,lightweight=False,behavior_receipts=behavior_receipts)
                if flow.get('behavior_followup_pending') else item)

    def finish_operation(item):
        operation, plan, flow, directory, unscoped_plan, selected_for_work, depth = item
        identity=operation['operation_id']
        raw_delta=operation.get('frame_count_delta')
        reference_work=bool(investigate and flow and has_reference_windows(flow))
        modern=investigate and (bool(getattr(plan,'admitted_stages',None)) or reference_work)
        def save_background(scoped_flow, *, stage_scan=None):
            try:
                resources = operation_resources.collect(sources,unscoped_plan,scoped_flow,check,
                    include_frame_evidence=False,**(dict(stage_scan=stage_scan) if stage_scan else {}))
                if resources is not None:
                    check()
                    evidence[identity]['resources']=resources
                return resources
            except native_unit.NativeUnitCancelled:
                raise
            except (OSError, RuntimeError, ValueError):
                check()
                LOG.exception('stage=operation_resource_comparison operation_id=%s', identity)

        try:
            if depth:
                directory.mkdir(exist_ok=True)
                from .operation_frame_review import review_operation_frames
                if reference_work:
                    plan=limit_to_comparable_flow(unscoped_plan,flow,allow_reference_work=True)
                plan.operation_configuration=context.manifest['config']
                plan.source_inputs=sources
                before=set(plan.rows)
                frame_reviews=review_operation_frames(plan,None,check)
                snapshot=dict(reviews=plan.reviews, rows=frame_reviews,
                    control_rows={key:row for key,row in plan.rows.items() if key not in before})
                saved=evidence[identity]
                saved.update(_measure_operation_comparison(context.run,plan,operation,flow,
                    saved.get('resources'),snapshot,check,collect_background=save_background,batch_background=True))
                summary_facts[identity].update(ranked_evidence=saved['comparison_ledger'], saved_frames=())
            elif selected_for_work and not modern and (raw_delta or 0)>0:
                directory.mkdir(exist_ok=True)
                plan.source_inputs=sources
                if flow and flow.get('stages'):
                    save_background(flow)
                packet=operation_ledger.build(context,plan,plan.operation,check)
                if packet is not None:
                    ledger_path=directory/'operation-evidence-ledger.json'
                    check()
                    atomic_json(ledger_path,packet,ensure_ascii=False,allow_nan=False)
                    ledgers[identity]=(ledger_path,packet['test'])
            comparison=compare(context,plan,plan.operation,check,allow_trace=allow_trace)
            if comparison is not None:
                evidence.setdefault(identity,{}).update(comparison)
        except native_unit.NativeUnitCancelled:raise
        except Exception:
            check();LOG.exception('stage=operation_statistics status=failed operation_id=%s',identity)

    limits=getattr(context,'summary_resources',None)
    if limits:
        prepare_operation=summary_worker(prepare_operation,limits.statistics_slots)
        finish_operation=summary_worker(finish_operation,limits.statistics_slots)

    def admitted(prepared):
        nonlocal depth_count, depth_delta
        for item in prepared:
            if item is None:
                continue
            operation, plan, flow, _, _ = item
            delta=operation.get('frame_count_delta')
            within_budget=_within_operation_budget(intensity,depth_count,depth_delta,version_delta,delta or 0)
            depth=bool(investigate and within_budget and delta is not None and delta>=0 and (
                       getattr(plan,'admitted_stages',None) and plan.operation['target_count'] or
                       flow and has_reference_windows(flow) and operation['target_count']))
            selected_for_work=investigate
            if medium:
                # Positive operations with a comparable window consume the same
                # budget as select(), even when there is no finer frame evidence.
                selected_for_work=bool(flow and ((within_budget and (delta or 0)>0) or depth))
            if depth or (medium and selected_for_work):
                depth_count+=1
                depth_delta+=delta
            yield (*item, selected_for_work, depth)

    if behavior_only:
        def prepare_behavior_summary(operation, receipts=None):
            prepare_without_publication(operation,behavior_receipts=receipts)
            identity=operation['operation_id']
            if html_operations is None or identity in html_operations:
                saved=evidence[identity]
                saved['summary_html'],saved['details_html']=operation_ledger.render_sections(**summary_facts[identity])

        use_batches=getattr(sources,'shared_store',False) and getattr(sources,'query_pool',None) is not None
        behavior_rows=[op for op in operations if behavior_operations is None or op['operation_id'] in behavior_operations]
        LOG.info('stage=operation_statistics operations=%d behavior_operations=%d concurrency=%d behavior_batch=%s',
                 len(operations),len(behavior_rows),workers,use_batches)
        with ThreadPoolExecutor(max_workers=workers,thread_name_prefix='summary-behavior') as pool:
            if use_batches:
                # Keep a case together so its shared captures are loaded once.
                # Run small cases together to fill the preanalysis worker pool.
                by_case=defaultdict(list)
                for operation in behavior_rows:
                    by_case[operation['test_scene_name']].append(operation)
                groups=[]
                for case_operations in by_case.values():
                    if not groups or len(groups[-1])>=workers:
                        groups.append([])
                    groups[-1].extend(case_operations)
                for case_operations in groups:
                    windows_by_source=defaultdict(list)
                    lookup={}
                    planned=pool.map(lambda op:prepare_operation(op,plan_queries=True),case_operations)
                    for operation,queries in zip(case_operations,planned):
                        identity=operation['operation_id']
                        for (sid,start,end),frames in queries.items():
                            key=f'{identity}:{start}:{end}'
                            window=dict(id=key,start_ns=start,end_ns=end)
                            if frames:
                                window['startup_frames']=frames
                            windows_by_source[sid].append(window)
                            lookup[sid,key]=(identity,(sid,start,end))

                    def batch(item):
                        sid,windows=item
                        try:
                            return sid,sources.operation_behavior_batch(sid,windows,check)
                        except native_unit.NativeUnitCancelled:raise
                        except (OSError,RuntimeError,ValueError):
                            check()
                            LOG.exception('stage=operation_behavior_batch status=failed source_id=%s windows=%d',sid,len(windows))
                            return sid,{}

                    receipts={op['operation_id']:{} for op in case_operations}
                    LOG.info('stage=operation_behavior_batch sources=%d windows=%d operations=%d',
                             len(windows_by_source),len(lookup),len(case_operations))
                    for sid,results in map_summary_queries(sources,batch,windows_by_source.items()):
                        for key,receipt in results.items():
                            identity,span=lookup[sid,key]
                            receipts[identity][span]=receipt
                    for _ in pool.map(prepare_behavior_summary,case_operations,receipts.values()):
                        pass
                if behavior_operations is not None:
                    for _ in pool.map(prepare_behavior_summary,
                                      (op for op in operations if op['operation_id'] not in behavior_operations)):
                        pass
            else:
                for _ in pool.map(prepare_behavior_summary,operations):
                    pass
        return with_operation_rows(evidence)

    if workers>1 and (not investigate or getattr(sources, 'query_pool', None) is not None):
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix='summary-operation') as pool:
            if publish_first is not None:
                for start in range(0,len(operations),workers):
                    for _ in pool.map(prepare_operation,operations[start:start+workers]):
                        pass
                publish_saved_findings()
            for start in range(0,len(operations),workers):
                batch=operations[start:start+workers]
                items=pool.map(prepare_followup if publish_first is not None else prepare_without_publication, batch)
                for _ in pool.map(finish_operation, admitted(items)):
                    pass
        # Admission and output order are independent of worker completion.
        order=[operation['operation_id'] for operation in operations]
        statistics={identity:statistics[identity] for identity in order if identity in statistics}
        ledgers={identity:ledgers[identity] for identity in order if identity in ledgers}
    else:
        if publish_first is not None:
            for operation in operations:
                prepare_operation(operation)
            publish_saved_findings()
        for item in admitted(map(prepare_followup if publish_first is not None else prepare_without_publication,
                                 operations)):
            finish_operation(item)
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
            packet, **summary_facts[identity], resources=saved.get('resources'))
        saved['ledger']=dict(schema=packet['schema'],
                             path=path.relative_to(context.run).as_posix(),
                             reconciliation=packet['reconciliation'],test=packet['test'],
                             trace_reads=packet['trace_reads'])
    for identity in statistics:
        if html_operations is not None and identity not in html_operations and identity not in ledgers:
            if saved:=evidence.get(identity):
                for key in ('file_io_html','runnable_html','resource_assessments_html'):
                    saved.pop(key,None)
            continue
        saved=evidence.setdefault(identity,{})
        if identity not in ledgers:
            saved['summary_html'], saved['details_html']=operation_ledger.render_sections(
                **summary_facts[identity], resources=saved.get('resources'))
        if resources := saved.get('resources'):
            saved['details_html'] += operation_resources.render(resources, execution_flow=saved.get('execution_flow'))
        if observed := saved.get('target_frame_resource'):
            scheduler=observed['scheduler']
            vsync=f' Vsync {int(observed["vsync"])}' if observed['vsync'] is not None else ''
            saved['summary_html'] += (
                f'<p>目标代表帧{vsync}（TID {observed["thread_id"]}）在已观测的 '
                f'{scheduler["covered_ns"]/1e6:.3f} ms 内，'
                f'Running {scheduler["running_ns"]/1e6:.3f} ms，Runnable {scheduler["runnable_ns"]/1e6:.3f} ms，'
                f'I/O 等待 {scheduler["io_wait_ns"]/1e6:.3f} ms。此处为目标侧观测。</p>')
        if file_io := saved.pop('file_io_html', None):
            saved['details_html'] += file_io
        if runnable := saved.pop('runnable_html', None):
            saved['details_html'] += runnable
        if assessed := saved.pop('resource_assessments_html', None):
            saved['details_html'] += assessed
    return with_operation_rows(evidence)


def resume_actions(focus, rows):
    """An explicit resume can revisit a failed step on its own saved revision."""
    from .analysis_focus import operation_id
    inputs={operation_id(row):((row.get('operation_evidence') or {}).get('operation_summary') or {}).get('input_id')
            for row in rows}
    investigate=set()
    revise=set()
    for step in focus['review']['next_steps']:
        key=step['operation_id']
        if key not in inputs or key not in focus['deep_operations'] or inputs[key]!=step['input_id']:
            continue
        if step['action']=='resume_investigation':
            investigate.add(key)
        elif step['action']=='operation_revision' and 'summary_revision_failed' in step['gaps']:
            revise.add(key)
    return investigate,revise-investigate


def recover_frame_questions(row, key, inputs, check, limit):
    """A failed delegation can still use the original target-side query allowance."""
    analysis = row.get('agent_analysis') or {}
    evidence = row['operation_evidence']
    review = evidence.get('frame_followup')
    if not review or review.get('route') != 'operation' or analysis.get('status') not in ('failed', 'unavailable'):
        return row
    # Completed/partial professional evidence and previous reads remain authoritative.
    if (not inputs or review['reads'] or analysis.get('frame_comparisons') or
            (evidence.get('operation_summary') or {}).get('last_attempt', {}).get('phase') == 'revised'):
        return row
    candidates = {q['id']:dict(q) for q in review['questions'] if q['status']=='delegated'}
    if not candidates:
        return row
    from .frame_followup import investigate
    local = investigate(dict(review, candidates=candidates), key, inputs, check, has_flow=True,
                        has_endpoint=False, limit=limit, application=row['app_name'])
    local.update(route='failed_delegation', endpoint_configured=review['endpoint_configured'])
    return dict(row, operation_evidence=dict(evidence, frame_followup=local))


def _add_summaries(context,result,*,cancelled=lambda:False,on_progress=None,source_inputs=None,resume_investigation=False,
                   recovery=None,draft=None):
    from .operation_summary import compose_operation_summary

    if not version_summary._eligible(context.manifest,result) or result.get('kind')=='fence-gap':
        return version_summary.add_summary(context,result,cancelled=cancelled)
    has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False
    if not has_baseline and not (result['overview'].get('operation_comparison') or {}).get('rows'):
        return result
    selected=select(result['overview'],has_baseline=has_baseline,
        intensity=context.manifest.get('config',{}).get('analysis_intensity','medium'))
    base=dict(result,overview=_clean(result['overview']))
    version_requested=draft is None and version_summary._version_scope(context.manifest)
    from .summary_framewise import ARCHITECTURE
    framewise=context.manifest.get('config',{}).get('summary_architecture')==ARCHITECTURE
    operations=select(base['overview'],has_baseline=has_baseline,statistics_only=True) if framewise else []
    inputs={row['operation_id']:row for row in operations}
    inputs.update((row['operation_id'],row) for row in selected)
    resources=getattr(context,'summary_resources',None)
    prose_slots=getattr(resources,'prose_slots',None)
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
    staged_comparison=has_baseline and framewise
    forecast=getattr(context,'operation_forecast',None)
    top_five=({op['operation_id'] for op in selected[:5]}
              if staged_comparison and not context.manifest['config'].get('analysis_parent') else set())
    focus=None
    custom=bool(context.manifest['config'].get('analysis_intent_id'))
    if staged_comparison and (draft is not None or custom or (version_requested and context.manifest['config'].get('workbench_agent_policy'))):
        from . import analysis_focus
        receipt_key='analysis_focus' if custom else 'main_agent'
        if draft is not None:
            # Hypothesis only. The real planner still sees the entire catalogue.
            focus=dict(custom=False,goal='comparison',questions=[],review_after_investigation=True,policy=context.config['workbench_agent_policy'],
                       directions={op['operation_id']:'regression' for op in selected})
        else:
            focus,selected=analysis_focus.plan(context,config,operations,selected,check,
                result['overview'].get(receipt_key) if resume_investigation else None,
                problem_groups=result['overview'].get('version_problem_groups'))
        base['overview'][receipt_key]=focus
        for op in selected:
            if questions:=analysis_focus.questions_for(focus,op['operation_id']):
                op.update(focus_questions=questions,planning_basis='user_focus' if custom else 'version_goal')
            inputs[op['operation_id']]=op
    paired={op['operation_id']:[] for op in selected} if staged_comparison else {}
    # Planning may displace default operations. Keep their initial summaries
    # without enrolling them in further frame investigations.
    for key in top_five:
        paired.setdefault(key,[])
    if focus and any(q['metric']=='jank' for q in focus['questions']):
        # Prepare the original candidates in the same pass. Only unanswered
        # questions compete with them for investigation slots.
        for key in focus.get('defaults',()):
            paired.setdefault(key,[])
    prepare_options={'paired_differences':paired} if staged_comparison else {}
    frame_questions={}
    unpaired=set()
    if staged_comparison and source_inputs is not None:
        prepare_options['unpaired']=unpaired
    supply_profiles={}
    if focus and focus.get('policy') in ('version-goal/12','version-goal/13','version-goal/14'):
        prepare_options['supply_profiles']=supply_profiles
    if focus and focus.get('policy') in ('version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
        prepare_options['frame_questions']=frame_questions
    # Later selections cannot change the staged facts on resume. _run binds the
    # final questions separately in the investigation strategy and request.
    staged_inputs=operations if focus and focus.get('review_after_investigation') else inputs.values()
    if draft is not None:
        paths=_prepare(context,base,staged_inputs,check,root=draft.scratch,**prepare_options)
    elif version_requested:
        paths,version_facts=_prepare(context,base,staged_inputs,check,include_version=True,**prepare_options)
    else:
        paths=_prepare(context,base,staged_inputs,check,**prepare_options);version_facts=None
    saved_quick_summary=(resume_investigation and
                         result['overview'].get('operation_summary_completed_stages')==COMPARISON_SUMMARY_STAGES)
    if staged_comparison:
        from .operation_execution_flow import has_reference_windows, operation_trace_comparable
        identities=set(paired)
        if forecast is not None:
            forecast.selected(context.report_platform,top_five,identities,paths)
        snapshot=result if saved_quick_summary else _attach_statistics(context,base,operations,paths,check,investigate=True,
            allow_trace=False,source_inputs=source_inputs,behavior_only=True,behavior_operations=identities,
            application_settings=config,html_operations=identities)
        overview=snapshot['overview']
        comparison=overview.get('operation_comparison') or {}
        # Preserve only this run's completed output if a later stage fails.
        if recovery is None:recovery={}
        recovery['operation_comparison']=dict(comparison)
        if focus and custom:
            focus=analysis_focus.allocate_followup(focus,comparison.get('rows',()))
            for key in focus.get('backfill',()):
                op=dict(inputs[key],rank=len(selected)+1)
                if questions:=analysis_focus.questions_for(focus,key):
                    op.update(focus_questions=questions,planning_basis='user_focus')
                inputs[key]=op
                selected.append(op)
            identities=top_five | {op['operation_id'] for op in selected}
        def available_flow(evidence):
            flow=evidence.get('execution_flow')
            if flow and (flow['windows'] or has_reference_windows(flow)
                         or any(operation_trace_comparable(item) for item in flow['executions'])):
                return flow
        def edit_selected(row):
            check()
            key=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
            if key not in identities:return row
            evidence=row.get('operation_evidence') or {}
            revision=evidence.get('operation_summary') or {}
            published=revision.get('overview') and revision.get('generation_mode')!='statistics_only'
            if saved_quick_summary and focus and 'post_review' in focus and key in saved_selection and published:
                return row
            restrictions=(evidence.get('execution_flow') or {}).get('restricted_pairs',{})
            if restrictions:
                paired[key]=[p for p in paired[key] if p['target_frame'] not in restrictions
                    or p['baseline_frame'] in restrictions[p['target_frame']]]
                evidence=dict(evidence,preanalysis_pair_differences=paired[key])
                row=dict(row,operation_evidence=evidence)
            if key in supply_profiles:
                evidence=dict(evidence,supply_breakdown=supply_profiles[key])
                row=dict(row,operation_evidence=evidence)
            if key in frame_questions:
                from .frame_followup import complete_lock_pairs, complete_point_pairs, investigate
                policy=context.manifest['config']
                limit=policy.get('iterative_analysis',{}).get('max_representatives_per_group',3)
                followup=evidence.get('frame_followup')
                if followup is None:
                    local_first=policy.get('workbench_agent_policy') in ('version-goal/13','version-goal/14')
                    questions=frame_questions[key]
                    if restrictions:
                        questions=dict(questions,candidates={k:q for k,q in questions.get('candidates',{}).items()
                            if restrictions.get(q['observation_id'])!=[]})
                    followup=investigate(questions,key,source_inputs,check,
                        has_flow=bool(available_flow(evidence)),
                        has_endpoint=not local_first and bool((policy.get('codrax') or {}).get('executables')),
                        application=row['app_name'],limit=limit)
                    if local_first:
                        followup.update(route='workbench_first',endpoint_configured=bool((policy.get('codrax') or {}).get('executables')))
                complete_lock_pairs(paired[key],followup,source_inputs,check,row['app_name'],limit)
                complete_point_pairs(paired[key],followup,source_inputs,check,row['app_name'],limit)
                evidence=dict(evidence,frame_followup=followup)
                row=dict(row,operation_evidence=evidence)
            if key in unpaired and 'independent_comparisons' not in evidence:
                from .operation_independent import compare_unpaired
                limit=context.manifest['config'].get('iterative_analysis',{}).get('max_representatives_per_group',3)
                independent=compare_unpaired(paths[key][0],row,source_inputs,check,limit)
                if independent:
                    evidence=dict(evidence,independent_comparisons=independent)
                    row=dict(row,operation_evidence=evidence)
            differences=paired[key]
            if saved_quick_summary and published and (
                    differences==evidence.get('preanalysis_pair_differences',[])):
                return row
            if differences:
                row=dict(row,operation_evidence=dict(evidence,preanalysis_pair_differences=differences))
            if focus and inputs[key].get('focus_questions'):
                if custom or focus.get('policy') in ('version-goal/8','version-goal/9','version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
                    questions=inputs[key]['focus_questions']
                    if not (saved_quick_summary and 'focus_facts' in evidence and evidence.get('focus_questions')==questions):
                        row=analysis_focus.measure(row,questions,source_inputs,check)
                    if focus.get('policy') in ('version-goal/6','version-goal/7','version-goal/8','version-goal/9','version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
                        row['operation_evidence']['focus_facts']=analysis_focus.summary_facts(row)
                else:
                    row=dict(row,operation_evidence=dict(row.get('operation_evidence') or {},
                             focus_questions=inputs[key]['focus_questions']))
            options = {}
            if (config or {}).get('operation_harness') == 'langgraph':
                options.update(source_inputs=source_inputs, prepared_input=paths[key][0])
            elif (focus or {}).get('policy') in ('version-goal/13','version-goal/14'):
                options['source_inputs'] = source_inputs
            if forecast is not None and (context.report_platform,key) in forecast.tasks:
                options['predicted']=lambda identity:forecast.match(context.report_platform,key,identity,paths[key][0])
            row=compose_operation_summary(row,config,check,has_baseline=True,
                execution_coverage=overview.get('operation_execution_coverage'), **options)
            return analysis_focus.link_findings(row,config,check) if focus and custom else row
        saved_selection=identities.copy() if saved_quick_summary else set()
        rows=map_operation_rows(comparison.get('rows',()),edit_selected,candidates=len(identities),phase='first',slots=prose_slots)
        if draft is not None:
            row,=rows
            key=selected[0]['operation_id']
            summary=(row.get('operation_evidence') or {}).get('operation_summary') or {}
            if summary.get('last_attempt',{}).get('status')!='succeeded':
                return
            draft.report=dict(operation_evidence=row['operation_evidence'],operation_statistics=row['operation_statistics'])
            draft.first.set_result((summary,digest(paths[key][0])))
            LOG.warning('stage=operation_forecast status=ready op=%s platform=%s elapsed_s=%.3f',
                        key,context.report_platform,monotonic()-draft.started)
            check()
        recovery['operation_comparison']['rows']=rows
        def available_flows(candidates):
            flows={}
            for row in candidates:
                key=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
                if key not in identities:continue
                if row.get('unbound_executions') and row['target_count']:
                    flows[key]=None
                elif flow:=available_flow(row.get('operation_evidence') or {}):
                    flows[key]=flow
                elif (focus and focus.get('policy') in ('version-goal/13','version-goal/14') and row.get('target_count',0)>0
                      and (row.get('operation_evidence') or {}).get('execution_flow',{}).get('executions')):
                    # No comparable business window. Only an independently bounded target frame is eligible.
                    flows[key]=None
            return flows
        def prepare_extra(extra,rows,first_rank):
            # All inputs were staged in one pass. Read only the newly chosen operations.
            from .operation_ledger import summary_pair_differences
            extra_keys=set(extra)
            sources={s['source_id']:s for s in context.manifest.get('sources',())}
            for rank,key in enumerate(extra,start=first_rank):
                op=dict(inputs[key],rank=rank,focus_questions=analysis_focus.questions_for(focus,key),
                        planning_basis='user_focus' if custom else 'version_goal')
                inputs[key]=op
                identities.add(key)
                paired[key]=[]
                with paths[key][0].open(encoding='utf-8') as stream:
                    next(stream)
                    for line in stream:
                        check()
                        paired[key].extend(summary_pair_differences(json.loads(line),sources,point_followup=key in frame_questions))
            more=_attach_statistics(context,snapshot,[inputs[k] for k in extra],paths,check,investigate=True,
                allow_trace=False,source_inputs=source_inputs,behavior_only=True,behavior_operations=extra_keys,
                application_settings=config,html_operations=extra_keys)
            candidates=[r for r in more['overview']['operation_comparison']['rows']
                        if analysis_focus.operation_id(r) in extra_keys]
            fresh={analysis_focus.operation_id(r):r for r in
                   map_operation_rows(candidates,edit_selected,candidates=len(candidates),phase='extra',slots=prose_slots)}
            rows=[fresh.get(analysis_focus.operation_id(r),r) for r in rows]
            return rows,available_flows(fresh.values())

        eligible_flows=available_flows(rows)
        enabled=(context.manifest['config'].get('codrax') or {}).get('executables')
        if focus and custom and focus.get('policy')=='version-goal/7' and not saved_quick_summary:
            from .goal_review import observations
            resolved=list(focus.get('statistics_only',()))
            for row in rows:
                key=analysis_focus.operation_id(row)
                if key not in eligible_flows or key in focus.get('defaults',()) or key in resolved:
                    continue
                queries=analysis_focus.questions_for(focus,key)
                if queries and all(not observations(row,q)[1] for q in queries):
                    resolved.append(key)
            focus=dict(focus,statistics_only=resolved)
        if draft is None and focus and enabled and not saved_quick_summary and (
                'operation_limit' in focus or (not custom and eligible_flows)):
            focus=analysis_focus.refine(focus,rows,config,check,eligible=eligible_flows)
            if extra:=focus.get('added'):
                rows,flows=prepare_extra(extra,rows,len(selected)+1)
                selected.extend(inputs[key] for key in extra)
                eligible_flows.update(flows)
        if focus and 'operation_limit' in focus:
            if 'deep_operations' not in focus:
                focus=dict(focus,deep_operations=[op['operation_id'] for op in selected if enabled
                           and op['operation_id'] in eligible_flows and op['operation_id'] not in focus.get('statistics_only',())])
            eligible_flows={key:eligible_flows[key] for key in focus['deep_operations'] if key in eligible_flows}
        overview=dict(overview,operation_comparison=dict(comparison,rows=rows))
        recovery['operation_comparison']=overview['operation_comparison']
        if version_requested and not saved_quick_summary:
            from .version_comparison_scope import account as account_scope
            by_id={stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation'])):row
                   for row in rows}
            account,_=account_scope(version_facts[0],context.manifest,by_id,overview.get('version_comparison') or {},check)
            summary=version_summary._deterministic_version_summary(account,rows,[],behavior_only=True)
            if config:
                from .summary_editor import edit
                html,receipt=edit(config,summary['html'],check)
                summary=dict(summary,html=html,editor_receipt=receipt)
                if receipt['status']=='langchain_verified':
                    summary['generation_mode']='langchain_verified_operations'
            summary['preliminary']=True
            summary['html']=version_summary._scope_html(account,overview.get('version_comparison') or {})+summary['html']
            if directory:=overview.get('version_problem_groups'):
                version_summary.publish_problem_groups(summary,directory,rows,result['frame_problem_index'])
            overview.update(version_execution_account=account,agent_version_summary=summary)
        overview['operation_summary_completed_stages']=COMPARISON_SUMMARY_STAGES
        recovery['operation_summary_completed_stages']=COMPARISON_SUMMARY_STAGES
        if draft is None and focus:
            # This snapshot precedes both admission and version synthesis.
            analysis_focus.publish(overview,focus,final=focus.get('policy') not in ('version-goal/8','version-goal/9','version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14') and not (eligible_flows and enabled))
        snapshot=dict(snapshot,overview=overview)
        if on_progress is not None and not saved_quick_summary:
            try:
                on_progress(snapshot,finished=len(selected),total=len(selected))
            except native_unit.NativeUnitCancelled:
                raise
            except Exception:
                check();LOG.exception('stage=summary_refresh status=deferred')
        check()
        base=snapshot

    configuration=context.manifest['config']
    if staged_comparison:
        version_retry={}
        if resume_investigation and focus and focus.get('final') and focus.get('policy') in ('version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
            for step in focus.get('review',{}).get('next_steps',()):
                if step['action']=='version_review' and step['input_id'] and 'version_warning' in step['gaps']:
                    version_retry['retry_version_input']=step['input_id']
        focused_summary=version_requested and config and any(
            evidence.get('focus_facts') or (focus and focus.get('policy') in ('version-goal/11','version-goal/12','version-goal/13','version-goal/14') and
                ((evidence.get('operation_summary') or {}).get('finding_ir') or {}).get('items'))
            for row in base['overview']['operation_comparison']['rows']
            if (evidence:=row.get('operation_evidence')))
        if configuration.get('analysis_intensity')=='low':
            return base
        admitted=[]
        targets={}
        if focus and focus.get('policy') in ('version-goal/12','version-goal/13','version-goal/14'):
            for row in base['overview']['operation_comparison']['rows']:
                followup=(row.get('operation_evidence') or {}).get('frame_followup') or {}
                targets[analysis_focus.operation_id(row)]=[
                    {k:q[k] for k in ('observation_id','source_id','start_ns','end_ns','phase','state','probe')}
                    for q in followup.get('questions',()) if q['status'] in ('delegated','partial') and 'probe' in q]
        answered={(item['operation_id'],answer['question_id'])
                  for answer in base['overview']['analysis_focus']['answers']
                  for item in answer['operations'] if item['status']=='answered'} if focus and custom else set()
        for operation in selected:
            if focus and operation['operation_id'] in focus.get('followups',{}):
                operation=dict(operation,focus_questions=analysis_focus.questions_for(focus,operation['operation_id']))
            if focus and custom and operation.get('focus_questions'):
                unresolved=[q for q in operation['focus_questions'] if (operation['operation_id'],q['id']) not in answered]
                if not unresolved and operation['operation_id'] not in focus['defaults']:
                    continue
                operation=dict(operation,focus_questions=unresolved)
            if operation['operation_id'] in configuration.get('operation_focus_ids',()):
                operation=dict(operation,planning_basis='user_focus')
            if operation['operation_id'] in eligible_flows:
                flow=eligible_flows[operation['operation_id']]
                if questions:=targets.get(operation['operation_id']):
                    operation=dict(operation,attribution_targets=questions)
                admitted.append(dict(operation,execution_flow=flow,focused_investigation=True,
                    **(dict(single_frame_only=True) if flow is None else {})))
        selected=admitted
        if forecast:
            deep={op['operation_id'] for op in selected}
            for (platform,key),item in forecast.tasks.items():
                if platform==context.report_platform and (key not in deep or (platform,key) not in forecast.reused):
                    item.stop.set()
        if not selected or not (configuration.get('codrax') or {}).get('executables'):
            if draft is not None:return
            if focus:
                analysis_focus.publish(base['overview'],focus,final=True)
            if focused_summary:
                updated=version_summary.add_investigation(context,base,version_facts,config,cancelled=stopped,
                                                          allow_trace_supplement=False,**version_retry)
                if focus.get('policy') in ('version-goal/7','version-goal/8','version-goal/9','version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
                    analysis_focus.publish(updated['overview'],focus,final=True)
                return updated
            return base

    saved_analyses={}
    if resume_investigation or staged_comparison:
        for row in (result if resume_investigation else base)['overview']['operation_comparison']['rows']:
            identity=stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation']))
            saved_analyses[identity]=row.get('agent_analysis') or {}
    if not staged_comparison:
        if resume_investigation and not result['overview'].get('operation_summary_deep_pending'):
            base=result
        else:
            base=_attach_statistics(context,base,operations,paths,check,source_inputs=source_inputs,
                html_operations={operation['operation_id'] for operation in selected})
    analyses={op['operation_id']:saved_analyses[op['operation_id']] for op in selected} if resume_investigation else {}
    publication_lock=RLock();completed_operations=set()
    def publish_progress(snapshot=None):
        if on_progress is None:return
        try:
            if snapshot is None:snapshot=_attach(base,selected,dict(analyses),keep_statistics=staged_comparison)
            on_progress(snapshot,finished=len(completed_operations),total=len(selected))
        except native_unit.NativeUnitCancelled:raise
        except Exception:
            check();LOG.exception('stage=summary_refresh status=deferred')
    def observe_operation(operation,analysis):
        with publication_lock:
            analyses[operation['operation_id']]=analysis
            publish_progress()
    if framewise and not resume_investigation:
        publish_progress()
    from .summary_scan import SummaryFrameScans
    scans=SummaryFrameScans(context.manifest.get('sources',[]),context.manifest.get('config',{}))
    from .summary_sources import SummarySourceInputs
    scans.source_inputs=source_inputs or SummarySourceInputs.for_context(context)
    from .summary_codrax import CodraxSummaryInvestigations
    investigations=None if framewise else CodraxSummaryInvestigations(context.run,context.manifest,version_facts[0],selected,
        result.get('sources') or [],stopped,has_baseline=has_baseline,compute_admission=getattr(context,'compute_admission',None))
    from perfsage.codrax_capacity import endpoint_pool_capacity
    from .codrax_runner import validate_config
    try:
        endpoints=validate_config(dict(context.manifest['config'].get('codrax') or {},enabled=False))['executables']
        slots=endpoint_pool_capacity(endpoints)
    except (ValueError,TypeError,OSError):
        # Keep configuration failures inside the existing per-operation result
        # path so saved statistics and the version report can still publish.
        slots=0
    concurrency=max(1,len(selected) if framewise else min(len(selected),slots))
    LOG.info('stage=operation_summary_admission operations=%d codrax_slots=%d concurrency=%d',
        len(selected),slots,concurrency)
    pool=ThreadPoolExecutor(max_workers=concurrency,thread_name_prefix='report-summary')
    futures={}
    from .frame_problem_index import representative_targets
    representatives=representative_targets(result)
    def dispatch(batch,completed=None):
        futures.clear()
        from .trace_frame_analysis import investigation_manifest
        frame_manifest = None
        decisions=staged_comparison and configuration.get('workbench_agent_policy') in ('version-goal/13','version-goal/14')
        decision_rows={analysis_focus.operation_id(r):r for r in base['overview']['operation_comparison']['rows']} if decisions else {}
        for operation in batch:
            check()
            path,count=paths[operation['operation_id']]
            kwargs=dict(on_progress=lambda analysis,op=operation:observe_operation(op,analysis)) if framewise and on_progress is not None else {}
            if framewise and representatives:kwargs['representative_targets']=representatives
            if operation.get('single_frame_only'):
                if frame_manifest is None:
                    frame_manifest=investigation_manifest(context.manifest,result)
                kwargs['frame_manifest']=frame_manifest
            if decisions:kwargs['decision_row']=decision_rows[operation['operation_id']]
            if draft is not None:kwargs['draft']=draft
            if resume_investigation or staged_comparison:
                kwargs['saved_investigation']=saved_analyses[operation['operation_id']]
            futures[pool.submit(_run,context,operation,path,count,config,stopped,scans,investigations,**kwargs)]=operation
        for future in as_completed(futures):
            operation=futures[future]
            try:
                analysis=future.result()
            except native_unit.NativeUnitCancelled:
                stop.set();raise
            except Exception as exc:
                LOG.warning('operation summary unavailable: %s',exc);analysis=dict(status='failed')
            if completed is not None:
                completed(operation['operation_id'],analysis)
            with publication_lock:
                analyses[operation['operation_id']]=analysis
                completed_operations.add(operation['operation_id'])
                publish_progress()
        check()

    def investigate_and_revise(batch,revision_only=()):
        from .summary_investigation_json import rank_investigations
        overview=base['overview']
        ranks={op['operation_id']:op['rank'] for op in selected}

        def investigate(completed):
            for key in ranks:
                if key in revision_only:
                    completed(key,analyses[key])
            dispatch(batch,completed)
            return _attach(base,selected,analyses,keep_statistics=True)

        def revise(row,identity,receipt):
            check()
            if draft is not None:
                if receipt.get('status')!='succeeded' or receipt.get('generation_in_progress'):
                    return row
                draft.report['agent_analysis']=receipt
                if receipt.get('synthesis_status','complete')!='complete':
                    return row
                draft.analysis=receipt
                LOG.warning('stage=operation_forecast status=deep_ready op=%s platform=%s elapsed_s=%.3f',
                            identity,context.report_platform,monotonic()-draft.started)
            row=_attach_analysis(row,receipt,ranks[identity])
            analysis=row['agent_analysis']
            if focus and focus.get('policy') in ('version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
                row=recover_frame_questions(row,identity,scans.source_inputs,check,
                    configuration.get('iterative_analysis',{}).get('max_representatives_per_group',3))
            if focus and identity in focus.get('followups',{}):
                row=dict(row,operation_evidence=dict(row['operation_evidence'],
                    focus_questions=analysis_focus.questions_for(focus,identity)))
            if focus and focus.get('policy') in ('version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14') and row['operation_evidence'].get('resource_review'):
                from .resource_review import with_paired_evidence
                evidence = row['operation_evidence']
                review = with_paired_evidence(evidence['resource_review'], analysis, identity)
                row = dict(row, operation_evidence=dict(evidence, resource_review=review))
            options={}
            if forecast and (context.report_platform,identity) in forecast.reused:
                options['predicted']=lambda input_id:forecast.match_revision(context.report_platform,identity,input_id)
            row=compose_operation_summary(row, config, check, has_baseline=True, investigation=analysis,
                                          execution_coverage=overview.get('operation_execution_coverage'),
                                          source_inputs=scans.source_inputs,**options)
            if draft is not None:
                revision=row['operation_evidence']['operation_summary']
                if revision.get('phase')=='revised' and revision.get('last_attempt',{}).get('status')=='succeeded':
                    draft.revision=revision
                    LOG.warning('stage=operation_forecast status=revised_ready op=%s platform=%s elapsed_s=%.3f',
                                identity,context.report_platform,monotonic()-draft.started)
            if focus and custom:
                row=analysis_focus.link_findings(row,config,check)
            if ranked:=rank_investigations(analysis.get('frame_comparisons') or (),compare=True):
                row=dict(row,operation_evidence=dict(row['operation_evidence'],codrax_ranked_comparisons=ranked))
            if draft is not None and draft.revision:
                draft.report['operation_evidence']=row['operation_evidence']
            return row

        return revise_while_investigating(base,investigate,revise,check,slots=prose_slots)

    try:
        post=(focus or {}).get('post_review') or {}
        revision_only=set()
        if resume_investigation:
            completed_operations.update(post.get('finished',()))
            if (staged_comparison and focus and focus.get('final') and focus.get('policy') in ('version-goal/11','version-goal/12','version-goal/13','version-goal/14')
                    and 'next_steps' in focus.get('review',{})):
                retry,revision_only=resume_actions(focus,base['overview']['operation_comparison']['rows'])
                completed_operations.update(focus['deep_operations'])
                completed_operations.difference_update(retry)
                revision_only.intersection_update(analyses)
            elif post and focus.get('final'):
                completed_operations.update(focus['deep_operations'])
        pending=[op for op in selected if op['operation_id'] not in completed_operations]
        if not staged_comparison:
            dispatch(pending)
            combined=_attach(base,selected,analyses,revise=framewise)
        if staged_comparison:
            combined=investigate_and_revise(pending,revision_only)
            if draft is not None:return
            adaptive=(focus or {}).get('policy') in ('version-goal/7','version-goal/8','version-goal/9','version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14')
            review_next=not post or (adaptive and post.get('admitted') and not focus.get('final'))
            while focus and focus.get('review_after_investigation') and focus['status']=='planned' and review_next:
                review_next=False
                rows=combined['overview']['operation_comparison']['rows']
                changes=analysis_focus.new_evidence(base['overview']['operation_comparison']['rows'],rows,focus,check)
                focus=analysis_focus.refine(focus,rows,config,check,new_findings=changes,
                                            scopes=context.manifest.get('local_scopes') or ())
                decision=focus['post_review']
                if extra:=decision['added']:
                    rows,flows=prepare_extra(extra,rows,len(focus['selected'])+len(focus.get('backfill',()))-len(extra)+1)
                    batch=[dict(inputs[key],execution_flow=flows[key],focused_investigation=True,
                                **(dict(single_frame_only=True) if flows[key] is None else {}))
                           for key in extra if key in flows]
                    decision.update(finished=focus['deep_operations'],admitted=[op['operation_id'] for op in batch])
                    focus=dict(focus,deep_operations=focus['deep_operations']+decision['admitted'])
                    overview=combined['overview']
                    combined=dict(combined,overview=dict(overview,
                        operation_comparison=dict(overview['operation_comparison'],rows=rows)))
                    if batch:
                        selected.extend(batch)
                        analyses.update((analysis_focus.operation_id(row),row['agent_analysis']) for row in rows
                                        if row.get('agent_analysis'))
                        analysis_focus.publish(combined['overview'],focus,final=False)
                        base=combined
                        publish_progress(combined)
                        check()
                        combined=investigate_and_revise(batch)
                        review_next=adaptive
                    else:
                        decision['reason']='no_window'
            rows=combined['overview']['operation_comparison']['rows']
            has_structured_evidence=False
            for row in rows:
                if not row.get('agent_analysis'):
                    continue
                revision=(row.get('operation_evidence') or {}).get('operation_summary') or {}
                if (revision.get('finding_ir',{}).get('items') or
                        revision.get('last_attempt',{}).get('investigation',{}).get('with_structured_evidence') or
                        (revision.get('phase')=='revised' and (row['agent_analysis'].get('operation_planning') or {}).get('checks'))):
                    has_structured_evidence=True
                    break
            default_review=focus and focus.get('policy') in ('version-goal/8','version-goal/9','version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14')
            if focus:
                pending_version=version_requested and (has_structured_evidence or focused_summary)
                analysis_focus.publish(combined['overview'],focus,final=not (default_review and pending_version))
            if not version_requested:
                return combined
            if not has_structured_evidence and not focused_summary:
                quick=combined['overview'].get('agent_version_summary') or {}
                if quick.get('html') and not quick.get('investigation_coverage'):
                    summary=version_summary.with_investigation_coverage(quick,rows,check)
                    combined['overview']['agent_version_summary']=summary
                return combined
            publish_progress(combined)
            updated=version_summary.add_investigation(context,combined,version_facts,config,cancelled=stopped,
                                                      allow_trace_supplement=False,**version_retry)
            outcome=updated['overview']['agent_version_summary']
            if outcome.get('generation_mode')=='saved_operation_rollup':
                if not default_review:
                    return combined
                # Preserve the richer preliminary version without losing the failed synthesis receipt.
                previous=combined['overview']['agent_version_summary']
                retained=dict(previous,synthesis_status='partial',error_type=outcome.get('error_type'))
                updated=dict(combined,overview=dict(combined['overview'],agent_version_summary=retained))
            if focus:
                analysis_focus.publish(updated['overview'],focus,final=True)
            return updated
        if not version_requested:return combined
        if any((row.get('operation_evidence') or {}).get('summary_revision')==2
               for row in (combined['overview'].get('operation_comparison') or {}).get('rows', ())):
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
