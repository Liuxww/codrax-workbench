"""Single-record reads of the operation evidence already produced by stages 1–5."""
import json
from collections import Counter

from .frame_trace_tools import frame_scan_tools, window_tool


def comparable_windows(executions):
    """Only use stages with an admitted source on each side."""
    comparable={}
    for item in executions:
        if item.get('status')!='comparable' or item.get('application_mismatch') or item.get('execution_id') is None:
            continue
        sources={sid:side for side,sid in item.get('paired_sources',{}).items()}
        sources.update((sid,side) for side,ids in item.get('source_ids',{}).items() for sid in ids)
        for stage in item.get('stages',()):
            bounds={sources[sid]:(sid,*span) for sid,span in stage['windows'].items() if sid in sources}
            if len(stage['windows'])==2 and set(bounds)=={'target','baseline'}:
                comparable[str(item['execution_id']),stage['index']]=bounds
    return comparable


def evidence_tools(row, investigation, investigated_facts, facts, check, source_inputs=None, *, saved_frames=None,
                   discovery=False, single=False, explicit_scope=False, scan_cache=None):
    from .operation_summary import _claim_supported

    evidence=row.get('operation_evidence') or {}
    flow=evidence.get('execution_flow') or {}
    executions={str(item['execution_id']):item for item in flow.get('executions') or ()
                if item.get('execution_id') is not None}
    comparable=comparable_windows(executions.values()) if discovery and source_inputs is not None else {}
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
    scan_frames={f['identity']:f for f in ledger.get('frames', ()) if f.get('thread_id')}
    physical={(f['source_id'],f['thread_id'],f['start_ns'],f['end_ns']) for f in scan_frames.values()}
    for key,f in (saved_frames or {}).items():
        bounds=tuple(f.get(k) for k in ('source_id','thread_id','start_ns','end_ns'))
        if all(value is not None for value in bounds) and bounds not in physical and key not in scan_frames:
            physical.add(bounds)
            scan_frames[key]=dict(f,frame_id=f['vsync'])

    eligible={}
    for key,f in scan_frames.items():
        saved=(saved_frames or {}).get(key,{})
        if explicit_scope or f.get('jank') or saved.get('metric_kind')=='jank':
            eligible[key]=dict(f,causal_functions=saved.get('causal_functions'))
    known={(f['source_id'],f['thread_id'],f['start_ns'],f['end_ns']) for f in eligible.values()}
    for frame in row.get('near_normal_frames',()):
        bounds=tuple(frame[k] for k in ('source_id','thread_id','start_ns','end_ns'))
        if bounds not in known:
            known.add(bounds)
            key='near/'+'/'.join(map(str,bounds))
            eligible[key]=frame
            scan_frames[key]=frame
    points={name for f in eligible.values() if f['side']=='target' for name in f.get('causal_functions') or ()}
    nested_load={}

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

    def read_saved_frame_details(observation_ids: list[str], search: str = '', offset: int = 0):
        """Read saved findings for selected frame IDs, optionally filtering by function, cause or thread text.
        Matched CPU supply estimates are returned with the target when available. Continue at next_offset."""
        result=saved_details(observation_ids, search, offset)
        if bilateral and search and search not in scanned_points and any(
                (saved_frames.get(key) or {}).get('side')=='baseline' and not counts['matched']
                for key,counts in result['frames'].items()):
            result['required_scope_scan']=search
        return result

    def saved_details(observation_ids, search, offset, *, topic_search=False):
        matches = {}
        for identity in dict.fromkeys(observation_ids):
            matches[identity] = []
            frame = saved_frames.get(identity)
            if frame is None:
                continue
            for index, measurement in enumerate(frame['measurements']):
                searchable = ([measurement.get(k) for k in ('function','root_cause','root_cause_id','thread_role','evidence')]
                              if topic_search else measurement)
                if search and search.casefold() not in json.dumps(searchable, ensure_ascii=False).casefold():
                    continue
                matches[identity].append((identity, frame, index, measurement))
        # Traverse matching records in rounds so a frame with many findings
        # cannot consume the page before other frames get their first result.
        rows = sorted((row for group in matches.values() for row in enumerate(group)), key=lambda row: row[0])
        start = max(0, offset)
        results = []
        covered = Counter(row[0] for rank, row in rows[:start])
        for _, (identity, frame, index, measurement) in rows[start:start + 6]:
            kind = 'root' if measurement.get('root_cause') or measurement.get('root_cause_id') else 'measurement'
            fact = dict(kind=kind, scope='single_side', observation_id=identity, side=frame['side'],
                        vsync=frame['vsync'], **measurement)
            if 'matched_baseline_vsync' in frame:
                fact['matched_baseline_vsync'] = frame['matched_baseline_vsync']
            results.append(publish(('saved_detail', identity, index), fact))
            if discovery and fact.get('root_cause_id')=='cpu_supply' and frame['side']=='target':
                peer_id=identity+'/baseline'
                peer=saved_frames.get(peer_id)
                if peer and not peer.get('fallback_match') and peer['vsync']==frame.get('matched_baseline_vsync'):
                    candidates=[(i,m) for i,m in enumerate(peer['measurements'])
                                if m.get('root_cause_id')=='cpu_supply' and m.get('recorded_impact')
                                and m.get('root_cause_scope')==fact.get('root_cause_scope')
                                and (m.get('thread_role')==fact.get('thread_role') and m.get('thread_role')
                                     or frame.get('thread_id') and frame['thread_id']==fact.get('thread_id')
                                     and peer.get('thread_id') and peer['thread_id']==m.get('root_cause_thread_id'))]
                    if len(candidates)==1:
                        i,m=candidates[0]
                        results[-1]['paired_baseline']=publish(('saved_detail',peer_id,i),dict(m,kind='root',
                            scope='single_side',side='baseline',observation_id=peer_id,vsync=peer['vsync']))
            covered[identity] += 1
        return dict(results=results, next_offset=start+6 if len(rows)>start+6 else None,
                    frames={identity:dict(matched=len(group), remaining=len(group)-covered[identity])
                            for identity, group in matches.items()})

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

    def read_operation_baseline(search: str, offset: int = 0, exclude_observation: str = ''):
        """Search saved baseline frames of this operation, including frames without a target match.
        Use a concrete function, thread role or wait site. Pages contain observations, not pairwise deltas."""
        identities = {}
        excluded = (saved_frames.get(exclude_observation) or {}).get('baseline_observation_id') or exclude_observation
        for key, frame in saved_frames.items():
            if frame['side'] == 'baseline':
                identity = frame.get('baseline_observation_id') or key
                if identity != excluded and key != exclude_observation:
                    identities.setdefault(identity, key)
        result=saved_details(list(identities.values()), search, offset, topic_search=True)
        if (bilateral and search and not any(f['matched'] for f in result['frames'].values())
                and search not in scanned_points):
            result['required_scope_scan']=search
        return result

    def admitted(frame,name):
        allowed=frame.get('causal_functions')
        return explicit_scope or frame['side']=='baseline' or name in (points if allowed is None else allowed)

    scan_frame_functions,scan_frame_states=frame_scan_tools(
        source_inputs,row.get('app_name'),eligible,publish,check,admitted=admitted,nested_load=nested_load,
        single=single,paired_frames=saved_frames if discovery else None,scan_cache=scan_cache)

    def scan_difference_scope(functions: list[str], offset: int = 0):
        """Compare both sides before selecting frames. Batch up to eight exact point names; pass [] to compare scheduler states. Continue at next_offset."""
        names=tuple(dict.fromkeys(functions))
        if len(names)>8 or any(not name.strip() for name in names):
            return dict(status='invalid_arguments', reason='select up to eight exact recorded function names')
        sides={}
        cursors=[]
        scan_rows=[]
        for side in ('target','baseline'):
            page=scan_frame_functions(side,names,offset) if names else scan_frame_states(side,offset)
            if page.get('status') == 'invalid_arguments':
                return page
            if explicit_scope:
                # Retain exact values and missing observations for turn-local regrouping.
                # The ordinary operation summary still receives its compact projection.
                scan_rows.extend(page['results'])
            rows=[]
            for record in page['results']:
                fact=record.get('evidence',record)
                compact={k:fact[k] for k in ('observation_id','vsync','function','observed_calls',
                    'summed_clipped_wall','load','durations','complete','status') if k in fact}
                if 'reference' in record:
                    compact['ref']=record['reference']
                if 'paired_baseline' in record:
                    compact['paired_baseline']=record['paired_baseline']
                rows.append(compact)
            scope=page['page_scope']
            for name in names:
                counts=scope[name]
                receipt=publish(('scan_scope',side,name,offset),dict(kind='measurement',side=side,
                    scope='saved_frame_page',function=name,page_offset=offset,saved_frame_count=counts['eligible'],
                    scanned=f"{counts['scanned']} 帧",observed=f"{counts['observed_frames']} 帧",
                    complete_zero=f"{counts['confirmed_zero_frames']} 帧",incomplete=f"{counts['incomplete_frames']} 帧"))
                counts['ref']=receipt['reference']
            sides[side]=dict(saved_frame_count=page['saved_frame_count'],page_scope=scope,frames=rows)
            if page['next_offset'] is not None:
                cursors.append(page['next_offset'])
        candidates={}
        for name in names:
            target=[r for r in sides['target']['frames'] if r.get('function')==name and r.get('observed_calls')]
            baseline=[r for r in sides['baseline']['frames'] if r.get('function')==name and r.get('complete')]
            by_id={r['observation_id']:r for r in baseline}
            for r in target:
                pair=(saved_frames or {}).get(r['observation_id']+'/baseline') or {}
                peer=None if pair.get('fallback_match') or (explicit_scope and pair.get('paired_target_id')!=r['observation_id']) else (
                    by_id.get(pair.get('baseline_observation_id')) or by_id.get(r['observation_id']+'/baseline'))
                if not peer and (cursors or offset or len(baseline)!=sides['baseline']['saved_frame_count']):
                    continue
                controls=[peer] if peer else baseline
                if not controls:continue
                if 'load' not in r or any('load' not in b for b in controls):continue
                control=max(controls,key=lambda b:facts[b['ref']]['exclusive_running_ns'])
                load=facts[r['ref']]['exclusive_running_ns']
                delta=load-facts[control['ref']]['exclusive_running_ns']
                if delta<=0:continue
                pattern=name,('single_call' if r['observed_calls']==1 else 'repeated_calls')
                if pattern not in candidates or candidates[pattern]['load_excess_ns']<delta:
                    nested=nested_load[r['observation_id'],name]
                    base=nested_load[control['observation_id'],name]
                    changes=[]
                    for child,values in nested.items():
                        before=base.get(child,{'calls':0,'exclusive_running_ns':0})
                        extra=values['exclusive_running_ns']-before['exclusive_running_ns']
                        if extra>0:
                            changes.append((extra,child,values['calls'],before['calls']))
                    detail=[dict(function=child,target_calls=a,baseline_calls=b,extra_load=f'{ns/1e6:.3f} ms')
                            for ns,child,a,b in sorted(changes,reverse=True)[:3]]
                    comparison=publish(('load_contrast',r['ref'],control['ref']),dict(kind='measurement',function=name,
                        target_vsync=r['vsync'],baseline_vsync=control['vsync'],target_load=r['load'],
                        baseline_load=control['load'],extra_load=f'{delta/1e6:.3f} ms',nested_changes=detail,
                        scope='paired_frame' if peer else 'independent',
                        comparison='paired' if peer else 'independent'))
                    candidates[pattern]=dict(function=name,pattern=pattern[1],observation_id=r['observation_id'],
                        vsync=r['vsync'],ref=r['ref'],load_excess_ns=delta,target_calls=r['observed_calls'],
                        comparison_receipt=comparison,
                        comparison='paired' if peer else 'above_all_independent_controls')
        if not names:
            for metric,entry in sides['target']['page_scope'].items():
                peer=sides['baseline']['page_scope'].get(metric)
                key=entry['largest_recorded_frame']
                value=facts[delivered['scheduler',key]][metric]
                if peer and value>facts[delivered['scheduler',peer['largest_recorded_frame']]][metric]:
                    candidates[metric,'state']=dict(metric=metric,observation_id=key,vsync=entry['vsync'],
                        ref=delivered['scheduler',key])
        representative_refs.update({v['ref']:v for v in candidates.values()})
        if not cursors and offset==0:
            scanned_points.update(names)
        return dict(sides=sides,contrast_candidates=list(candidates.values()),next_offset=min(cursors) if cursors else None,
                    **({'_scan_rows':scan_rows} if explicit_scope else {}))

    def select_scope_frames(contrast_refs: list[str], reason: str, unresolved: str = ''):
        """Choose only T references from contrast_candidates for distinct explanatory patterns. Return their frame IDs.
        Do not pass observation IDs or other references. Use [] when no contrast explains the issue."""
        accepted=[representative_refs[ref] for ref in dict.fromkeys(contrast_refs) if ref in representative_refs]
        for sample in accepted:
            if receipt:=sample.get('comparison_receipt'):
                facts[receipt['reference']]['selected_load_contrast']=True
        if contrast_refs and not accepted:
            return dict(status='select_from_scanned_frames',contrast_candidates=list(representative_refs.values()))
        observation_ids=list(dict.fromkeys(sample['observation_id'] for sample in accepted))
        selected=[dict(observation_id=key,vsync=scan_frames[key]['frame_id'],side=scan_frames[key]['side'])
                  for key in observation_ids]
        result=dict(status='selected',selected=selected,contrasts=accepted,reason=reason,unresolved=unresolved)
        if selected and saved_frames:
            result.update(saved_details(observation_ids,'',0))
        return result

    inspect_frame_window=window_tool(source_inputs,row.get('app_name'),scan_frames,publish,check,
                                     window_details={},saved_frames=saved_frames,include_pairs=discovery)
    bilateral=not single and source_inputs is not None and {frame['side'] for frame in scan_frames.values()}=={'target','baseline'}
    scanned_points=set()
    representative_refs={}
    tools=[function for function,available in (
        (scan_difference_scope,bilateral),
        (select_scope_frames,bilateral),
        (scan_frame_functions,source_inputs is not None and scan_frames),
        (scan_frame_states,source_inputs is not None and scan_frames),
        (inspect_frame_window,source_inputs is not None and (scan_frames or comparable)),
        (read_execution,executions),
        (read_behavior,any((item.get('behavior') or {}).get('event_differences') for item in executions.values())),
        (read_behavior_stage,any(item.get('stages') for item in executions.values())),
        (read_frame_match,not single and (reviews or investigations)),
        (read_frame_work,investigated_facts or ledger.get('frame_milestones')),
        (read_saved_frame_details,saved_frames),
        (read_operation_baseline,not single and saved_frames and any(f['side']=='baseline' for f in saved_frames.values())),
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
    if saved_frames:
        inventory['saved_frames'] = {key:{k:value[k] for k in ('side', 'vsync', 'paired_target_id',
                                                               'matched_baseline_vsync') if k in value}
                                     for key,value in saved_frames.items()}
        topics = {}
        for identity, frame in saved_frames.items():
            for measurement in frame['measurements']:
                name = measurement.get('function') or measurement.get('root_cause')
                if name:
                    topics.setdefault(name, {})[identity] = None
        inventory['saved_problem_frames'] = {name:list(ids) for name, ids in topics.items()}
        if bilateral:
            point_sides={}
            for frame in saved_frames.values():
                for measurement in frame['measurements']:
                    if (name:=measurement.get('function')) and name in points:
                        point_sides.setdefault(name,set()).add(frame['side'])
            inventory['unscanned_target_points_without_saved_baseline']=[
                name for name,sides in point_sides.items() if sides=={'target'}]
    if source_inputs is not None and evidence.get('frame_followup'):
        inventory['followup_targets']=[q['observation_id'] for q in evidence['frame_followup']['questions']
            if q['status']=='delegated' and q['observation_id'] in scan_frames
            and scan_frames[q['observation_id']]['side']=='target']
    if scan_frames and source_inputs is not None:
        inventory['light_scan'] = dict(scope='detected jank and identified near-normal windows',
            target_causal_functions=sorted(points),frames_by_side=dict(Counter(f['side'] for f in eligible.values())),page_size=12)
    if discovery and (saved_frames or comparable) and source_inputs is not None:
        if bilateral and saved_frames:
            from .operation_issue_scan import issue_tool
            from .operation_resource_trend import ResourceTrends
            trends=ResourceTrends(comparable,publish)
            tools.append(issue_tool(source_inputs,row['app_name'],saved_frames,executions,publish,check,trends=trends))
            tools.extend([trends.compare_resource_series,trends.inspect_resource_window])
        from .operation_series import series_tool
        compare = series_tool(source_inputs, row['app_name'], saved_frames or {}, publish, check,
                              stages=comparable,windows=scan_frames)
        if comparable:
            inventory['comparable_stages']=[dict(execution_id=e,stage_index=i) for e,i in comparable]
        if compare:
            tools.append(compare)
            inventory['frame_series'] = 'observed marker windows including non-jank frames by source, execution and thread'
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
