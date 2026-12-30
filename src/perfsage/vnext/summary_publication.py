"""Publish recoverable summary snapshots through the existing publication fence."""
import logging
import json
from contextlib import nullcontext
from pathlib import Path
from time import monotonic, time
from threading import BoundedSemaphore, Event, Lock, RLock

from perfsage import native_unit
from perfsage.report_recovery import atomic_json
from .execution_control import check_cancelled

LOG=logging.getLogger(__name__)
NAME='summary-progress.json'
SUMMARY_INPUT='summary-input.json'
PUBLISHED_FRAME_RESUME='published_frame_investigation'
FRAME_HEADER=('schema','frame_card_schema','status','run_id','analysis_fingerprint')


def save_summary_input(context,result,cancelled,*,stage,completed=()):
    """Freeze the summary projection, not another copy of the frame population."""
    from perfsage.report_recovery import fenced_json
    from .frame_card_report import CardRecords
    rows=result.get('findings')
    if not isinstance(rows,CardRecords) or not (context.run/'native-unit-order.json').is_file():return
    paths=rows.source.io_paths
    snapshot=dict(schema='summary-input/1',progress=dict(stage=stage,completed=list(completed)),
        result={k:v for k,v in result.items() if k!='findings'},
        headers=[ref['header_sha256'] for ref in rows.source.references],
        baseline_summaries=rows.baseline_summaries,platform_units=rows.platform_units,
        inode_names=None if paths is None else {
            source:[[dev,ino,name] for (dev,ino),name in names.items()]
            for source,names in paths.names.items() if names})
    fenced_json(context.run/SUMMARY_INPUT,snapshot,context.publication_guard,
                lambda:check_cancelled(cancelled),ensure_ascii=False,separators=(',',':'))


def restore_summary_input(run,manifest,fingerprint,cancelled):
    """Only a matching immutable unit order may supply the saved frame reader."""
    from .completed_reports import CompletedReportSource
    from .frame_card_report import CardRecords
    from .frame_card_records import SCHEMA
    from .inode_paths import InodePaths
    from .native_checkpoints import _document
    from .completed_frames import _read_path
    snapshot=_document(run/SUMMARY_INPUT)
    result=snapshot['result']
    if (snapshot['schema']!='summary-input/1' or result['run_id']!=run.name
            or result['frame_card_schema']!=SCHEMA or result['analysis_fingerprint']!=fingerprint):
        return None
    order=_document(run/'native-unit-order.json')
    if (order['schema']!='native-analysis-unit-order/1' or order['analysis_fingerprint']!=fingerprint
            or order['implementation']!=native_unit.implementation_identity()):return None
    refs=order['receipts']
    if snapshot['headers']!=[ref['header_sha256'] for ref in refs]:
        raise ValueError('summary input differs from committed frame headers')
    for ref in refs:
        check_cancelled(cancelled)
        if ref['analysis_fingerprint']!=fingerprint or Path(ref['path'])!=_read_path(run,ref):
            raise ValueError('summary input differs from frozen frame location')
    source=CompletedReportSource(refs,cancelled)
    if snapshot['inode_names'] is not None:
        source.io_paths=InodePaths(manifest['sources'],cancelled)
        source.io_paths.names={key:{(dev,ino):name for dev,ino,name in names}
                               for key,names in snapshot['inode_names'].items()}
    rows=CardRecords(source)
    rows.platform_units=snapshot['platform_units']
    rows.baseline_summaries=snapshot['baseline_summaries']
    return dict(result,findings=rows),snapshot['progress']


def published_frame_input(run, *, preview=False):
    """Read the saved frame report input without consulting the current native kernel."""
    from perfsage.output_branding import report_path
    from .frame_card_records import SCHEMA
    from .result_store import ResultReader
    from .run_store import read_json
    from ijson.common import JSONError
    run=Path(run)
    try:
        if not report_path(run).is_file():return None
        if read_json(run/'import.json').get('run_id')!=run.name:return None
        reader=ResultReader(run/'analysis.json')
        if preview:
            result=reader.read_scalar_header(FRAME_HEADER)
            # Older layouts are candidates. The action checks the saved result before resuming.
            if result is None or result.get('schema')!='perfsage-vnext-analysis/1':
                return {'run_id':run.name}
        else:
            result=reader.read(('kind','run_id','status','frame_card_schema','analysis_fingerprint'))
        if (result.get('run_id')==run.name
                and result.get('status') in ('succeeded','partial') and result.get('frame_card_schema')==SCHEMA
                and result.get('kind') not in ('startup','fence-gap') and result.get('analysis_fingerprint')):
            return result
    except (OSError,ValueError,TypeError,AttributeError,JSONError):return None
    return None


def empty_jank_scope(layout,overview):
    """Detected frames and execution rows can exist even when neither side has jank."""
    counts=overview.get('version_comparison') or {}
    return (layout.get('metric_kind')=='jank' and counts.get('target_frame_count')==0
            and (layout.get('has_baseline') is False or counts.get('baseline_frame_count')==0))


def _summary_requested(manifest,capture_case_receipt):
    config=manifest.get('config') or {}
    from .version_summary import _version_scope
    is_single=bool(manifest.get('sources')) and all(source.get('side')=='target' for source in manifest['sources'])
    return (not capture_case_receipt and (_version_scope(manifest) and is_single
            or config.get('summary_architecture')=='langchain-framewise-codrax/1'
            and config.get('analysis_intensity')!='low'
            and (_version_scope(manifest) or config.get('analysis_intensity','medium')=='high')))


def summary_publication_pending(manifest,result,marker,*,capture_case_receipt=False):
    """Whether saved native success still lacks its required summary receipt."""
    if not _summary_requested(manifest,capture_case_receipt):return False
    if empty_jank_scope(result.get('report_layout') or {},result.get('overview') or {}):return False
    from .version_summary import _eligible
    from .trace_frame_analysis import eligible as ordinary_trace
    from .single_version_summary import eligible as single_version
    if not single_version(manifest,result) and (
            (manifest.get('config') or {}).get('analysis_intensity')=='low'
            or not _eligible(manifest,result) and not ordinary_trace(manifest,result)):return False
    run_id=manifest.get('run_id') or result.get('run_id')
    return not (run_id and isinstance(marker,dict) and marker.get('run_id')==run_id
                and marker.get('terminal_published') is True)


def summary_run_pending(run,*,capture_case_receipt=False,preview=False):
    """Read saved metadata only; absent analysis cannot prove resumability."""
    from .run_store import read_json
    from .result_store import ResultReader
    from ijson.common import JSONError
    run=Path(run)
    try:
        manifest=read_json(run/'import.json')
        if (not isinstance(manifest,dict) or not isinstance(manifest.get('config'),dict)
                or manifest.get('run_id')!=run.name
                or not _summary_requested(manifest,capture_case_receipt)):return False
        marker=None
        try:
            with (run/NAME).open('rb') as stream:payload=stream.read(16385)
            if len(payload)<=16384:marker=json.loads(payload)
        except (OSError,ValueError,TypeError):pass
        if isinstance(marker,dict) and marker.get('run_id')==run.name and marker.get('terminal_published') is True:
            return False
        reader=ResultReader(run/'analysis.json')
        if preview:
            header=reader.read_scalar_header(FRAME_HEADER)
            if header is None or header.get('schema')!='perfsage-vnext-analysis/1':return True
            return header['run_id']==run.name and bool(header['frame_card_schema'])
        result=reader.read(('kind','frame_card_schema','overview','run_id','report_layout'))
        return result.get('run_id')==run.name and summary_publication_pending(
            manifest,result,marker,capture_case_receipt=capture_case_receipt)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,JSONError):return False


def version_summary_retryable(manifest,result,*,replay=False):
    """Explicit retry of failed synthesis or a superseded operation-rollup policy."""
    from .frame_card_records import SCHEMA
    from .version_summary import TWO_STEP_POLICY,_eligible,_two_step_enabled,_version_scope
    if not _version_scope(manifest) or manifest.get('config',{}).get('analysis_intensity')=='low':return False
    if (not _summary_requested(manifest,False) or result.get('status')!='succeeded'
            or result.get('frame_card_schema')!=SCHEMA or not _eligible(manifest,result)):return False
    overview=result.get('overview') or {};version=overview.get('agent_version_summary') or {}
    if empty_jank_scope(result.get('report_layout') or {},overview):return False
    retry_pending=(version.get('status')=='pending' and version.get('generation_in_progress') is True
        and version.get('generation_mode')=='version_summary_retry')
    from .summary_agent import OPERATION_ROLLUP_POLICY
    two_step=_two_step_enabled(result)
    policy=TWO_STEP_POLICY if two_step else OPERATION_ROLLUP_POLICY
    superseded=(version.get('status')=='succeeded'
        and version.get('input_coverage')=='saved_operation_statistics_and_codrax_results'
        and version.get('operation_rollup_policy')!=policy)
    if not replay and not retry_pending and not superseded and version.get('synthesis_status') not in ('partial','unavailable') and version.get('status')!='failed':return False
    analyses=[row.get('agent_analysis') for row in (overview.get('operation_comparison') or {}).get('rows') or []
        if row.get('agent_analysis')]
    if analyses:return True
    from .version_summary import _saved_findings
    return two_step and (any(_saved_findings(row) for row in overview['operation_comparison']['rows'])
                         or any(item['behavior_difference'] for item in
                                (overview.get('version_execution_account') or {}).get('operation_behavior', ())))


def _coverage_facts(value):
    # Only this explicit presentation label changed; IDs, counts and windows
    # remain part of the retry proof, including nested execution rows.
    if isinstance(value,dict):return {key:_coverage_facts(item) for key,item in value.items() if key!='execution_label'}
    if isinstance(value,list):return [_coverage_facts(item) for item in value]
    return value


def _version_retry_manifest(run):
    from .run_store import read_json
    from .version_summary import _version_scope

    manifest=read_json(run/'import.json')
    if (manifest.get('run_id')==run.name and _version_scope(manifest)
            and manifest.get('config',{}).get('analysis_intensity')!='low'
            and _summary_requested(manifest,False)):
        return manifest
    return None


def _version_retry_reader(run):
    from .frame_card_records import SCHEMA
    from .result_store import ResultReader

    reader=ResultReader(run/'analysis.json')
    header=reader.read_scalar_header(FRAME_HEADER)
    if header is not None and header.get('schema')=='perfsage-vnext-analysis/1':
        if (header['run_id']!=run.name or header['status']!='succeeded'
                or header['frame_card_schema']!=SCHEMA):return None
    return reader


def version_summary_retry_candidate(run):
    """Offer an explicit retry check from the saved header and packet paths."""
    run=Path(run)
    try:
        if _version_retry_manifest(run) is None or _version_retry_reader(run) is None:return False
        # Legacy layouts that lack the ordered header also defer the proof.
        roots=[run/'operation-summaries',*(run/'platforms'/key/'operation-summaries' for key in ('harmony','guest'))]
        return any(request.with_name('input.jsonl').is_file()
                   for root in roots
                   for pattern in ('version-investigation-*/request.json',
                                   'version-retry-*/version-investigation-*/request.json')
                   for request in root.glob(pattern) if request.is_file())
    except (OSError,ValueError,TypeError,KeyError,AttributeError):return False


def version_summary_retry_input(run,result=None,*,replay=False):
    """Verify a saved version packet and return its bounded facts receipt."""
    from ijson.common import JSONError
    run=Path(run)
    try:
        manifest=_version_retry_manifest(run)
        if manifest is None:return None
        if (run/'platforms').is_dir():
            if result is None:
                reader=_version_retry_reader(run)
                if reader is None:return None
                result=reader.read(('kind','frame_card_schema','report_layout','platform_reports',
                    'run_id','status','analysis_fingerprint','overview'))
            if reports:=result.get('platform_reports'):
                proofs={}
                for platform,scoped in reports.items():
                    directories=sorted((run/'platforms'/platform/'operation-summaries').rglob('version-investigation-*'),reverse=True)
                    proof=_version_summary_retry_receipt(run,manifest,{**result,**scoped},directories,replay=replay)
                    if proof:proofs[platform]=proof
                return {'platform_proofs':proofs} if proofs else None
        directories=sorted((run/'operation-summaries').rglob('version-investigation-*'),reverse=True)
        if not directories:return None
        return _version_summary_retry_receipt(run,manifest,result,directories,replay=replay)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,JSONError):pass
    return None


def _version_summary_retry_receipt(run,manifest,result,directories,*,replay=False):
    from .run_store import read_json
    from .importer import digest
    if result is None:
        reader=_version_retry_reader(run)
        if reader is None:return None
        result=reader.read(('kind','frame_card_schema','report_layout','overview','run_id','status','analysis_fingerprint'))
    if result.get('run_id')!=run.name or not version_summary_retryable(manifest,result,replay=replay):return None
    from .contracts import stable_id
    from .summary_investigation_json import rank_investigations
    from .version_summary import _operation_frame_handoff,_saved_findings
    operations={stable_id('operation',(row['app_name'],row['test_scene_name'],row['atom_scene_operation'])):row
        for row in (result['overview'].get('operation_comparison') or {}).get('rows') or []}
    for directory in directories:
        try:
            request=read_json(directory/'request.json');facts=directory/'input.jsonl'
            overview=request.get('version_overview') or {}
            groups=result['overview'].get('version_problem_groups') or {}
            if (overview.get('problem_directory_id')!=groups.get('id') or
                    overview.get('problem_statistics_id')!=groups.get('statistics_id')):
                continue
            with facts.open('rb') as stream:header=json.loads(stream.readline(1048577))
            if header.get('analysis_fingerprint')!=result.get('analysis_fingerprint'):continue
            saved=request.get('operation_summaries') or []
            two_step=request.get('version_two_step')
            behavior={}
            if two_step:
                for observation in result['overview'].get('version_execution_account',{}).get('operation_behavior', ()):
                    if observation['behavior_difference']:
                        behavior.setdefault(observation['operation_id'],[]).append(observation)
            expected={identity for identity,row in operations.items()
                      if row.get('agent_analysis') or (two_step and (_saved_findings(row) or behavior.get(identity)))}
            if {item.get('operation_id') for item in saved}!=expected:continue
            valid=True
            for item in saved:
                row=operations[item['operation_id']]
                analysis=row.get('agent_analysis') or {}
                evidence=row.get('operation_evidence') or {}
                findings=_saved_findings(row) if two_step else []
                frames=_operation_frame_handoff(analysis,findings)
                if ((two_step and (item.get('operation_findings')!=findings
                                   or item.get('operation_behavior')!=behavior.get(item['operation_id'],[])))
                        or item.get('frame_results')!=frames or item.get('auxiliary_statistics')!=(analysis.get('retained_statistics') or [])
                        or _coverage_facts(item.get('execution_coverage') or {})!=_coverage_facts(analysis.get('comparison_coverage') or {})):valid=False;break
                if ('codrax_ranked_comparisons' in item and
                        item['codrax_ranked_comparisons']!=evidence.get('codrax_ranked_comparisons')):
                    valid=False;break
                if ('codrax_ranked_roots' in item and item['codrax_ranked_roots']!=rank_investigations(
                        analysis.get('frame_comparisons') or (),compare=False)):
                    valid=False;break
            if not valid:continue
            if (request.get('run_id')==run.name and request.get('analysis_task')=='version_investigation_summary'
                    and request.get('input_sha256')==digest(facts)):
                proof=dict(path=facts,count=request['input_record_count'],input_sha256=request['input_sha256'])
                if replay:proof['request']=request
                return proof
        except (OSError,ValueError,TypeError,KeyError,AttributeError):continue
    return None


def _retry_saved_summary(context,result,proof,cancelled,on_pending):
    import shutil
    from tempfile import mkdtemp
    from .summary_llm import model_settings
    from .version_summary import add_investigation
    from .run_pipeline import summary_directory
    check_cancelled(cancelled)
    directory=Path(mkdtemp(prefix='version-retry-',dir=summary_directory(context)/'operation-summaries'))
    path=directory/'version-input.jsonl';shutil.copyfile(proof['path'],path)
    from .importer import digest
    if digest(path)!=proof['input_sha256']:raise ValueError('saved version replay facts changed')
    from .summary_framewise import reproject_saved_operation
    overview=result['overview'];comparison=overview['operation_comparison'];operations=[]
    for position,row in enumerate(comparison.get('rows') or []):
        check_cancelled(cancelled)
        analysis=row.get('agent_analysis') or {}
        if analysis.get('summary_architecture')=='langchain-framewise-codrax/1':
            analysis=reproject_saved_operation(directory/('operation-'+str(position)),context.manifest,analysis,cancelled=cancelled)
            row=dict(row,agent_analysis=analysis)
        operations.append(row)
    result=dict(result,overview=dict(overview,operation_comparison=dict(comparison,rows=operations)))
    pending=dict(status='pending',generation_in_progress=True,generation_mode='version_summary_retry',
        html='<section><h3>版本总结</h3><p>结论生成中，已有操作统计与逐帧结论仍可查看。</p></section>')
    from .analysis_focus import publish
    receipt=overview.get('analysis_focus') or overview.get('main_agent') or {}
    interim=dict(result,overview=dict(result['overview'],agent_version_summary=pending))
    if receipt.get('policy') in ('version-goal/7','version-goal/8','version-goal/9','version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
        publish(interim['overview'],receipt,final=False)
    on_pending(interim)
    updated=add_investigation(context,result,(path,proof['count']),model_settings(context),cancelled=cancelled,
                              allow_trace_supplement=False)
    if receipt.get('policy') in ('version-goal/7','version-goal/8','version-goal/9','version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
        publish(updated['overview'],receipt,final=True)
    return updated


def run_platform_summaries(context, platforms, summarize, cancelled):
    """Join all workers before releasing summary inputs or sealing the report."""
    from collections import defaultdict
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from contextvars import copy_context
    from dataclasses import replace
    from ..runtime_storage import run_storage
    from .operation_agent_summary import OPERATION_PROSE_WORKERS, _statistics_workers
    from .run_pipeline import SummaryResources

    if len(platforms)==1:
        summarize(replace(context,report_platform=next(iter(platforms))),cancelled)
        return

    workers=_statistics_workers(context)
    limit=run_storage(context.run).get('summary_source_workers')
    forecast=context.operation_forecast
    resources=SummaryResources(
        source_locks=forecast.source_locks if forecast else defaultdict(Lock),
        query_slots=BoundedSemaphore(min(workers,limit) if limit is not None else workers),
        statistics_slots=BoundedSemaphore(workers),
        prose_slots=BoundedSemaphore(OPERATION_PROSE_WORKERS))
    stop=Event()
    def stopped():return stop.is_set() or cancelled()
    with ThreadPoolExecutor(max_workers=len(platforms),thread_name_prefix='platform-summary') as pool:
        try:
            futures=[pool.submit(copy_context().run,summarize,
                        replace(context,report_platform=key,summary_resources=resources),stopped)
                     for key in platforms]
            for future in as_completed(futures):
                future.result()
        finally:
            stop.set()


def retry_version_summary(context,result,rows,*,cancelled):
    """Retry synthesis alone; check the saved packet for each eligible report."""
    from .frame_card_report import PlatformFindings
    from .run_publication import persist_analysis
    from .run_pipeline import ValidatedAnalysis
    proof=version_summary_retry_input(context.run,result)
    if proof is None:raise ValueError('saved version summary retry proof is unavailable')
    proofs=proof.get('platform_proofs')
    with SummaryPublication(context,result,rows,cancelled,total=len(proofs) if proofs else 1) as publication:
        publication.state['unit']='version_summaries'
        if proofs:
            reports=dict(result['platform_reports'])
            def retry(selected,stopped):
                key=selected.report_platform
                meta=reports[key]
                scoped={**result,**meta,'findings':PlatformFindings(rows,key)}
                del scoped['platform_reports']
                def snapshot(current,*,done=False):
                    with publication.lock:
                        check_cancelled(stopped)
                        reports[key]={**meta,'overview':current['overview']}
                        publication.refresh(dict(result,platform_reports=dict(reports)),
                                            finished=publication.state['finished']+int(done))
                completed=_retry_saved_summary(selected,scoped,proofs[key],stopped,snapshot)
                snapshot(completed,done=True)
            run_platform_summaries(context,proofs,retry,cancelled)
            updated=dict(result,platform_reports=reports)
        else:
            updated=_retry_saved_summary(context,result,proof,cancelled,lambda current:publication.refresh(current,finished=0))
            publication.refresh(updated,finished=1)
        updated=persist_analysis(context,ValidatedAnalysis(result=updated,groups=[]),
            finding_reader=publication.finding_reader,cancelled=cancelled)
        publication.published()
        return updated


class SummaryPublication:
    def __init__(self,context,result,rows,cancelled,*,total=0):
        from .frame_card_report import CardRecords
        from .result_store import PreviewRows
        from .run_publication import PublishedCardRows
        self.context,self.result,self.rows,self.cancelled=context,result,rows,cancelled
        # Only finalized native cards and verified preview payloads are immutable.
        self.finding_reader=PublishedCardRows(rows) if isinstance(rows,(CardRecords,PreviewRows)) else lambda:iter(rows)
        self.lock=RLock()
        self.saved_supplements={}
        self.pending_updates=0
        self.last_snapshot=0.
        self.frame_limited=Event()
        self.frame_progress={}
        self.completed=list((getattr(context,'resumed_summary',None) or {}).get('completed',()))
        self.state=dict(stage='summarizing',run_id=context.manifest['run_id'],summary_unbounded=True,started_at=time(),finished=0,
            total=total,unit='operations',report_available=False,revision=0)

    def single_frame_budget(self,*,resume,platform=None):
        from .trace_frame_analysis import FrameBudget
        config=self.context.manifest['config']
        if config.get('analysis_intensity','medium')!='medium':return None
        def notify(attempt,*,waiting=False):
            with self.lock:
                self.state['frame_progress']=dict(self.frame_progress[platform],rate_limit_retries=attempt,
                                                  waiting_model=waiting,stop_reason=budget.reason)
                self._notify()
        budget=FrameBudget(sample=not resume,notify=notify,limited=self.frame_limited)
        return budget

    def _notify(self):
        path=Path(self.context.run)/NAME
        try:
            # A superseded attempt must not restore its unbounded marker after
            # the new owner has cleared it to resume native computation.
            with getattr(self.context,'publication_guard',nullcontext)():
                check_cancelled(self.cancelled)
                atomic_json(path,self.state,ensure_ascii=False)
                if self.state.get('terminal_published'):
                    (path.parent/SUMMARY_INPUT).unlink(missing_ok=True)
        except native_unit.NativeUnitCancelled:raise
        except Exception:
            check_cancelled(self.cancelled);LOG.exception('stage=summary_progress status=deferred')
        observer=getattr(self.context,'summary_observer',None)
        if observer is not None:
            try:observer(dict(self.state))
            except native_unit.NativeUnitCancelled:raise
            except Exception:
                check_cancelled(self.cancelled);LOG.exception('stage=summary_report_registration status=deferred')

    def __enter__(self):
        from .frame_card_report import CardRecords
        if isinstance(self.rows,CardRecords) and not self.context.resumed_summary:
            save_summary_input(self.context,self.result,self.cancelled,stage='input')
        self._notify()
        return self

    def platform_finished(self,platform,finished):
        self.completed.append(platform)
        self.state['finished']=finished
        for name in ('platform_progress','frame_progress'):
            if self.state.get(name,{}).get('platform')==platform:
                self.state.pop(name)
        if finished<self.state['total']:
            self._notify()

    def refresh(self,result,*,finished,total=None,frame_platform=None):
        # Frame completions can arrive from different operation workers.
        with self.lock:
            scoped=result['platform_reports'][frame_platform] if frame_platform else result
            stage=(scoped.get('overview') or {}).get('trace_frame_analysis') or {}
            if 'deferred' in stage:
                self.frame_progress[frame_platform]=dict(platform=frame_platform,**{k:stage[k] for k in
                    ('finished','total','planned','failed','deferred','native_group_checks','stop_reason') if k in stage})
                self.state['frame_progress']=self.frame_progress[frame_platform]
            # A running investigation already commits each interval separately.
            # Keep the first readable report and checkpoint later progress without
            # rescanning its frame population or registering another revision.
            if (self.state['unit']=='frames' or frame_platform is not None or stage.get('status')=='running'):
                if self.state['report_available'] and 'refresh_error' not in self.state:
                    return self._progress(result,finished,total)
            return self._refresh(result,finished=finished,total=total)

    def operation_progress(self,result,*,finished,total=None,platform=None,platform_index=None):
        """Publish each platform's first comparison and its supplemental dispatch, if any."""
        with self.lock:
            check_cancelled(self.cancelled)
            first=not self.state['report_available'] if platform is None else platform not in self.saved_supplements
            if platform is not None:
                self.state['platform_progress']=dict(platform=platform,finished=finished,total=total)
                finished,total=platform_index,None
            scoped=result['platform_reports'][platform] if platform is not None else result
            overview=scoped.get('overview') or {}
            receipt=overview.get('analysis_focus') or overview.get('main_agent') or {}
            # Freeze the revised first batch before dispatching the supplemental operations.
            supplement=bool((receipt.get('post_review') or {}).get('admitted'))
            if supplement and receipt.get('policy') in ('version-goal/7','version-goal/8','version-goal/9','version-goal/10','version-goal/11','version-goal/12','version-goal/13','version-goal/14'):
                supplement=[platform,len(receipt['post_reviews'])]
            if first or 'refresh_error' in self.state or (supplement and supplement!=self.saved_supplements.get(platform)):
                saved=self._refresh(result,finished=finished,total=total)
                if saved:
                    self.saved_supplements[platform]=supplement
                    self.state['supplement_saved']=supplement
                return saved
            return self._progress(result,finished,total)

    def _progress(self,result,finished,total):
        check_cancelled(self.cancelled)
        self.pending_updates+=1
        if self.pending_updates>=8 or monotonic()-self.last_snapshot>=120:
            return self._refresh(result,finished=finished,total=total,checkpoint_only=True)
        self.state['finished']=finished
        if total is not None:self.state['total']=total
        self._notify()
        return True

    def _refresh(self,result,*,finished,total=None,checkpoint_only=False):
        check_cancelled(self.cancelled)
        self.state.update(finished=finished,**({'total':total} if total is not None else {}))
        try:
            from .run_publication import persist_analysis
            from .run_pipeline import ValidatedAnalysis
            from .operation_agent_summary import pending_summary_snapshot
            # A preview render can itself be interrupted after statistics completed.
            save_summary_input(self.context,result,self.cancelled,stage='progress',completed=self.completed)
            if not checkpoint_only:
                snapshot=result if self.state.get('unit')=='frames' else pending_summary_snapshot(result,self.context.manifest.get('config') or {})
                persist_analysis(self.context,ValidatedAnalysis(result=snapshot,groups=[]),finding_reader=self.finding_reader,
                    cancelled=self.cancelled,terminal=False)
                self.state.update(report_available=True,revision=self.state['revision']+1)
            self.pending_updates=0
            self.last_snapshot=monotonic()
            self.state.pop('refresh_error',None)
        except native_unit.NativeUnitCancelled:raise
        except Exception as error:
            check_cancelled(self.cancelled)
            self.state['refresh_error']=dict(code='report_refresh_failed',type=type(error).__name__)
            LOG.exception('stage=summary_report_refresh status=deferred')
        self._notify()
        return 'refresh_error' not in self.state

    def published(self):
        """Only the outer successful final publication may seal recovery."""
        with self.lock:
            self.state.update(terminal_published=True)
            self._notify()

    def __exit__(self,kind,error,traceback):
        # The outer terminal publication still owns success/failure and the lease.
        with self.lock:
            self.state.update(stage='summary_finalization',summary_complete=kind is None)
            self._notify()
