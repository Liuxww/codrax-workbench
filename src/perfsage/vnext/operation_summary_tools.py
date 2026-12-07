"""Single-record reads of the operation evidence already produced by stages 1–5."""
import json
from collections import Counter


def evidence_tools(row, investigation, investigated_facts, facts, check, source_inputs=None):
    from .operation_summary import _claim_supported

    evidence=row.get('operation_evidence') or {}
    flow=evidence.get('execution_flow') or {}
    executions={str(item['execution_id']):item for item in flow.get('executions') or ()
                if item.get('execution_id') is not None}
    reviews={item['observation_id']:item for item in (evidence.get('frame_review_snapshot') or {}).get('rows') or ()}
    investigations={item.get('target_observation_id') or item['target_frame']['observation_id']:item
                    for item in (investigation or {}).get('frame_comparisons') or ()}
    ledger=evidence.get('comparison_ledger') or {}
    resources=(evidence.get('resources') or {}).get('stages') or ()
    admitted_targets={}
    for identity,item in investigations.items():
        frame=item['target_frame']
        if any((window:=stage['windows'].get(frame.get('source_id'))) and
               window[0]<=frame['start_ns']<frame['end_ns']<=window[1] for stage in flow.get('stages') or ()):
            admitted_targets[identity]=dict(frame,observation_id=identity)
    delivered={}

    def publish(key, fact):
        check()
        if fact is None:
            return {'status':'not_saved'}
        if len(json.dumps(fact,ensure_ascii=False).encode('utf-8'))>8192:
            return {'status':'detail_exceeds_budget'}
        if key not in delivered:
            reference=f'T{len(delivered)+1}'
            delivered[key]=reference
            claims=('measurement','mechanism','frame_cause','behavior')
            facts[reference]=dict(fact,allowed_claims=[claim for claim in claims if _claim_supported(claim,fact)])
        reference=delivered[key]
        return {'status':'available','reference':reference,'evidence':facts[reference]}

    def read_execution(execution_id: str):
        """Read coverage and timing for one saved operation execution."""
        execution=executions.get(execution_id)
        fields=('execution_id','status','reason','source_ids','paired_sources','observed_windows','coverage_gaps',
                'duration_comparison','event_scope_complete')
        fact=dict(kind='execution_coverage',**{k:execution[k] for k in fields if k in execution}) if execution else None
        return publish(('execution',execution_id),fact)

    def read_behavior(execution_id: str, difference_index: int):
        """Read one saved application behavior difference by its zero-based index."""
        behavior=(executions.get(execution_id) or {}).get('behavior') or {}
        differences=behavior.get('event_differences') or ()
        fact=dict(kind='application_behavior',execution_id=execution_id,differences=[differences[difference_index]]) \
            if 0<=difference_index<len(differences) else None
        return publish(('behavior',execution_id,difference_index),fact)

    def read_behavior_stage(execution_id: str, stage_index: int):
        """Read the two event anchors and windows of one saved comparable stage."""
        stages=(executions.get(execution_id) or {}).get('stages') or ()
        stage=next((item for item in stages if item.get('index')==stage_index),None)
        fact=dict(kind='application_behavior',execution_id=execution_id,stage_index=stage_index,
                  **{key:stage[key] for key in ('start','end','windows') if key in stage}) if stage else None
        return publish(('behavior_stage',execution_id,stage_index),fact)

    def read_frame_match(observation_id: str, candidate_index: int):
        """Read one candidate and its match grade for one target observation."""
        review=reviews.get(observation_id)
        record=investigations.get(observation_id) or {}
        selected=(record.get('codrax_frame_selection') or {}).get('baseline')
        candidates=(review.get('admitted') or ()) if review else ([selected] if selected else record.get('baseline_frames') or ())
        fact=None
        if 0<=candidate_index<len(candidates):
            fact=dict(kind='frame_match',observation_id=observation_id,candidate=candidates[candidate_index],
                decision=review.get('decision') if review else (record.get('matching_review') or {}).get('decision'))
        return publish(('frame_match',observation_id,candidate_index),fact)

    def read_frame_work(observation_id: str, metric: str):
        """Read one saved work metric for a target observation. Retains source and comparison scope."""
        fact=next((item for item in investigated_facts
                   if item.get('metric')==metric and observation_id in item.get('frames',{})),None)
        if fact is None:
            milestone=next((item for group in ledger.get('frame_milestones') or () if group['id']==metric
                            for item in group['rows'] if item['focal'].get('observation_id')==observation_id),None)
            if milestone:
                fact=dict(kind='frame_work',metric=metric,observation_id=observation_id,measurement=milestone)
        return publish(('frame_work',observation_id,metric),fact)

    def read_resource(execution_id: str, stage_index: int, dimension: str, metric_index: int):
        """Read one saved resource metric in one admitted stage. Index is zero-based."""
        stage=next((item for item in resources if str(item['execution_id'])==execution_id and item['index']==stage_index),None)
        family=((stage or {}).get('families') or {}).get(dimension) or {}
        metrics=family.get('shared_metrics') or ()
        fact=dict(kind='resource_observation',execution_id=execution_id,stage_index=stage_index,
                  dimension=dimension,windows=stage['windows'],metric=metrics[metric_index]) if 0<=metric_index<len(metrics) else None
        return publish(('resource',execution_id,stage_index,dimension,metric_index),fact)

    def read_target_scheduler(observation_id: str):
        """Measure scheduler states for a single admitted target frame and thread."""
        key=('target_scheduler',observation_id)
        if key in delivered:
            return publish(key,facts[delivered[key]])
        frame=admitted_targets.get(observation_id)
        if not frame:
            return {'status':'not_admitted'}
        from perfsage import native_unit
        from .operation_resources import observe_target_frame

        check()
        try:
            measured=observe_target_frame(source_inputs,row['app_name'],frame,check)
        except native_unit.NativeUnitCancelled:
            raise
        except (OSError,RuntimeError,ValueError) as error:
            check()
            return {'status':'unavailable','reason':type(error).__name__}
        if not measured:
            return {'status':'trace_insufficient'}
        scheduler=measured['scheduler']
        fact=dict(kind='resource_observation',observation_id=observation_id,scope='single_side',side='target',
            **{key:frame[key] for key in ('source_id','thread_id','start_ns','end_ns')},
            scheduler={key:f'{value/1e6:.3f} ms' for key,value in scheduler.items()
                       if key.endswith('_ns') and type(value) is int})
        return publish(key,fact)

    tools=[function for function,available in (
        (read_execution,executions),
        (read_behavior,any((item.get('behavior') or {}).get('event_differences') for item in executions.values())),
        (read_behavior_stage,any(item.get('stages') for item in executions.values())),
        (read_frame_match,reviews or investigations),
        (read_frame_work,investigated_facts or ledger.get('frame_milestones')),
        (read_resource,resources),
        (read_target_scheduler,source_inputs is not None and admitted_targets),
    ) if available]
    inventory=dict(executions=[dict(execution_id=key,
        stages=[stage['index'] for stage in item.get('stages') or ()][:12],
        behavior_differences=len((item.get('behavior') or {}).get('event_differences') or ()))
        for key,item in list(executions.items())[:12]],
        frame_observation_ids=list(dict.fromkeys([*reviews,*investigations]))[:16],
        work_metrics=list(dict.fromkeys([item['metric'] for item in investigated_facts if item.get('metric')]+
                                        [group['id'] for group in ledger.get('frame_milestones') or ()]))[:16],
        target_scheduler_ids=list(admitted_targets)[:16] if source_inputs is not None else [],
        resource_stages=[dict(execution_id=str(stage['execution_id']),stage_index=stage['index'],
                              dimensions=list(stage.get('families') or ())) for stage in resources[:12]])
    return tools,inventory


def behavior_measurements(batch):
    """Expose native categories and collection coverage without Trace labels or timestamps."""
    events = batch.get("events")
    if not isinstance(events, list):
        return {"available": False}
    counts = Counter((event["layer"], event["category"]) for event in events)
    return dict(available=True, event_count=len(events),
        sequence=[{key:row[key] for key in ('layer','from','to','elapsed_ns','first_event','second_event')}
                  for row in batch.get('behavior_sequence',())], observations=[
        dict(layer=row["layer"], category=row["category"], coverage=row["status"],
             count=counts[row["layer"], row["category"]])
        for row in batch.get("coverage", ())])
