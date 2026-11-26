"""Ordinary Trace follow-up: all saved jank frames, independent of operation ranking."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from threading import Event,RLock
import logging

from perfsage import native_unit
from perfsage.codrax_capacity import endpoint_pool_capacity
from .contracts import stable_id
from .execution_control import check_cancelled
from .operation_count_projection import operation_key

LOG=logging.getLogger(__name__)
SCHEMA='trace-frame-analysis/1'


def eligible(manifest,result):
    from .frame_card_records import SCHEMA as CARDS
    from .version_summary import _version_scope
    config=manifest.get('config') or {}
    return (result.get('frame_card_schema')==CARDS and result.get('kind') not in ('startup','fence-gap')
        and config.get('summary_architecture')=='langchain-framewise-codrax/1'
        and not _version_scope(manifest))


def frame_groups(result,check=lambda:None,*,operation_keys=None):
    """Retain native context boundaries for export within the selected operations."""
    records=result['findings'];read=getattr(records,'summary_records',None)
    statistics={(r['app_name'],r['test_scene_name'],r['atom_scene_operation']):r
        for r in (result.get('overview',{}).get('operation_comparison') or {}).get('rows') or []}
    groups={};seen={}
    has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False
    for row in read() if read else records:
        check()
        if row.get('side')!='target' or row.get('metric_kind')!='jank' or row.get('count',1)<=0:continue
        key=operation_key(row)
        if operation_keys is not None and key not in operation_keys:continue
        identity=row['observation_id']
        if identity in seen:
            if seen[identity]!=key:raise ValueError('saved frame identity has conflicting context')
            continue
        seen[identity]=key
        if key not in groups:
            saved=statistics.get(key,{})
            groups[key]=dict(app_name=key[0],test_scene_name=key[1],atom_scene_operation=key[2],
                operation_id=stable_id('operation',key),has_baseline=has_baseline,
                target_count=saved.get('target_count'),baseline_count=saved.get('baseline_count'),
                frame_count_delta=saved.get('frame_count_delta'),target_ids=[],target_frames={})
        groups[key]['target_ids'].append(identity)
        card=row.get('frame_card') or {}
        from .legacy_report_adapter import _scope
        raw_scope=_scope(row)
        groups[key]['target_frames'][identity]=dict({k:row.get(k) for k in
            ('observation_id','source_id','side','thread_id','start_ns','end_ns')},
            report_scope={k:card.get(k,raw_scope[k]) for k in ('app_name','test_scene_name','atom_scene_operation')},
            vsync_id=(row.get('frame_metrics') or {}).get('vsync_id',(card.get('target') or {}).get('vsync_id')),
            report_frame_keys=list(dict.fromkeys([identity]+([card['frame_key']] if card.get('frame_key') else []))))
    return list(groups.values())


def without_narratives(result):
    overview={k:v for k,v in result['overview'].items() if k not in ('agent_version_summary','trace_frame_analysis')}
    comparison=overview.get('operation_comparison')
    if comparison:
        overview['operation_comparison']={k:v for k,v in comparison.items() if k!='agent_analysis_enabled'}
        overview['operation_comparison']['rows']=[{k:v for k,v in row.items() if k!='agent_analysis'} for row in comparison.get('rows') or []]
    return dict(result,overview=overview)


def analyze(context,result,groups,*,cancelled=lambda:False,on_progress=None,resume_investigation=False):
    """Reuse standard interval requests and their cache, retries and slot admission."""
    if not resume_investigation and context.manifest.get('config',{}).get('analysis_intensity','medium')!='high':
        return without_narratives(result)
    from .operation_agent_summary import _prepare
    from .summary_framewise import FramewisePlan, project_saved_answer_html
    from .summary_sources import SummarySourceInputs
    from .codrax_runner import validate_config
    from .run_control import cancellation_requested
    root=context.run/'trace-frame-analysis'
    native_bounds={source['source_id']:dict(trace_start_ns=source['trace_start_ns'],trace_end_ns=source['trace_end_ns'])
        for source in result.get('sources',()) if 'trace_start_ns' in source and 'trace_end_ns' in source}
    # A deferred import can lack clock bounds until native preanalysis reads it.
    # Retain the manifest's source identity and acquisition information.
    manifest=dict(context.manifest,sources=[dict(source,**native_bounds.get(source['source_id'],{}))
        for source in context.manifest['sources']])
    stop=Event();lock=RLock();saved={};finished=set();projected_answers={}
    def stopped():return stop.is_set() or cancelled() or cancellation_requested(context.run)
    def check():check_cancelled(stopped)
    total=sum(len(g['target_ids']) for g in groups)
    base_overview=result['overview'] if resume_investigation else without_narratives(result)['overview']
    prior_frames={}
    if resume_investigation:
        comparison=base_overview.get('operation_comparison') or {}
        previous=base_overview.get('trace_frame_analysis') or {}
        for row in [*comparison.get('rows',()),*previous.get('groups',())]:
            for frame in (row.get('agent_analysis') or {}).get('frame_comparisons',()):
                if (frame.get('report') or {}).get('html_path') or frame.get('investigation_json'):
                    prior_frames[frame['target_observation_id']]=frame
    def snapshot(final=False):
        ordered=[saved[g['operation_id']] for g in groups if g['operation_id'] in saved]
        frames=[f for g in ordered for f in g['agent_analysis']['frame_comparisons']]
        complete=sum(f.get('status') not in ('pending','running') for f in frames)
        status=('succeeded' if all(f.get('status')=='succeeded' for f in frames) else 'partial') if final else 'running'
        return dict(result,overview=dict(base_overview,trace_frame_analysis=dict(schema=SCHEMA,status=status,
            total=total,finished=complete,groups=ordered)))
    def publish():
        if on_progress is not None:
            try:on_progress(snapshot(),finished=len(finished),total=total)
            except native_unit.NativeUnitCancelled:raise
            except Exception:
                check();LOG.exception('stage=trace_frame_refresh status=deferred; investigation continues')
    def update(group,frames):
        with lock:
            frames=[dict(f,report_scope=group['target_frames'][f['target_observation_id']]['report_scope']) for f in frames]
            for frame in frames:
                report=frame.get('report') or {}
                if path:=report.get('html_path'):
                    key=(path,report.get('html_sha256'))
                    if key not in projected_answers:projected_answers[key]=project_saved_answer_html(report)
                    frame.update(projected_answers[key])
            previous=saved.get(group['operation_id'])
            if previous is not None and previous['agent_analysis']['frame_comparisons']==frames:return
            saved[group['operation_id']]=dict({k:group[k] for k in ('app_name','test_scene_name','atom_scene_operation')},
                agent_analysis=dict(frame_comparisons=frames))
            finished.update(f['target_observation_id'] for f in frames if f.get('status') not in ('pending','running'))
            publish()
    paths={};endpoints=[];preparation_error=None
    if not groups:return snapshot(final=True)
    try:
        check()
        contexts=[{k:v for k,v in g.items() if k not in ('target_ids','target_frames')} for g in groups]
        paths=_prepare(context,result,contexts,check,root=root)
        codrax=context.manifest['config'].get('codrax') or {}
        endpoints=validate_config(dict(codrax,enabled=not resume_investigation or bool(codrax.get('executables'))))['executables']
    except native_unit.NativeUnitCancelled:raise
    except Exception as error:preparation_error=error
    source_inputs=SummarySourceInputs(context.run,context.manifest,getattr(context,'source_lifecycle',None),
        compute_admission=getattr(context,'compute_admission',None))
    def run(group):
        check();identity=group['operation_id'];plan=None
        try:
            if preparation_error is not None:
                raise RuntimeError('Trace frame preparation failed: '+str(preparation_error)) from preparation_error
            path,_=paths[identity];directory=root/identity;directory.mkdir(exist_ok=True)
            operation={k:v for k,v in group.items() if k not in ('target_ids','target_frames')}
            plan=FramewisePlan(directory,manifest,operation,path,endpoints)
            admitted=set(group['target_ids'])
            plan.targets=[i for i in plan.targets if i in admitted]
            if set(plan.targets)!=admitted:raise ValueError('saved Trace frame identities changed during preparation')
            plan.investigation_scope='all'
            plan.resume_investigation=resume_investigation
            plan.matching_review_enabled=False;plan.use_native_matching(persist=not resume_investigation)
            plan.source_inputs=source_inputs
            pending={i:plan.record(i,'pending',in_progress=True) for i in plan.targets}
            if resume_investigation:plan.restore_frame_reports(prior_frames,cancelled=stopped)
            pending.update(plan.completed_frames)
            update(group,[pending[i] for i in plan.targets])
            def observe(frames):
                current=dict(pending);current.update({f['target_observation_id']:f for f in frames})
                update(group,[current[i] for i in plan.targets])
            plan.frame_observer=observe
            frames=plan.run(None,stopped)
        except native_unit.NativeUnitCancelled:raise
        except Exception as error:
            if plan is not None and all(i in plan.rows for i in group['target_ids']):
                frames=[plan.completed_frames.get(i) or plan.record(i,'failed',error=str(error)) for i in group['target_ids']]
            else:
                frames=[dict(target_observation_id=i,target_frame=group['target_frames'][i],baseline_frames=[],
                    comparison_id=stable_id('trace-frame-failure',i),method='standard_request',
                    status='failed',error=str(error)) for i in group['target_ids']]
        update(group,frames)
    pool=ThreadPoolExecutor(max_workers=max(1,min(len(groups),endpoint_pool_capacity(endpoints))),thread_name_prefix='trace-frame')
    futures=[]
    try:
        futures=[pool.submit(run,g) for g in groups]
        for future in as_completed(futures):future.result()
        check();return snapshot(final=True)
    finally:
        stop.set()
        for future in futures:future.cancel()
        pool.shutdown(wait=True)
