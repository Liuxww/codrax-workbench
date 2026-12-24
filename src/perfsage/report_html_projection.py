"""HTML consumer fields only; saved native cards are never modified here."""
import json

from .analysis.result_formatting import io_object_label
from .report_frame_evidence import compact_dense_marks, compact_dependency_io, merge_component_build
from .report_frame_info import display_ledger, frame_information


IO_FIELDS=frozenset(('file','file_path','path','dev','ino','ino_text','count',
    'impact_duration_ns','impact_ns','thread_id','thread_name','file_identity_kind'))
PROBLEM_FIELDS=frozenset(('label','key','mechanism','impact_ns'))
# report.js: conclusion identity/rank, text/search, lock groups, worker evidence,
# merged-source context, source links, competitors and saved IO traversal.
CAUSE_FIELDS=frozenset(('root_cause','root_cause_id','rank','lock_group',
    'root_cause_thread_id','thread_id','evidence','evidence_details','lock_events','state_supplement',
    'waiting_thread_id','investigation_detail','code_guidance','priority_competitors',
    'root_cause_scope','analysis_context','impact_duration_ms',
    'io_detail','io_objects','io_files','state_hypothesis','sleep_detail','merged_explanations','report_rank'))


def _io_entry(value,seen):
    if not isinstance(value,dict):return value
    result={key:item for key,item in value.items() if key in IO_FIELDS}
    label=(result.get('file') or result.get('file_path') or result.get('path')
           or io_object_label(result))
    if label is None:return result
    # Aliases may describe the same displayed file. Keep the original fields,
    # but compare identity, thread and measurements, never just the file name.
    identity={key:item for key,item in result.items() if key not in ('file','file_path','path')}
    identity['file']=label
    for alias in ('file_path','path'):
        if alias in result and result[alias]!=label:identity[alias]=result[alias]
    key=json.dumps(identity,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if key in seen:return None
    seen.add(key)
    return result


def _io_list(values,seen):
    if not isinstance(values,list):return values
    result=[]
    for value in values:
        entry=_io_entry(value,seen)
        if entry is not None:result.append(entry)
    return result


def _cause(value,seen=None,*,state=False):
    if not isinstance(value,dict):return value
    if seen is None:seen=set()
    result={key:item for key,item in value.items() if key in CAUSE_FIELDS}
    # Keep only the identities needed to associate an existing execution
    # finding with its graded function. Never export the full interval list.
    if value.get('measurement_basis') == 'exclusive_running':
        lines = {lines[0] for marker in value.get('trace_markers') or ()
                 if (lines := (marker.get('source_function_ref') or {}).get('source_lines'))}
        if lines:
            result['work_source_lines'] = sorted(lines)
    if value.get('measurement_basis') in ('running_with_all_allowed_higher_capacity_occupied',
                                          'estimated_migration_saved_running'):
        result.update({key:value[key] for key in ('measurement_basis','impact_duration_ns','thread_name') if key in value})
        parent=value.get('investigation_parent')
        if parent:
            result['investigation_parent']={key:parent[key] for key in
                ('family','worker_tid','worker_name','waiting_thread_id','contribution_ns') if key in parent}
    if state and isinstance(result.get('evidence'),dict):
        result['evidence']={key:item for key,item in result['evidence'].items() if key!='io_files'}
    # Match savedIoObjects traversal: detail, other files, objects, state,
    # sleep root, merged sources. A separate conclusion gets a fresh set.
    detail=value.get('io_detail')
    if isinstance(detail,dict):
        projected=_io_entry(detail,seen) or {}
        others=_io_list(detail.get('other_files') or [],seen)
        if others:projected=dict(projected,other_files=others)
        if projected:result['io_detail']=projected
        else:result.pop('io_detail',None)
    if 'io_objects' in result:
        objects=_io_list(result['io_objects'],seen)
        if objects:result['io_objects']=objects
        else:result.pop('io_objects')
    # io_files is retained as an explicitly requested compact legacy list;
    # it is not one of savedIoObjects' visible sources.
    if 'io_files' in result:result['io_files']=_io_list(result['io_files'],set())
    if isinstance(value.get('state_hypothesis'),dict):
        result['state_hypothesis']=_cause(value['state_hypothesis'],seen,state=True)
    if isinstance(value.get('sleep_detail'),dict):
        sleep=value['sleep_detail']
        result['sleep_detail']=({'root_cause':_cause(sleep['root_cause'],seen)}
                                if 'root_cause' in sleep else {})
    if isinstance(value.get('merged_explanations'),list):
        result['merged_explanations']=[_cause(row,seen) for row in value['merged_explanations']]
    return result


def _frame_cause_rows(frame, causes):
    """Fill only missing state explanations in the display copy, after root ranking."""
    displayed=[_cause(row) for row in causes]
    if not frame.get('dominant_states') or any(row.get('root_cause_id')=='trace_truncated' for row in causes):
        return displayed
    local=frame.get('frame_local_observation') or {}
    local_only=local.get('domain')=='frame_local_absolute'
    covered={'running'} if local_only else set()
    titles=set()
    for cause in (() if local_only else causes):
        for row in (cause, *(cause.get('merged_explanations') or [])):
            if (row.get('root_cause_id')=='unknown' or row.get('causal_claim') is False
                    or row.get('status') in ('insufficient','candidate','unavailable')
                    or row.get('analysis_context')=='pre_frame'):
                continue
            titles.add(row.get('root_cause'))
            hypothesis=row.get('state_hypothesis') or {}
            state=row.get('scheduler_state') or hypothesis.get('scheduler_state') or hypothesis.get('state')
            if state:
                covered.add(state)
            elif (row.get('original_root_cause_id')=='sleep_dependency'
                  or row.get('root_cause_id') in ('sleep_dependency','synchronous_wait')
                  or row.get('sleep_detail')):
                covered.add('sleep')
    for observation in frame['dominant_states']:
        state=observation['state']
        if observation['thread_role'] not in ('main','thread','work') or state in covered:
            continue
        title=observation.get('title')
        if title and title in titles:
            continue
        name={'sleep':'Sleep','d':'D','io':'IO','running':'Running','runnable':'Runnable'}[state]
        thread,scope={'work':('主线程与渲染线程合计','去重后累计线程时间'),
                      'main':('主线程','帧时长'),'thread':('帧线程','帧时长')}[observation['thread_role']]
        duration=observation['duration_ns']
        details=[f"{thread} {name} {duration/1e6:.2f} ms，占{scope} {duration/observation['scope_ns']:.2%}"]
        reason=observation['reason']
        if reason=='delegated':
            continue
        if reason=='supported':
            title=title or f'{name} 耗时'
            impact='估算影响' if observation.get('mechanism')=='cpu_supply' else '影响'
            details.append(f"{impact} {observation['impact_ns']/1e6:.2f} ms")
        else:
            title=f'{name} 耗时，原因待确认'
            if reason=='below_threshold':
                label={'sleep_dependency':'依赖线程阻塞','lock_contention':'锁等待','function_load':'函数执行',
                       'cpu_supply':'供给不足','io_blocking':'IO 阻塞','cpu_scheduling_delay':'调度延迟',
                       'priority_insufficiency':'优先级不足','interrupt_pressure':'中断影响'}.get(observation['mechanism'],'相关机制')
                details.append(f"发现{label}线索，候选影响 {observation['impact_ns']/1e6:.2f} ms，低于根因门槛 {observation['threshold_ns']/1e6:.2f} ms")
            elif reason=='trace_loss':
                details.append('Trace 存在丢失，无法可靠归因')
            else:
                details.append({'sleep':'锁和唤醒链证据不足，无法确认等待原因','d':'尚未确认不可中断等待的阻塞来源',
                                'running':'函数、供给和中断证据不足，无法确认执行开销来源',
                                'runnable':'尚未确认就绪后等待调度的原因','io':'尚未确认 IO 等待来源'}[state])
        supplement=dict(root_cause=title,root_cause_id='unknown',state_supplement=True,
                        scheduler_state=state,causal_claim=False,evidence='；'.join(details))
        if len(displayed)==1 and displayed[0].get('root_cause_id')=='unknown' and not displayed[0].get('state_supplement'):
            displayed[0]=dict(displayed[0],**supplement)
        else:
            displayed.append(supplement)
    return displayed


def project_frame_fields(item):
    """Project one card for HTML, after conclusion formatting is complete."""
    if not isinstance(item,dict):return item
    result=dict(item)
    result.pop('ledger_heads', None)  # Publication index only. Cards render the complete ledger.
    evidence = item.get('trace_evidence') or {}
    windows = evidence
    for side in ('target','baseline'):
        value=item.get(side)
        if not isinstance(value,dict):continue
        projected={key:entry for key,entry in value.items() if key not in (
            'frame_analysis','summary_context','dominant_states','frame_attribution','frame_attribution_difference')}
        if isinstance(value.get('problem_causes'),list):
            projected['problem_causes']=[{key:entry for key,entry in row.items() if key in PROBLEM_FIELDS}
                if isinstance(row,dict) else row for row in value['problem_causes']]
        causes = value.get('analysis_results')
        window = evidence.get(side) if isinstance(evidence, dict) else None
        info = frame_information(value, window=window)
        ledger = (info or {}).get('frame_attribution') or {}
        if info:
            if ledger:
                ledger = info['frame_attribution'] = display_ledger(ledger)
            if ledger.get('sparse_work'):
                from .vnext.frame_local_projection import running_observation_text
                info['frame_attribution'] = dict(ledger, sparse_work={
                    role: dict(row, evidence=running_observation_text(row))
                    for role, row in ledger['sparse_work'].items()})
            projected['frame_information'] = info
        if isinstance(window, dict):
            # Lazy trace windows are unavailable when the paired card first renders.
            scope=value.get('frame_analysis') or {}
            if (item.get('baseline_match') or {}).get('matched') and 'start_ns' in scope and 'end_ns' in scope:
                link=next((row for row in window.get('frame_links',()) if row.get('role')=='main'
                           and row.get('frame_identity')==value.get('vsync_id')),None)
                if link:
                    projected['frame_timing']=dict(start_ns=scope['start_ns'],end_ns=scope['end_ns'],
                        callback_start_ns=link['start_ns'],callback_end_ns=link['end_ns'])
            compact = window
            if isinstance(causes, list) and all(isinstance(row, dict) for row in causes):
                causes, compact = merge_component_build(causes, window, item.get('key_evidence') or ())
            compact = compact_dense_marks(compact)
            # Legacy IO compaction selects up to three thread pairs by decision
            # rank. A displayed ledger path may depend on a different relay.
            has_paths = any(peer.get('wake_paths') for peers in ledger.get('entry_blockers', {}).values()
                            for peer in peers)
            if not has_paths and isinstance(causes, list) and all(isinstance(row, dict) for row in causes):
                compact = compact_dependency_io(causes, compact)
            if compact is not window:
                if windows is evidence:
                    windows = dict(evidence)
                windows[side] = compact
        if isinstance(causes, list) or value.get('dominant_states'):
            projected['analysis_results']=_frame_cause_rows(value,causes or [])
        result[side]=projected
    info = (result.get('target') or {}).get('frame_information') or {}
    delta = info.get('frame_attribution_difference')
    if delta and delta.get('status') == 'measured':
        from .vnext.blocking_evidence import blocking_evidence, wait_increases
        baseline = (result.get('baseline') or {}).get('frame_information') or {}
        waits = blocking_evidence(info.get('frame_attribution', {}), delta, baseline.get('frame_attribution', {}))
        info['frame_attribution_difference'] = dict(delta, blocking_evidence=waits,
                                                    wait_increases=wait_increases(delta))
    if isinstance(item.get('difference_results'),list):
        result['difference_results']=[_cause(row) for row in item['difference_results']]
    if windows is not evidence:
        result['trace_evidence'] = windows
    return result
