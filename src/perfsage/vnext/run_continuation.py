"""Explicit continuation control: validate frozen input, resume native frontiers and commit revisions."""
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter
import hashlib
from perfsage import native_unit
from perfsage.output_branding import report_path
from perfsage.report_recovery import atomic_json
from .contracts import stable_id
from .task_publication import PublicationGate
from .execution_control import check_cancelled as _check
from .native_checkpoints import _document, _encode, _saved, _load_outcome, _resume_state
from .native_execution import _request, _execute_jobs, _reduce
from .history_snapshots import freeze_marker_history, freeze_history, history_reduction_input
from .run_store import read_json, append_event
from .run_control import cancellation_requested
from .run_identity import _analysis_fingerprint
from .run_publication import render_run, publish_trace as _publish_trace
from .source_snapshot import _source_snapshot_error

def _validate_continuation_inputs(reader, references, sources, requested):
    """Check public resume handles against durable native receipts before dispatch."""
    source_by_id={source['source_id']:source for source in sources}
    expected={}
    checked=set()
    for reference in references:
        chosen=set(reference.get('continuation_observation_ids') or [])
        if requested:chosen.intersection_update(requested)
        if not chosen:continue
        for identity in reference['source_identities']:
            source_id=identity['source_id']
            if source_id in checked:continue
            checked.add(source_id)
            source=source_by_id.get(source_id)
            if source is None:raise ValueError('continuation source is missing: '+source_id)
            error=_source_snapshot_error(source)
            if error:raise ValueError('continuation token rejected because source snapshot changed: '+error)
        saved=_load_outcome(reference)['analysis']
        for finding in saved.get('findings') or []:
            identity=finding.get('observation_id')
            if identity not in chosen:continue
            result=finding.get('result') or finding
            expected[identity]=(finding.get('source_id'),result.get('continuation'))
        if chosen-set(expected):raise ValueError('native continuation receipt omitted an eligible observation')
    found=set()
    for finding in reader.iter_findings(expected,result_fields=('continuation',)):
        identity=finding['observation_id'];found.add(identity)
        result=finding.get('result') or finding
        if (finding.get('source_id'),result.get('continuation'))!=expected[identity]:
            raise ValueError('continuation token rejected because token integrity check failed')
    if found!=set(expected):raise ValueError('native continuation observation is missing from the published result')

def _continuation_node_counts(references, requested):
    """Project immutable native graph sizes for the execution audit only."""
    selected=set(requested)
    counts={}
    for reference in references:
        eligible=set(reference.get('continuation_observation_ids') or [])
        if selected:eligible.intersection_update(selected)
        if not eligible:continue
        for finding in _load_outcome(reference)['analysis'].get('findings') or []:
            identity=finding.get('observation_id')
            if identity not in eligible:continue
            result=finding.get('result') or finding
            graph=result.get('wakeup_source_graph') or {}
            counts[identity]=dict(nodes=len(graph.get('nodes') or []),
                                  frontier=len(graph.get('frontier') or []))
    return counts

def continue_run(run,*,additional_nodes=256,observation_ids=None):
    """Dispatch only native-declared frontiers; commit a recoverable result revision."""
    from .run_pipeline import AnalysisContext
    from .catalog import Catalog
    from .result_store import ResultReader,read_result
    from .case_batches import batch_metrics
    if isinstance(additional_nodes,bool) or not isinstance(additional_nodes,int) or additional_nodes<1:
        raise ValueError('additional_nodes must be a positive integer')
    if observation_ids is not None and (not isinstance(observation_ids,(list,tuple)) or
                                      any(not isinstance(value,str) or not value for value in observation_ids)):
        raise ValueError('observation_ids must contain non-empty identities')
    run=Path(run).resolve();native_unit.available_library();implementation=native_unit.implementation_identity()
    manifest=read_json(run/'import.json');cancelled=lambda:cancellation_requested(run)
    gate=PublicationGate(run.parent,run.name,filename='native-execution.lock')
    with gate.hold(timeout_seconds=0):
        _check(cancelled)
        if not (run/'analysis.json').is_file():raise ValueError('analysis.json is required before investigation continuation')
        order_path=run/'native-unit-order.json'
        if not order_path.is_file():
            raise ValueError('旧结果没有原生续查收据，不能恢复到旧 Python 求解；请创建原生分析任务')
        order=read_json(order_path);metadata=ResultReader(run/'analysis.json').read_metadata()
        fingerprint=_analysis_fingerprint(manifest,manifest['config'].get('backend','numpy'))
        context=AnalysisContext(run,manifest,manifest['config'],manifest['config'].get('workers',8),
            manifest['config'].get('backend','numpy'),fingerprint,Catalog(run.parent/'catalog.sqlite'),perf_counter())
        history=freeze_history(run,fingerprint,manifest['config'].get('history_runs') or [],context.catalog.selected_problem_revisions,context.publication_guard,require_existing=True,
            result_refs=manifest['config'].get('history_result_refs'),
            read_revision_catalog=context.catalog.selected_problem_revision_snapshot,
            comparison_pairs=manifest['config'].get('history_comparison_pairs'))
        history_input=history_reduction_input(run,manifest['config'].get('history_runs') or [],order)
        marker_history=freeze_marker_history(run,require_existing=True)
        if order.get('marker_history_sha256')!=hashlib.sha256(_encode(marker_history)).hexdigest():
            raise ValueError('native continuation marker history snapshot changed')
        manifest=dict(manifest,selected_history=history,**marker_history)
        if 'selected_history_catalog' in history_input:
            manifest['selected_history_catalog']=history_input['selected_history_catalog']
        if order.get('fragment_plan_sha256'):
            fragment_plan=_document(run/'native-fragment-plan.json')
            if hashlib.sha256(_encode(fragment_plan)).hexdigest()!=order['fragment_plan_sha256']:
                raise ValueError('native continuation fragment plan snapshot changed')
            manifest['fragment_plan']=fragment_plan
        if order.get('analysis_fingerprint')!=fingerprint or order.get('implementation')!=implementation:
            raise ValueError('native continuation input/kernel identity changed')
        requested=list(dict.fromkeys(observation_ids or []))
        command=dict(additional_nodes=additional_nodes,observation_ids=requested)
        journal_path=run/'native-continuation-pending.json'
        if journal_path.is_file():
            journal=read_json(journal_path)
            if (journal.get('command')!=command or journal.get('implementation')!=implementation or
                    journal.get('analysis_fingerprint')!=fingerprint):
                raise ValueError('已有未完成的原生续查，请先用相同参数恢复')
            if int(metadata.get('analysis_generation',1))==journal['generation']:
                if not journal.get('receipts'):raise ValueError('native continuation commit journal is incomplete')
                atomic_json(order_path,dict(order,receipts=journal['receipts']),ensure_ascii=False)
                if not report_path(run).is_file():render_run(run)
                journal_path.unlink()
                return read_result(run/'analysis.json')
            if int(metadata.get('analysis_generation',1))!=journal['generation']-1:
                raise ValueError('native continuation journal/result generations disagree')
            base_refs=journal['base_receipts']
        else:
            base_refs=order['receipts']
            known={value for row in base_refs for value in row.get('continuation_observation_ids',[])}
            if requested and set(requested)-known:
                raise ValueError('requested observations have no resumable wakeup frontier: '+', '.join(sorted(set(requested)-known)))
            if not known:raise ValueError('no budget-exhausted wakeup frontier is available to continue')
            journal=dict(schema='native-continuation-commit/1',command=command,
                analysis_fingerprint=fingerprint,implementation=implementation,
                generation=int(metadata.get('analysis_generation',1))+1,base_receipts=base_refs)
        _validate_continuation_inputs(ResultReader(run/'analysis.json'),base_refs,manifest['sources'],requested)
        if 'prior_node_counts' not in journal:
            journal['prior_node_counts']=_continuation_node_counts(base_refs,requested)
        atomic_json(journal_path,journal,ensure_ascii=False)
        from ..runtime_storage import artifact_directory
        root=artifact_directory(run,'native-unit-checkpoints');references=[];started=perf_counter()
        # One immutable metric-location index shared by every continued unit.
        from .metric_locations import MetricLocationIndex
        metric_records=manifest.get('metrics',[])
        metric_index=MetricLocationIndex(metric_records)
        for reference in base_refs:
            eligible=reference.get('continuation_observation_ids') or []
            chosen=[value for value in eligible if not requested or value in requested]
            if not chosen:references.append(reference);continue
            identities={value['source_id'] for value in reference['source_identities']}
            sources=[source for source in manifest['sources'] if source['source_id'] in identities]
            part=dict(manifest,sources=sources,metrics=batch_metrics(metric_records,sources,index=metric_index))
            unit_id=stable_id('native-continuation',[reference['unit_identity'],journal['generation'],command])
            request=_request(part,unit_id,fingerprint,implementation,
                             continuation=_resume_state(reference))
            request['analysis_unit_identity']=reference.get('analysis_unit_identity',reference['unit_identity'])
            request['continuation_request']=dict(command,observation_ids=chosen,generation=journal['generation'])
            job=dict(batch=dict(sources=sources),request=request,saved=_saved(root,request,resume=True))
            references.extend(_execute_jobs(run,[job],manifest['config'],manifest['config'].get('workers',8),
                nullcontext,cancelled,resume=True))
        journal['receipts']=references
        atomic_json(journal_path,journal,ensure_ascii=False)
        result=_reduce(manifest,references,fingerprint,implementation,cancelled=cancelled,workspace=run,
            extra=dict(continuation_request=dict(command,generation=journal['generation']),prior_result=metadata),
            **({'history_summary':history_input['history_summary_input']} if history_input else {}))
        if result.get('analysis_generation')!=journal['generation']:
            raise native_unit.NativeUnitRejected('native continuation omitted its result generation')
        context=AnalysisContext(run,manifest,manifest['config'],manifest['config'].get('workers',8),
            manifest['config'].get('backend','numpy'),fingerprint,Catalog(run.parent/'catalog.sqlite'),started)
        result['elapsed_ms']=round((perf_counter()-started)*1000,3)
        # Graph expansion and frontier decisions were made by the native unit.
        # The controller records only the sizes before and after this command.
        observations=[]
        current={row['observation_id']:row for row in result.get('findings') or []}
        for identity,prior in journal['prior_node_counts'].items():
            finding=current.get(identity)
            if finding is None:raise native_unit.NativeUnitRejected('continued observation missing from reduced result')
            graph=(finding.get('result') or finding).get('wakeup_source_graph') or {}
            observations.append(dict(observation_id=identity,prior_nodes=prior['nodes'],
                current_nodes=len(graph.get('nodes') or []),remaining_frontier=len(graph.get('frontier') or [])))
        audit=dict(id=stable_id('continuation',[manifest['run_id'],journal['generation'],observations,additional_nodes]),
            generation=journal['generation'],additional_nodes=additional_nodes,observations=observations,
            elapsed_ms=result['elapsed_ms'],status='partial' if any(row['remaining_frontier'] for row in observations) else 'succeeded')
        result['continuations']=[*(metadata.get('continuations') or []),audit]
        result=_publish_trace(context,result,history)
        _check(cancelled)
        atomic_json(order_path,dict(order,receipts=references),ensure_ascii=False)
        journal_path.unlink()
        append_event(run,run_id=manifest['run_id'],stage='continue_investigation',status=result['status'],generation=journal['generation'])
        return result
