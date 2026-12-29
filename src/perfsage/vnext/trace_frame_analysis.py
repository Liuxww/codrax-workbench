"""Dispatch saved jank frames for ordinary Trace and single-version investigations."""
from .run_pipeline import summary_directory
from concurrent.futures import ThreadPoolExecutor,as_completed
from threading import Event,RLock
import logging

from perfsage import native_unit
from perfsage.codrax_capacity import endpoint_pool_capacity
from .contracts import stable_id
from .execution_control import check_cancelled
from .operation_count_projection import application_aliases, operation_key

LOG=logging.getLogger(__name__)
SCHEMA='trace-frame-analysis/1'


class FrameBudget:
    """Shared rate-limit retry allowance. Existing CLI deadlines stay unchanged."""
    def __init__(self,*,sample,notify,limited=None):
        self.sample=sample
        self.notify=notify
        self.limited=limited if limited is not None else Event()

    @property
    def reason(self):
        return 'rate_limited' if self.limited.is_set() else None

    def rate_limit(self,attempt):
        if attempt>=3:self.limited.set()
        self.notify(attempt)


def representative_scope(index,groups,*,automatic_followups=False):
    """Schedule within operations only. Leave membership and proof to the native index."""
    owners={i:g['operation_id'] for g in groups for i in g['target_ids']}
    seeds={r['group_id']:r['observation_id'] for r in index.get('representatives',())}
    selected=set()
    from itertools import chain
    for item in chain(index.get('groups',()),index.get('issues',())):
        seed=seeds.get(item['id'])
        if seed in owners and any(i!=seed and owners.get(i)==owners[seed] for i in item['members']):
            selected.add(seed)
    representatives=set(seeds.values())
    reusable=set()
    for group in groups:
        ids=group['target_ids']
        if allows_group_checks(group):
            reusable.add(group['operation_id'])
        else:
            # Automatic follow-ups go into the request but never enable member reuse.
            questions=group['focus_questions']
            if not (automatic_followups and len(questions)==2 and all(isinstance(q,dict) for q in questions)
                    and [q.get('origin') for q in questions]==['single_default','followup']):
                selected.update(ids)
        if selected.isdisjoint(ids):
            selected.add(next((i for i in ids if i in representatives),ids[0]))
    for check in index.get('member_checks',()):
        for member in check['members']:
            identity=member['observation_id']
            if member['status']!='met' or (member['eligible'] and owners.get(identity) in reusable and check['seed'] in selected
                    and owners.get(identity)==owners.get(check['seed'])):
                selected.add(identity)
    return selected.intersection(owners)


def eligible(manifest,result):
    from .frame_card_records import SCHEMA as CARDS
    from .version_summary import _version_scope
    config=manifest.get('config') or {}
    return (result.get('frame_card_schema')==CARDS and result.get('kind') not in ('startup','fence-gap')
        and config.get('summary_architecture')=='langchain-framewise-codrax/1'
        and not _version_scope(manifest))


def frame_groups(result,check=lambda:None,*,operation_keys=None):
    """Retain native context boundaries for export within the selected operations."""
    records=result['findings']
    read=getattr(records,'frame_group_records',None) or getattr(records,'summary_records',None)
    comparison=result.get('overview',{}).get('operation_comparison') or {}
    aliases=application_aliases(comparison)
    statistics={(r['app_name'],r['test_scene_name'],r['atom_scene_operation']):r
        for r in comparison.get('rows') or []}
    groups={};seen={}
    has_baseline=(result.get('report_layout') or {}).get('has_baseline') is not False
    for row in read() if read else records:
        check()
        if row.get('side')!='target' or row.get('metric_kind')!='jank' or row.get('count',1)<=0:continue
        key=operation_key(row,aliases)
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
            if questions:=(saved.get('operation_evidence') or {}).get('focus_questions'):
                groups[key]['focus_questions']=questions
        groups[key]['target_ids'].append(identity)
        card=row.get('frame_card') or {}
        from .legacy_report_adapter import _scope
        raw_scope=_scope(row)
        report_scope={k:card.get(k,raw_scope[k]) for k in ('app_name','test_scene_name','atom_scene_operation')}
        if report_scope['app_name'] in statistics.get(key,{}).get('app_aliases',()):
            report_scope['app_name']=key[0]
        groups[key]['target_frames'][identity]=dict({k:row.get(k) for k in
            ('observation_id','source_id','side','thread_id','start_ns','end_ns')},
            report_scope=report_scope,
            vsync_id=(row.get('frame_metrics') or {}).get('vsync_id',(card.get('target') or {}).get('vsync_id')),
            report_frame_keys=list(dict.fromkeys([identity]+([card['frame_key']] if card.get('frame_key') else []))))
    return list(groups.values())


def allows_group_checks(operation):
    """Only a system default carries the same scope as an unfocused frame request."""
    questions=operation.get('focus_questions')
    if not questions:return True
    # Historical non-empty questions lack provenance, even when labelled "goal".
    return (isinstance(questions,list) and len(questions)==1 and isinstance(questions[0],dict)
            and questions[0].get('origin')=='single_default')


def without_narratives(result):
    overview={k:v for k,v in result['overview'].items() if k not in ('agent_version_summary','trace_frame_analysis')}
    comparison=overview.get('operation_comparison')
    if comparison:
        overview['operation_comparison']={k:v for k,v in comparison.items() if k!='agent_analysis_enabled'}
        overview['operation_comparison']['rows']=[{k:v for k,v in row.items() if k!='agent_analysis'} for row in comparison.get('rows') or []]
    return dict(result,overview=overview)


def investigation_manifest(manifest,result):
    # A deferred import can lack clock bounds until native preanalysis reads it.
    # Retain the manifest's source identity and acquisition information.
    native_bounds={source['source_id']:dict(trace_start_ns=source['trace_start_ns'],trace_end_ns=source['trace_end_ns'])
        for source in result.get('sources',()) if 'trace_start_ns' in source and 'trace_end_ns' in source}
    return dict(manifest,sources=[dict(source,**native_bounds.get(source['source_id'],{}))
        for source in manifest['sources']])


def analyze(context,result,groups,*,cancelled=lambda:False,on_progress=None,resume_investigation=False,budget=None,
            on_group_complete=None,source_inputs=None):
    """Reuse standard interval requests and their cache, retries and slot admission."""
    if not resume_investigation and context.manifest.get('config',{}).get('analysis_intensity','medium')!='high':
        return without_narratives(result)
    from .operation_agent_summary import _prepare
    from .summary_framewise import FramewisePlan, project_saved_report
    from .summary_sources import SummarySourceInputs
    from .codrax_runner import validate_config
    from .run_control import cancellation_requested
    root=summary_directory(context)/'trace-frame-analysis'
    manifest=investigation_manifest(context.manifest,result)
    stop=Event();lock=RLock();saved={};finished=set();saved_documents={}
    def stopped():return stop.is_set() or cancelled() or cancellation_requested(context.run)
    def check():check_cancelled(stopped)
    total=sum(len(g['target_ids']) for g in groups)
    base_overview=result['overview'] if resume_investigation else without_narratives(result)['overview']
    receipt=base_overview.get('main_agent') or {}
    from .frame_investigation import POLICY, DEPTH_POLICY, decide
    selective=receipt.get('policy') in (POLICY,DEPTH_POLICY) and receipt.get('goal')=='single'
    sample=not selective and budget and budget.sample and not receipt.get('custom') and not receipt.get('parent')
    decisions={}
    def row_key(row):
        return row['app_name'],row['test_scene_name'],row['atom_scene_operation']
    operation_rows={row_key(r):r for r in (base_overview.get('operation_comparison') or {}).get('rows',())} if selective else {}
    previous_plans={row_key(g):g['agent_analysis']['frame_decisions'] for g in
        (base_overview.get('trace_frame_analysis') or {}).get('groups',()) if (g.get('agent_analysis') or {}).get('frame_decisions')}
    deferred=set()
    if sample:
        scope=representative_scope(result.get('frame_problem_index',{}),groups,
                                   automatic_followups=receipt.get('custom') is False)
        deferred={i for g in groups for i in g['target_ids'] if i not in scope}
        ranking={key:n for n,key in enumerate(receipt.get('selected',()))}
        groups=sorted(groups,key=lambda g:ranking.get(g['operation_id'],len(ranking)))
    prior_frames={}
    if resume_investigation:
        comparison=base_overview.get('operation_comparison') or {}
        previous=base_overview.get('trace_frame_analysis') or {}
        for row in [*comparison.get('rows',()),*previous.get('groups',())]:
            for frame in (row.get('agent_analysis') or {}).get('frame_comparisons',()):
                report=frame.get('report') or {}
                if report.get('html_path') or report.get('markdown_path') or frame.get('investigation_json'):
                    prior_frames[frame['target_observation_id']]=frame
    def snapshot(final=False):
        ordered=[saved[g['operation_id']] for g in groups if g['operation_id'] in saved]
        frames=[f for g in ordered for f in g['agent_analysis']['frame_comparisons']]
        failed=sum(f.get('status') in ('failed','timed_out') for f in frames)
        verified=sum(f.get('method')=='native_group_check' for f in frames)
        status=('succeeded' if all(f.get('status')=='succeeded' or
            (selective and f.get('reason')=='representative_only') for f in frames) else 'partial') if final else 'running'
        return dict(result,overview=dict(base_overview,trace_frame_analysis=dict(schema=SCHEMA,status=status,
            total=total,finished=len(finished),groups=ordered,failed=failed,deferred=len(deferred),
            **(dict(planned=sum(len(x['selected']) for x in decisions.values())) if selective else {}),
            **(dict(stop_reason=budget.reason) if budget and budget.reason else {}),
            **({'native_group_checks':verified} if verified else {}))))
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
                frame.update(project_saved_report(frame.get('report') or {},saved_documents))
            previous=saved.get(group['operation_id'])
            if previous is not None and previous['agent_analysis']['frame_comparisons']==frames:return
            saved[group['operation_id']]=dict({k:group[k] for k in ('app_name','test_scene_name','atom_scene_operation')},
                agent_analysis=dict(frame_comparisons=frames,**(dict(frame_decisions=decisions[group['operation_id']])
                    if group['operation_id'] in decisions else {})))
            for f in frames:
                identity=f['target_observation_id']
                if f['status']=='not_investigated':deferred.add(identity)
                elif f['status'] not in ('pending','running'):
                    deferred.discard(identity)
                    finished.add(identity)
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
    if source_inputs is None:
        source_inputs=SummarySourceInputs.for_context(context)
    from .frame_problem_index import representative_targets, single_version_checks
    representatives=representative_targets(result)
    checks=single_version_checks(manifest,result)
    def run(group):
        check();identity=group['operation_id'];plan=None
        try:
            if preparation_error is not None:
                raise RuntimeError('Trace frame preparation failed: '+str(preparation_error)) from preparation_error
            path,_=paths[identity];directory=root/identity;directory.mkdir(exist_ok=True)
            operation={k:v for k,v in group.items() if k not in ('target_ids','target_frames')}
            plan=FramewisePlan(directory,manifest,operation,path,endpoints)
            plan.frame_budget=budget
            plan.representative_targets=representatives
            if checks and not selective and allows_group_checks(operation):
                plan.group_checks=checks
            admitted=set(group['target_ids'])
            plan.targets=[i for i in plan.targets if i in admitted]
            if set(plan.targets)!=admitted:raise ValueError('saved Trace frame identities changed during preparation')
            plan.investigation_scope='all'
            plan.resume_investigation=resume_investigation
            plan.matching_review_enabled=False;plan.use_native_matching(persist=not resume_investigation)
            plan.source_inputs=source_inputs
            if selective:
                key=row_key(group)
                plan.frame_decisions=decide(plan,operation_rows[key],getattr(context,'summary_model',None),stopped,
                                            previous_plans.get(key))
                with lock:
                    decisions[identity]=plan.frame_decisions
            if resume_investigation:plan.restore_frame_reports(prior_frames,cancelled=stopped)
            targets=plan.dispatch_targets
            if sample:
                targets=[i for i in targets if i in scope or i in plan.completed_frames]
            selected=set(targets)
            pending={i:plan.record(i,'pending',in_progress=True) if i in selected else
                     plan.record(i,'not_investigated',reason='representative_only') for i in plan.targets}
            pending.update(plan.completed_frames)
            update(group,[pending[i] for i in plan.targets])
            def observe(frames):
                current=dict(pending);current.update({f['target_observation_id']:f for f in frames})
                update(group,[current[i] for i in plan.targets])
            plan.frame_observer=observe
            if sample or selective:
                observed=plan.run(None,stopped,targets=targets) if targets else []
                pending.update({f['target_observation_id']:f for f in observed})
                frames=[pending[i] for i in plan.targets]
            else:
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
        futures={pool.submit(run,g):g['operation_id'] for g in groups}
        for future in as_completed(futures):
            future.result()
            if on_group_complete is not None:
                identity=futures[future]
                on_group_complete(identity,saved[identity]['agent_analysis'])
        check();return snapshot(final=True)
    finally:
        stop.set()
        for future in futures:future.cancel()
        pool.shutdown(wait=True)
