"""Compose the optional decision loop with existing bounded Trace query ports."""
from .decision_investigation import InvestigationTool,investigate,DecisionBudgetExhausted
from .contracts import stable_id
from .llm_runner import _frame_facts,validate_config,propose_investigation
from .cross_frame import hypothesis_signature
from .hypothesis_validation import _assessment
from .causal_scope import application_association_complete


def run_lane(run,findings,config,catalog,raw_by_source,source_by_id,cache,query_port,
             analyze,policy,cancelled,*,query_identity=('query-port/1',)):
    settings=config.get('investigation') or {}
    if settings.get('policy','deterministic')=='deterministic':return []
    if settings.get('policy')!='hybrid':raise ValueError('unknown investigation policy')
    provider_error=None
    try:provider_settings=validate_config(settings.get('decision_provider'))
    except ValueError as exc:
        provider_settings={'enabled':False};provider_error=str(exc)
    provider=None
    if provider_settings.get('enabled'):
        endpoint=provider_settings['endpoints'][0]
        remaining_calls=provider_settings['max_tasks_per_run']
        def provider(context):
            nonlocal remaining_calls
            if remaining_calls<=0:raise DecisionBudgetExhausted('decision service budget exhausted')
            remaining_calls-=1
            return propose_investigation(endpoint,context,provider_settings['timeout_seconds'])
    if provider is None:
        from .decision_strategy import deterministic_proposal
        provider=deterministic_proposal
    changed=[]
    for finding in findings:
        if finding.get('side')!='target' or finding.get('metric_kind')!='jank' or not (finding.get('selection') or {}).get('selected'):continue
        if (application_association_complete(finding) and any(hypothesis_signature(h) for h in finding.get('hypotheses') or []) and
                not finding.get('evidence_conflicts')):continue
        source=source_by_id.get(finding.get('source_id'));raw=raw_by_source.get(finding.get('source_id'))
        facts=_frame_facts(finding)
        snapshot=stable_id('evidence-snapshot',[source.get('sha256') if source else None,finding.get('result')])
        bounds=(int(finding.get('start_ns') or 0),int(finding.get('end_ns') or 0))
        main_tid=finding.get('thread_id')
        context=dict(goal='investigate unresolved frame',evidence=facts,evidence_ids=[f['id'] for f in facts],
                     evidence_snapshot=snapshot,gaps=(finding.get('result') or {}).get('continuation',{}).get('quality_gaps',[]),
                     constraints=config.get('constraints') or {},query_identity=query_identity,
                     rule_identity=stable_id('analysis-policy',policy),budgets=config.get('budgets') or {},
                     remaining_actions=settings.get('max_actions_per_observation',1))
        tools={}
        if source and raw is not None and main_tid and bounds[1]>bounds[0]:
            def validate(args,ctx,tid=main_tid,bounds=bounds):
                if set(args)!={'thread_id','start_ns','end_ns'}:raise ValueError('query argument fields')
                if any(isinstance(v,bool) or not isinstance(v,int) for v in args.values()):raise ValueError('query argument types')
                if args['thread_id']!=tid or not bounds[0]<=args['start_ns']<args['end_ns']<=bounds[1]:raise ValueError('query outside authorized scope')
                allowed=ctx['constraints'].get('allowed_thread_ids')
                if allowed is not None and tid not in allowed:raise ValueError('thread excluded by constraint')
            def execute(args,raw=raw,source=source,finding=finding):
                query=dict(thread_id=args['thread_id'],start_time_us=args['start_ns']//1000,
                           end_time_us=(args['end_ns']+999)//1000,analysis_depth='deep',
                           investigation_profile='all',include_frame_trace=True,include_trace_window=False,
                           max_wakeup_nodes=int(config.get('budgets',{}).get('max_investigation_nodes',256)),
                           max_wakeup_depth=int(config.get('budgets',{}).get('max_wakeup_depth',8)))
                inputs=dict(source=source['sha256'],query=query,backend=config.get('backend','numpy'))
                hit=cache.run('decision-query',['decision-query/1',query_identity],inputs,
                              lambda:query_port(raw,[query],config.get('backend','numpy'))[0])
                evidence_id=stable_id('decision-query',inputs)
                evidence=[dict(id=evidence_id+':'+item['id'],text=item['text'])
                          for item in _frame_facts(dict(finding,result=hit.value))]
                return dict(snapshot=stable_id('decision-fact',hit.value),fact=hit.value,arguments=args,
                            evidence=evidence,evidence_refs=[evidence_id]+[item['id'] for item in evidence],
                            record=dict(inputs=inputs,arguments=args,source_id=source['source_id']))
            def restore(record,execute=execute):
                return execute(record['arguments'])
            tools['query_thread']=InvestigationTool('query_thread','Query scheduler and dependency facts within this frame',
                {'thread_id':main_tid,'start_ns':bounds[0],'end_ns':bounds[1]},validate,execute,restore)
        def evaluate(result,finding=finding,bounds=bounds):
            if result['arguments']['start_ns']!=bounds[0] or result['arguments']['end_ns']!=bounds[1]:
                return dict(judgment='insufficient',waiting_reason='partial_scope')
            fresh=dict(finding,result=result['fact'],analysis_depth='deep',
                       hypothesis_checks=result['fact'].get('hypothesis_checks') or [])
            payload=analyze(fresh,config.get('constraints',{}),policy)
            supported=application_association_complete(fresh) and any(hypothesis_signature(h) for h in payload['hypotheses'])
            invalidated=[]
            for old in finding.get('hypotheses') or []:
                signature=hypothesis_signature(old)
                if signature and _assessment(fresh,old,signature)[0]=='refuted':
                    invalidated.append(dict(signature_key=repr(signature),reason='complete_signature_check'))
            return dict(judgment='supported' if supported else 'insufficient',invalidated=invalidated,
                        waiting_reason='hypothesis_refuted_replan' if invalidated and not supported else 'budget_exhausted')
        plan=investigate(stable_id('decision-lane',[str(run),finding['observation_id']]),catalog,context,tools,provider,
                         max_actions=settings.get('max_actions_per_observation',1),
                         max_total_actions=settings.get('max_actions_per_observation',1),cancelled=cancelled,evaluate=evaluate)
        outputs=plan.pop('outputs');finding['investigation_decision']=plan
        if provider_error:plan.update(waiting_reason='provider_unavailable',error=provider_error)
        for output in outputs:
            if output['record'] not in finding.setdefault('investigation_evidence',[]):
                finding['investigation_evidence'].append(output['record'])
            if output['arguments']['start_ns']==bounds[0] and output['arguments']['end_ns']==bounds[1] and output['fact']!=finding.get('result'):
                # A new supported mechanism does not refute an earlier one.
                finding.setdefault('superseded_evidence_conclusions',[]).extend(
                    dict(h,status='needs_revalidation') for h in finding.get('hypotheses') or [])
                finding.pop('llm_candidates',None);finding.pop('llm_resolution',None)
                finding['result']=output['fact'];finding['analysis_depth']='deep'
                finding['hypothesis_checks']=output['fact'].get('hypothesis_checks') or []
                for old in finding.get('hypotheses') or []:
                    signature=hypothesis_signature(old)
                    if signature and _assessment(finding,old,signature)[0]=='refuted':
                        finding.setdefault('invalidated_conclusions',[]).append(dict(old,status='refuted'))
                        old['status']='refuted'
                payload=analyze(finding,config.get('constraints',{}),policy)
                original=list(finding.get('hypotheses') or [])
                signatures={hypothesis_signature(h) for h in original if hypothesis_signature(h)}
                added=[dict(h,supplementary=True,source_investigation='decision_lane') for h in payload['hypotheses']
                       if hypothesis_signature(h) and hypothesis_signature(h) not in signatures]
                # Support for an alternative is not refutation of the original.
                finding['hypotheses']=original+added
                finding['validation_hypotheses']=list(finding.get('validation_hypotheses') or [])+[
                    dict(h,supplementary=True,source_investigation='decision_lane') for h in payload['validation_hypotheses']
                    if hypothesis_signature(h) and hypothesis_signature(h) not in signatures]
                finding['decision_ids']=[r['id'] for r in payload['records']]
                changed.append((finding,payload))
    return changed
