"""Final frame-page records. No population model, investigation or Trace IO."""
import hashlib
import json

SCHEMA='frame-card-checkpoint/1'

SUMMARY_CANDIDATE_FIELDS = ('mechanism', 'root_cause_id', 'impact_duration_ns', 'impact_basis',
    'impact_admission', 'thread_id', 'impact_kind', 'mechanism_proven', 'critical_path',
    'contribution_id', 'resource_id', 'start_evidence_ref', 'end_evidence_ref', 'producer_wait_ranges')
FUNCTION_MEASUREMENTS = ('name', 'function_key', 'exclusive_running_ns', 'equivalent_exclusive_running_ns',
    'uncovered_exclusive_running_ns', 'inclusive_wall_ns', 'calls')
AUDIT_FIELDS = SUMMARY_CANDIDATE_FIELDS + ('reason', 'status', 'outcome', 'thread_role', 'scheduler_state',
    'state_selected', 'observed_ns', 'candidate_impact_ns', 'impact_threshold_ns', 'root_cause_scope',
    'impact_group', 'impact_is_additive', 'participant_thread_ids', 'function', 'evidence', 'source_id')


def _callback_start(finding):
    scope=finding.get('scope') or {}
    stamp=scope.get('do_frame_start_ns',scope.get('receive_vsync_start_ns'))
    if stamp is None and scope.get('vsync_id') is not None:
        # A direct ReceiveVsync finding owns the callback itself.
        stamp=finding.get('start_ns')
    return stamp


def drawing_timelines(analysis,by_id):
    """Bind the native stage evidence to the original pair, never a preview."""
    matching=(analysis.get('comparison_contract') or {}).get('frame_matching') or {}
    profiles={(p.get('source_id'),p.get('start_ns')):p['duration_ns']//1000
              for p in analysis.get('operation_frame_profiles',()) if p.get('duration_ns')}
    forward=_drawing_lanes(matching.get('drawing_stages',()),profiles,False)
    backward=_drawing_lanes(matching.get('reverse_drawing_stages',()),profiles,True)
    if not forward and not backward:return {},{}
    # Unselected janks may have no matching row. Use the callback clock,
    # which can differ from the radar analysis window.
    janks={}
    for identity,finding in by_id.items():
        if finding.get('metric_kind')!='jank':continue
        stamp=_callback_start(finding)
        if stamp is not None:
            source=(finding['source_id'],finding['thread_id'])
            janks.setdefault(source,[]).append((stamp,identity))
    registry={}
    lane_ids={}
    references={r['observation_id']:r for r in matching.get('baseline_references',())}
    timelines={}
    for reverse,rows in ((False,matching.get('rows',())),(True,matching.get('reverse_by_observation',{}).values())):
        for row in rows:
            identity=row['target_observation_id']
            peer_id=row.get('baseline_observation_id')
            if reverse and row['status']=='baseline_jank' and peer_id in timelines:
                # Native unified jank pairs share the exact same physical clocks.
                timelines[identity]=timelines[peer_id]
                continue
            offsets=[]
            for slot,finding in (('target',by_id.get(identity)),('baseline',(by_id if reverse else references).get(peer_id))):
                if not finding:break
                thread=row.get(slot+'_thread_identity') or finding
                stamp=(row.get(slot+'_frame_ref') or {}).get('start_ns')
                if stamp is None:stamp=_callback_start(finding)
                if stamp is None:break
                offsets.append((thread.get('source_id'),thread.get('thread_id'),stamp))
            if not offsets or (peer_id and len(offsets)!=2):continue
            # An occupied sequence may have only the original operation chart.
            for lanes in ((backward,forward) if reverse else (forward,)):
                choices=_drawing_positions(lanes,offsets,reverse)
                if choices:break
            if len(choices)!=1:continue
            key,positions=choices[0]
            scope=by_id[identity].get('scope') or {}
            execution=scope.get('test_case_execution_id')
            window=(key,execution,scope.get('operation_name'))
            # A reverse-only phase split must not overwrite forward evidence.
            token=(lanes is backward,window)
            if token not in lane_ids:
                lane={k:v for k,v in lanes[key].items() if k not in ('clocks','unmatched')}
                lane.update(execution_id=execution,target_source=key[0],target_tid=key[1],
                            baseline_source=key[3],baseline_tid=key[4])
                for j,side in enumerate(('target','baseline')):
                    marked={int(p.split(',',1)[0]) for p in lane[side].split(';') if p.endswith(',1')}
                    if marked:
                        lane[side+'_jank_cards']={str(us):ref for source,origin in lanes[key]['clocks'][j].items()
                            for stamp,ref in janks.get((source,key[j*3+1]),()) if (us:=(stamp-origin)//1000) in marked}
                payload=json.dumps((window,lane),sort_keys=True,separators=(',',':')).encode()
                lane_ids[token]=hashlib.sha256(payload).hexdigest()
                registry[lane_ids[token]]=lane
            timelines[identity]=dict(series_id=lane_ids[token],positions=positions)
    return registry,timelines


def _drawing_positions(lanes,offsets,reverse):
    """Require one series containing the selected callbacks on their source clocks."""
    choices=[]
    for key,lane in lanes.items():
        positions=[]
        for index,(source,tid,stamp) in enumerate(offsets):
            j=1-index if reverse else index
            origin=lane['clocks'][j].get(source)
            if origin is None or tid!=key[j*3+1]:break
            us=(stamp-origin)//1000
            series=lane['baseline' if j else 'target']
            if not (series.startswith(f'{us},') or f';{us},' in series):break
            positions.append(us)
        if len(positions)!=len(offsets):continue
        if len(positions)==1 and 'unmatched' in lane and positions[0] not in lane['unmatched']:continue
        if reverse:
            positions=[positions[1] if len(positions)==2 else None,positions[0]]
        choices.append((key,positions))
    return choices


def _drawing_lanes(spans,profiles,reverse):
    """Store both directions in physical target/baseline order for chart and replay."""
    lanes={}
    for span in spans:
        if reverse:
            span=dict(span,target=span['baseline'],baseline=span['target'])
            for suffix in ('_source','_tid','_origin_ns','_points'):
                if 'target'+suffix in span:
                    span['target'+suffix],span['baseline'+suffix]=span['baseline'+suffix],span['target'+suffix]
            for field in ('events','captures'):
                if field in span:
                    span[field]=dict(target=span[field]['baseline'],baseline=span[field]['target'])
            if 'operation_duration_us' in span:span['operation_duration_us']=span['operation_duration_us'][::-1]
            if 'missing' in span:
                span['missing']=[dict(m,side='target' if m['side']=='baseline' else 'baseline') for m in span['missing']]
        key=tuple(span.get(side+suffix) for side in ('target','baseline')
                  for suffix in ('_source','_tid','_origin_ns'))
        if span.get('target_points') and span.get('baseline_points'):
            duration=span.get('operation_duration_us') or [
                profiles.get((key[j],key[j+2])) for j in (0,3)]
            lanes[key]=dict(target=span['target_points'],baseline=span['baseline_points'],
                            operation_duration_us=duration,events=span.get('events',{}),intervals=[])
            captures=span.get('captures',{})
            if captures:
                lanes[key]['captures']=captures
            lanes[key]['clocks']=tuple({p['source_id']:p['origin_ns'] for p in captures[side] if 'origin_ns' in p}
                              if captures else {key[i]:key[i+2]}
                              for side,i in (('target',0),('baseline',3)))
            if 'unmatched_target_us' in span:
                lanes[key]['unmatched']=set(span['unmatched_target_us'])
        if key in lanes:
            lanes[key]['intervals'].append({name:span[name] for name in
                ('target','baseline','signal','click','missing','lifecycle_boundary') if name in span})
    return lanes


def project_card_ledgers(page):
    """Keep calculated evidence on new cards and replayed checkpoints."""
    from ..report_frame_info import display_ledger, frame_information
    from .report_conclusions import running_frequency_halves
    for name in ('target','baseline'):
        frame = page.get(name)
        if not frame:
            continue
        if ledger := frame.get('frame_attribution'):
            frame['frame_attribution'] = display_ledger(ledger)
        info = frame.get('frame_information') or {}
        if ledger := info.get('frame_attribution'):
            frame['frame_information'] = dict(info, frame_attribution=display_ledger(ledger))
        analysis = frame.get('frame_analysis')
        if not analysis:
            continue
        saved = frame['frame_analysis'] = dict(analysis)
        if 'candidate_audit' in analysis:
            # Keep one result per original index: handoff refs use the array position.
            audit = saved['candidate_audit'] = []
            for candidate in analysis['candidate_audit']:
                item = {key:candidate[key] for key in AUDIT_FIELDS if key in candidate}
                if detail := candidate.get('function_detail'):
                    item['function_detail'] = {key:detail[key] for key in FUNCTION_MEASUREMENTS if key in detail}
                audit.append(item)
        for index, part in enumerate(analysis.get('participants', ())):
            supply = part.get('frequency_supply') or {}
            if 'intervals' not in supply:
                continue
            if saved['participants'] is analysis['participants']:
                if not info:
                    frequency = frame_information(frame).get('cpu_frequency')
                    if frequency:
                        frame['frame_information'] = dict(cpu_frequency=frequency)
                saved['participants'] = list(analysis['participants'])
            compact = dict(supply)
            compact['running_halves_ns'] = running_frequency_halves(analysis, compact.pop('intervals'))
            saved['participants'][index] = dict(part, frequency_supply=compact)


def visible_card(page):
    """Keep the dependency closure of the current frame renderer only."""
    if page is None:return None
    from .report_conclusions import project_saved_conclusions
    page=project_saved_conclusions(page)
    page.pop('oh_frame_diagnosis',None)
    for key in ('work_measurement_comparison','comparison_evidence','comparison_summary',
                'content_paths','content_path_validation','operation_alignment','baseline_operation_alignment',
                'comparison_measurements'):
        page.pop(key,None)
    if isinstance(page.get('difference_investigation'),dict):
        value=page['difference_investigation']
        page['difference_investigation']={k:v for k,v in value.items()
            if k in ('status','attribution','state_deltas_ns','explained_ns','unexplained_ns','diagnostics')}
        if 'diagnostics' in page['difference_investigation']:
            page['difference_investigation']['diagnostics']=[{'reason':row.get('reason')}
                for row in value['diagnostics'] if isinstance(row,dict)]
    def cause(value):
        if not isinstance(value,dict):return value
        # Verdicts and measured blocker evidence are part of the visible
        # conclusion even when integrity gates deny a quantified impact.
        # Remove execution graphs, not non-IO evidence or nested verdicts.
        result={key:item for key,item in value.items() if key not in
            ('investigation','sleep_investigation','dependency_continuation')}
        for key in ('state_hypothesis','sleep_detail'):
            if isinstance(result.get(key),dict):result[key]=cause(result[key])
        if isinstance(result.get('root_cause'),dict):result['root_cause']=cause(result['root_cause'])
        if isinstance(result.get('merged_explanations'),list):
            result['merged_explanations']=[cause(row) for row in result['merged_explanations']]
        return result
    for name in ('target','baseline'):
        if isinstance(page.get(name),dict):
            page[name]=dict(page[name])
            frame=page[name].get('frame_analysis')
            if frame is not None and (not isinstance(frame,dict) or frame.get('schema')!='frame-work-analysis/1' or frame.get('decision_scope')!='frame'):
                raise ValueError('saved frame analysis has an unsupported native schema')
            page[name]['analysis_results']=[cause(row) for row in page[name].get('analysis_results',[])]
    project_card_ledgers(page)
    if 'difference_results' in page:
        page['difference_results']=[cause(row) for row in page['difference_results']]
    return page


def _baseline_page(row,profile,mechanisms,audit,trace_urls=None):
    from .legacy_report_adapter import independent_frame_page
    return independent_frame_page(row,profile,mechanisms,audit,trace_urls)


def _finish_names(pages,by_id,sources):
    from .trace_display_names import pending_name_refs,resolve_frame_trace_names
    from ..trace_thread_names import display_thread_name
    pending=pending_name_refs(pages,by_id,sources)
    cache={path:{tid:display_thread_name(None,tid) for tid,_ in refs}
        for path,refs in pending.items()}
    resolve_frame_trace_names(pages,by_id,sources,name_cache=cache,allow_recovery=False,pending=pending)


def _page_ledger(ledger):
    """Expand ordered native display columns into the existing saved card shape."""
    if not ledger or '_scheduler_display' not in ledger:
        return ledger
    result=dict(ledger)
    columns=result.pop('_scheduler_display')
    if columns['names']:
        result['scheduler_names']=dict(columns['names'])
    if columns['ranges']:
        result['ready_ranges_us']=columns['ranges']
    if columns['peers']:
        result['competition_peers']=[dict(entry=entry,waiter_tid=waiter,thread_id=tid,
                                           thread_name=name,overlap_us=overlap)
                                     for entry,waiter,tid,name,overlap in columns['peers']]
    return result


def prepare(outcome,manifest):
    """Project once, before checkpointing; discard the native analysis envelope."""
    from ..report_frame_info import frame_information
    from .native_preview_projection import project_previews
    from .legacy_report_adapter import _project_frames,_report_profile,_saved_frame_explanations,_frame_members
    from .summary_trace_intervals import _source_bounds
    from .trace_display_names import recover_application_labels
    analysis=outcome['analysis']
    if analysis.get('frame_card_schema')!=SCHEMA:
        from perfsage.native_unit import NativeUnitRejected
        raise NativeUnitRejected('native library lacks final frame-page output; rebuild the paired library')
    if analysis.get('frame_cards_prepared'):return outcome
    raw=[display_row(row) if 'completed_result_payload' in row else row for row in analysis['findings']]
    # Both views can share a ledger. Keep the input immutable and expand its
    # display columns once, before the standalone and paired views diverge.
    projected=[]
    for row in raw:
        view=dict(row,result=project_previews(row['result'])) if 'result' in row else project_previews(row)
        ledger=row.get('frame_attribution')
        if ledger:
            view['frame_attribution']=_page_ledger(ledger)
        mirror=(view.get('result') or {}).get('frame_attribution')
        if mirror:
            view['result']['frame_attribution']=(view['frame_attribution'] if mirror is ledger else _page_ledger(mirror))
        projected.append(view)
    rows=recover_application_labels(projected,analysis.get('sources') or [],allow_recovery=False)
    by_id={row['observation_id']:row for row in rows}
    profile=_report_profile(dict(analysis,metrics=[]),rows)
    members,display=_frame_members(rows,analysis.get('groups',[]))
    # Admission already ran inside the native frame producer. The discarded
    # population grouping is not a second gate on final frame explanations.
    members.update(row['observation_id'] for row in rows if row.get('native_frame_explanations'))
    audit={}
    mechanisms=_saved_frame_explanations(rows,eligible_ids=members,audit_out=audit)
    matching=(analysis.get('comparison_contract') or {}).get('frame_matching') or {}
    matches={row['target_observation_id']:row for row in matching.get('rows',[]) if row.get('target_observation_id')}
    unmatched={identity:row for identity,row in matches.items() if row.get('status')=='unmatched'}
    drawing_series,timelines=drawing_timelines(analysis,by_id)
    from .paired_frame_report import baseline_jank_index,frame_comparison
    baseline_janks=baseline_jank_index(by_id.values())
    baseline_pages={}
    trace_urls={}
    records=[None]*len(rows)
    # Finish each target while its full page is live. Consume standalone
    # baseline pages only after the last pair, retaining native record order.
    for position,row in sorted(enumerate(rows),key=lambda item:item[1].get('side')=='baseline'):
        if '_completed_frame_record' in row:
            records[position]=row['_completed_frame_record']
            continue
        identity=row['observation_id']
        page=row.get('frame_card')
        reverse=(row.get('comparison') or {}).get('direction')=='baseline_to_target'
        if reverse and 'frame_card' not in row:
            # The renderer uses target/baseline slots for current/control. Keep
            # physical sides on findings, source links and checkpoint identities.
            baseline_pages.pop(identity,None)
            view=dict(row,side='target')
            pages=_project_frames((view,),by_id,{identity},dict(profile,has_baseline=True),
                                  matching.get('reverse_by_observation',{}),mechanisms,audit,baseline_janks={},trace_urls=trace_urls)
            page=pages.pop()
            page['comparison_direction']='baseline_to_target'
        elif 'frame_card' not in row and row.get('side')=='target':
            pages=_project_frames((row,),by_id,display,profile,unmatched,mechanisms,audit,
                                  baseline_pages=baseline_pages,baseline_janks=baseline_janks,trace_urls=trace_urls)
            page=pages.pop() if pages else None
        if page and identity in timelines:
            page['drawing_timeline']=timelines[identity]
        candidates=matches.get(identity,{}).get('preanalysis_candidates')
        if page and candidates:
            page['preanalysis_candidates']=candidates
        if not reverse and row.get('side')=='baseline' and 'frame_card' not in row:
            page=(baseline_pages.pop(identity) if identity in baseline_pages else
                  _baseline_page(row,profile,mechanisms,audit,trace_urls))
        if page:
            baseline_id=frame_comparison(row.get('comparison')).get('baseline_observation_id')
            cached=by_id.get(baseline_id,{})
            paired_findings=(('target',row),('baseline',cached))
        if page and (row.get('side')=='target' or reverse):
            if cached.get('frame_card'):
                from copy import deepcopy
                stored=cached['frame_card']
                baseline={key:deepcopy(value if key in ('frame_status','match_reason') else stored['target'].get(key,value))
                    for key,value in (page.get('baseline') or {}).items()}
                for key in ('scheduler_threads','scheduler_accounting','frame_analysis','frame_information','dominant_states','animation_coverage'):
                    if key in stored['target']:baseline[key]=deepcopy(stored['target'][key])
                if page.get('conclusion_mode')=='difference':
                    chart=(page.get('trace_evidence') or {}).get('baseline') or {}
                    if chart.get('supply_bands'):
                        chart['supply_bands']=[band for band in chart['supply_bands']
                            if band.get('label') or band.get('impact_scope')=='dependency' or band.get('observation_only')]
                page['baseline']=baseline
        if page and page.get('baseline'):
            # A peer may have an independent match to a different frame.
            # Only the current frame owns this card's delta.
            page['baseline'].pop('frame_attribution_difference',None)
        if page and 'frame_card' not in row:
            _finish_names([page],by_id,analysis.get('sources') or [])
        if page:
            from ..analysis.model_candidates import llm_candidates
            for name,finding in paired_findings:
                if not isinstance(page.get(name),dict):continue
                # Renderer fallback may borrow a cached physical frame view.
                # Context belongs only to this exact observation's saved facts.
                page[name]=dict(page[name])
                if (analysis.get('android_comparison_groups') or manifest.get('config',{}).get('frame_platform')=='guest') and (
                        environment:=(finding.get('scope') or {}).get('application_environment')):
                    page[name]['application_environment']=environment
                context=finding.get('summary_context') or ((finding.get('frame_card') or {}).get('target') or {}).get('summary_context')
                if context:page[name]['summary_context']=context
                else:page[name].pop('summary_context',None)
                info=frame_information(page[name],finding=finding)
                # The saved card already carries the ledger at frame scope.
                # HTML projection moves it into frame_information on export.
                for key in ('frame_attribution','frame_attribution_difference'):
                    if page[name].get(key):info.pop(key,None)
                if info:page[name]['frame_information']=info
                scope=finding.get('scope') or {}
                if scope.get('harmony_radar_hits'):
                    page[name]['harmony_radar_hits']=scope['harmony_radar_hits']
                    page[name]['actual_frame_ns']=scope['actual_frame_ns']
                agent=finding.get('codrax')
                if agent:
                    page[name]['agent_investigation']={key:agent[key] for key in
                        ('status','error_type','error','endpoint_id') if key in agent}
                    page[name]['agent_investigation']['result_status']=(agent.get('result') or {}).get('status')
                    for key in ('reason_code','answer_markdown'):
                        value=(agent.get('result') or {}).get(key)
                        if value:page[name]['agent_investigation'][key]=value
                candidates=llm_candidates(finding)
                if candidates:page[name]['llm_candidates']=candidates
        record={key:row[key] for key in ('observation_id','source_id','trace_id','metric_id','side','thread_id','start_ns','end_ns',
            'metric_kind','count','analysis_depth','frame_result_complete','completion_source_sha256','completion_analysis_fingerprint') if key in row}
        record['scope']={key:value for key,value in (row.get('scope') or {}).items()
            if key in ('application','frame_application','test_case_name','test_case_execution_id','operation_name','operation_index',
                'operation_type','operation_start_us','operation_end_us','operation_binding_reason','frame_type','frame_types','page_name','platform',
                'application_environment','report_platform','frame_comparison_basis','detector','frame_window_status','analysis_window_basis','analysis_start_ns',
                'analysis_end_ns','analysis_end_basis','do_frame_start_ns','do_frame_end_ns',
                'on_vsync_start_ns','previous_do_frame_end_ns','frame_window_reason',
                'marker_start_ns','marker_end_ns','declared_jank_frames','jank_frame_period_ms',
                'receive_vsync_start_ns','receive_vsync_end_ns','vsync_id','render_tid',
                'presentation_status','frame_association','previous_fence_signal_ns','next_fence_signal_ns',
                'harmony_radar_hits','actual_frame_ns','severity_window_ns','skipped_frame_time_ms')}
        # Keep native units alongside the page so the renderer stays independent of the exchange.
        if page:
            for role, finding in paired_findings:
                raw = finding.get('result') or finding
                if 'frame_display_states_ns' in raw and 'frame_display_unknown_ns' in raw:
                    measured = dict(main_states_ns=raw['frame_display_states_ns'], main_unknown_ns=raw['frame_display_unknown_ns'])
                else:
                    measured = (finding.get('workbench_main_states') or {}).get('target')
                if measured:
                    record.setdefault('workbench_main_states', {})[role] = measured
        record['frame_card']=visible_card(page)
        records[position]=record
    from .ledger_overview import project_heads
    project_heads(record.get('frame_card') for record in records)
    source_rows = []
    for raw_source in analysis.get('sources', []):
        source = {k: v for k, v in raw_source.items() if k in
                  ('source_id', 'side', 'path', 'sha256', 'status', 'error_code', 'error',
                   'target_detection_status', 'skipped_invalid', 'analysis_skipped', 'application_check',
                   'archive_member', 'clock_alignment', 'trace_integrity', 'startup_bind_evidence',
                   'platform', 'frame_platform', 'analysis_platform', 'application_platform_detection')}
        try:
            first, last = _source_bounds(raw_source)
        except ValueError:
            pass  # Older or unavailable sources can have no saved Trace bounds.
        else:
            source.update(trace_start_ns=first, trace_end_ns=last)
        source_rows.append(source)
    page_metadata=dict(status=analysis['status'],frame_result_schema='completed-frame-results/1',
        frame_card_schema=SCHEMA,frame_cards_prepared=True,run_id=manifest['run_id'],
        overview_conclusion_basis=analysis.get('overview_conclusion_basis'),
        sources=source_rows,findings=[record for record in records
            if not (record.get('side')=='target' and record.get('metric_kind')=='jank_reference')])
    if analysis.get('user_operation_replays'):
        page_metadata['user_operation_replays']=analysis['user_operation_replays']
    if drawing_series:page_metadata['drawing_series']=drawing_series
    if matching.get('operation_alignment'):
        page_metadata['operation_alignment']=matching['operation_alignment']
    if 'frame_count_summary' in analysis:
        page_metadata['frame_count_summary']=analysis['frame_count_summary']
    if 'detected_frame_counts_by_platform' in analysis:
        page_metadata['detected_frame_counts_by_platform']=analysis['detected_frame_counts_by_platform']
    if 'android_comparison_groups' in analysis:
        page_metadata['android_comparison_groups']=analysis['android_comparison_groups']
    if 'scenario_catalog' in analysis:
        page_metadata['scenario_catalog']=analysis['scenario_catalog']
    if 'operation_startup_states' in analysis:
        page_metadata['operation_startup_states']=analysis['operation_startup_states']
    if 'operation_frame_profiles' in analysis:
        page_metadata['operation_frame_profiles']=analysis['operation_frame_profiles']
    if 'operation_threshold_counts' in analysis:
        page_metadata['operation_threshold_counts']=analysis['operation_threshold_counts']
    return dict(schema=outcome['schema'],unit_identity=outcome['unit_identity'],
        analysis_fingerprint=outcome['analysis_fingerprint'],analysis=page_metadata,
        receipt=dict(source_identities=outcome['receipt']['source_identities']))


def resume_row(record,manifest):
    """Rebuild the narrow native skip identity from a saved frame-page record."""
    row={key:record[key] for key in ('observation_id','source_id','side','thread_id','start_ns','end_ns',
        'metric_kind','metric_id','count','frame_result_complete','completion_source_sha256','completion_analysis_fingerprint') if key in record}
    row.update(schema='completed-frame-token/1',completed_result_payload=record,analysis_depth='deep')
    source_index=next(i for i,s in enumerate(manifest['sources']) if s['source_id']==row['source_id'])
    row['scope_identity']=dict(source_index=source_index,thread_id=row['thread_id'],start_ns=row['start_ns'],
        end_ns=row['end_ns'],observation=dict(observation_id=row['observation_id']))
    row['scope']=record.get('scope') or {}
    return row


def display_row(value):
    """Restore only a renderer view; the native kernel never reads card fields."""
    row=dict(value['completed_result_payload'])
    row['_completed_frame_record']=value['completed_result_payload']
    page=row.get('frame_card') or {}
    target=page.get('target') or {}
    scope=dict(row.get('scope') or {})
    scope.update({key:value for key,value in dict(application=page.get('app_name'),test_case_name=page.get('test_scene_name'),
        operation_name=page.get('atom_scene_operation'),platform=target.get('platform'),
        do_frame_vsync_id=target.get('vsync_id')).items() if value is not None})
    row['scope']=scope
    states={value['name']:int(round(value['duration_ms']*1e6)) for value in target.get('scheduler_states',[])}
    row['result']=dict(states_ns=states,frame_trace_window=(page.get('trace_evidence') or {}).get('target'))
    row['native_frame_explanations']=[]
    return row
