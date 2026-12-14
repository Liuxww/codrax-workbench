"""Review unresolved native observations without widening comparison scope."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from perfsage import native_unit
from perfsage.native_trace_text import export_frame_window
from .contracts import stable_id
from .finding_evidence import evidence_id


TOOL_ALLOWANCE = 5
_FAMILIES = {'running':'frequency_thermal', 'sleep':'lock', 'runnable':'system_cpu',
             'io':'storage_io', 'd':'lock'}
_METRICS = {'running': 'running_ns', 'sleep': 'sleep_ns', 'runnable': 'runnable_ns',
            'd': 'blocked_ns', 'io': 'io_wait_ns'}


def review_calls(questions, targets, receipts, remaining):
    """Ask only for a missing witness on a window already admitted by the tool."""
    if remaining <= 0:
        return []
    tried={(r['args'].get('observation_id'),r['args'].get('family')) for r in receipts
           if r['tool']=='inspect_frame_window'}
    calls=[]
    for q in questions:
        key=q['observation_id']
        family=_FAMILIES[q['state']]
        if q['status'] != 'delegated' or key not in targets or (key,family) in tried:
            continue
        calls.append(dict(name='inspect_frame_window',args=dict(observation_id=key,family=family,offset=0)))
        if len(calls)==remaining:
            break
    return calls


def record_question(review, frame, source, complete, investigation):
    """Keep the largest increase per phase, state and native evidence gap."""
    if frame['side'] != 'target' or not frame.get('count', 1):
        return
    investigation = investigation or {}
    status = investigation.get('status')
    if status in ('explained', 'no_regression'):
        return
    attr = investigation.get('attribution') or {}
    primary = attr.get('primary') or {}
    state = primary.get('state')
    phase = next((p['target'] for p in attr.get('phases', ()) if p['phase'] == primary.get('phase')), None)
    scope = frame['scope']
    match = frame.get('comparison') or {}
    reason = None
    if not complete:
        reason = 'frame_incomplete'
    elif status not in ('partial', 'incomplete', 'unexplained') or not phase or state not in _METRICS:
        reason = primary.get('kind') or status or 'no_native_attribution'
    elif (source['side'] != 'target' or source.get('test_case_name') != frame['test_case']
          or not scope.get('test_case_execution_id')
          or scope['test_case_execution_id'] != source.get('test_case_execution_id')
          or not frame.get('thread_id') or attr['target_tid'] != frame['thread_id']
          or not frame['start_ns'] <= phase['start_ns'] < phase['end_ns'] <= frame['end_ns']):
        reason = 'frame_scope_mismatch'
    elif (source.get('trace_integrity') or {}).get('status') == 'loss_observed':
        reason = 'trace_loss_observed'
    if reason:
        blocked = review.setdefault('blocked', {})
        blocked[reason] = blocked.get(reason, 0) + 1
        return
    candidates = review.setdefault('candidates', {})
    group = (primary['phase'], state, primary['kind'])
    previous = candidates.get(group)
    if previous and previous['delta_ns'] >= primary['delta_ns']:
        previous['group_size'] += 1
        return
    context = match.get('codrax_context') or {}
    candidates[group] = dict(observation_id=frame['observation_id'], source_id=frame['source_id'],
        group_size=previous['group_size']+1 if previous else 1,
        thread_id=frame['thread_id'], execution=scope['test_case_execution_id'],
        vsync=frame['frame_metrics']['vsync_id'], platform=scope.get('platform'),
        layer=scope.get('application_environment') or scope.get('platform'),
        start_ns=phase['start_ns'], end_ns=phase['end_ns'], phase=primary['phase'],
        state=state, delta_ns=primary['delta_ns'], target_ns=primary['target_ns'], kind=primary['kind'],
        correspondence=context.get('frame_correspondence', 'not_established'))


def _inspect(inputs, item, check, review, application):
    """The existing native operation query attributes slices to the innermost call."""
    sid = item['source_id']
    start, end = item['start_ns'], item['end_ns']
    cancelled = lambda: (check() or False)
    with inputs.borrow([sid], check) as sources, TemporaryDirectory(dir=inputs.run) as scratch:
        source = sources[sid]
        if source['format'] not in ('text_ftrace', 'openharmony_sys'):
            return dict(reason='unsupported_format')
        path = Path(scratch) / 'frame.ftrace'
        export = export_frame_window(source, path, start, end, cancelled=cancelled,
                                     compute_admission=inputs.compute_admission)
        if not export['complete']:
            return dict(reason='incomplete_export')
        clip = dict(source_id=sid, path=str(path), format='text_ftrace', side='target')
        if item['layer']=='guest':
            clip['platform']='guest'
        request=dict(schema='native-summary-frame-scan-request/1', source=clip,
                     configuration=inputs.configuration,start_ns=start,end_ns=end)
        def resources():
            check()
            query=dict(observation_id=item['observation_id'],thread_id=item['thread_id'],
                       start_ns=start,end_ns=end,lock_detail=int(item['state'] in ('sleep','d')),
                       file_storage=int(item['state']=='io'),runnable_detail=int(item['state']=='runnable'))
            window=dict(id=item['id'],start_ns=start,end_ns=end,evidence_only=1,frames=[query])
            result=inputs.execute_uncached(dict(request,thread_id=0,catalogue_application=application,
                operation_resource_windows=[window],reuse_source_only=1),cancelled=cancelled)
            if (result.get('trace_integrity') or {}).get('status')=='loss_observed':
                return None
            return result['windows'][0]['frames'][0]
        if item['state'] in ('io','runnable'):
            sample=resources()
            metric=_METRICS[item['state']]
            if not sample or sample['scheduler'][metric]!=item['target_ns']:
                return dict(reason='incomplete_scheduler')
            family='storage_io' if item['state']=='io' else 'system_cpu'
            return dict(metric=metric,duration_ns=sample['scheduler'][metric],
                        observations=sample['totals'][family][:3])
        receipt = inputs.execute_uncached(dict(request,thread_id=item['thread_id'],
            operation_context_only=True, operation_evidence=True,
            operation_wait_evidence=item['state'] in ('sleep', 'd')), cancelled=cancelled)
        if (receipt.get('trace_integrity') or {}).get('status') == 'loss_observed':
            return dict(reason='trace_loss_observed')
        scheduler = receipt['operation_scheduler']
        metric = _METRICS[item['state']]
        # This query excludes IO from covered_ns. Require the chosen state itself
        # to agree with the native full-source measurement on exactly this phase.
        if scheduler.get(metric) != item['target_ns']:
            return dict(reason='incomplete_scheduler')
        wait = receipt.get('operation_longest_observed_wait')
        if wait and not (start <= wait['start_ns'] < wait['end_ns'] <= end
                         and wait['state']=={'sleep':3,'d':4}.get(item['state'])):
            wait=None
        # Reuse the clip. Verify the observed lock intervals against the wait,
        # never identify an owner just because the same thread woke the target.
        lock_check=None
        if wait and review['reads']<TOOL_ALLOWANCE:
            review['reads']+=1
            sample=resources()
            if sample is not None:
                locks=sample['lock_observations']
                overlap=[lock for lock in locks if any(span['start_ns']<wait['end_ns']
                         and wait['start_ns']<span['end_ns'] for span in lock['intervals'])]
                lock_check=dict(observed=len(locks),overlapping=len(overlap),
                    verdict='overlap_only' if overlap else 'observed_locks_excluded' if locks else 'no_observations',
                    intervals=[dict(start_ns=s['start_ns'],end_ns=s['end_ns']) for lock in locks[:3]
                               for s in lock['intervals'][:1]])
    measured = dict(metric=metric, duration_ns=scheduler[metric])
    point = max(receipt['operation_state_slices'], key=lambda p:p.get(metric, 0), default=None)
    if point and point.get(metric):
        measured.update(point=point['name'], point_ns=point[metric])
    if wait:
        measured['wait'] = {k: wait[k] for k in ('start_ns','end_ns','waker_tid','waker_name')}
        if lock_check is not None:
            measured['lock_check']=lock_check
    return measured


def investigate(review, operation_id, inputs, check, *, has_flow, has_endpoint, limit, application):
    """Charge local reads to the same operation tool allowance, including unsuccessful reads."""
    review['route'] = ('no_operation_window' if not has_flow else
                       'operation' if has_endpoint else 'no_endpoint')
    review['endpoint_configured']=has_endpoint
    questions = sorted(review.pop('candidates', {}).values(), key=lambda q:-q['delta_ns'])
    review.update(questions=questions, reads=0, not_sampled=sum(q['group_size']-1 for q in questions))
    for index,item in enumerate(questions):
        check()
        item['id'] = stable_id('frame-question', (operation_id, item['observation_id'], item['phase'], item['state']))
        if has_flow and has_endpoint:
            item.update(status='delegated', reason='operation_investigation',
                        action='inspect_frame_window', family=_FAMILIES[item['state']])
            continue
        if not inputs or index>=limit or review['reads']>=TOOL_ALLOWANCE:
            item.update(status='deferred', reason='budget' if inputs else 'no_source')
            continue
        prior_reads=review['reads']
        review['reads'] += 1
        started=monotonic()
        item['action']='native_phase_query'
        try:
            measured = _inspect(inputs, item, check, review, application)
        except native_unit.NativeUnitCancelled:
            raise
        except (OSError, RuntimeError, ValueError) as error:
            check()
            item.update(status='blocked', reason='frame_query_failed', error=str(error))
            continue
        finally:
            item.update(reads=review['reads']-prior_reads, elapsed_ms=round((monotonic()-started)*1000,3))
        if 'reason' in measured:
            item.update(status='blocked', **measured)
            continue
        fact = dict(kind='measurement', scope='single_side', side='target', source='frame_followup',
                    **{k:item[k] for k in ('observation_id','source_id','thread_id','execution','vsync',
                                          'platform','layer','start_ns','end_ns','phase')},
                    **measured, target=f"{measured['duration_ns']/1e6:.3f} ms",
                    caliber='目标帧局部量测，函数只计区间内排他状态耗时，唤醒关系不证明阻塞起因。')
        item.update(status='partial', fact=fact, evidence_id=evidence_id(operation_id, fact),
                    reason='dependency_unverified' if 'wait' in measured else
                           'function_coverage' if item['kind']=='unknown_cpu_execution' else 'mechanism_unverified')
        if 'lock_check' in measured:
            item['lock_verdict']=measured['lock_check']['verdict']
    return review


def review_results(row, operation_id):
    """Link local observations and actual deep receipts without promoting their scope."""
    evidence=row['operation_evidence']
    followup=evidence['frame_followup']
    paired=(evidence.get('resource_review') or {}).get('frame_attribution') or {}
    revision=evidence.get('operation_summary') or {}
    entries=[]
    for q in followup['questions']:
        item={k:v for k,v in q.items() if k!='fact'}
        if q['status']=='delegated':
            if (paired.get('kind')=='paired' and paired['observation_id']==q['observation_id']
                    and any(m['metric']=='main.'+q['state'] for m in paired['states'])):
                item.update(status='partial',reason='paired_witness',receipt_id=paired['receipt_id'])
            else:
                item.update(status='open',reason='no_confirmed_witness')
                for ref,fact in revision.get('supplemental_evidence',{}).items():
                    if (fact.get('observation_id')==q['observation_id'] and fact.get('family')==q['family']
                            and fact.get('side')=='target' and fact.get('source_id')==q['source_id']
                            and fact.get('thread_id')==q['thread_id'] and fact.get('durations')
                            and fact['start_ns']<=q['start_ns']<q['end_ns']<=fact['end_ns']):
                        item.update(status='partial',reason='single_side_window',ref=ref,
                                    input_id=revision['input_id'],evidence_id=evidence_id(operation_id,fact))
                        break
        entries.append(item)
    return dict(followup, questions=entries)


def describe(fact):
    label={'running_ns':'运行','sleep_ns':'睡眠','runnable_ns':'就绪等待',
           'blocked_ns':'不可中断等待','io_wait_ns':'IO 等待'}[fact['metric']]
    phase={'before_callback':'回调前','callback':'回调中','after_callback':'回调后','whole_frame':'分析窗口'}[fact['phase']]
    text=f"目标帧 {fact['vsync']} {phase}{label} {fact['target']}"
    if point:=fact.get('point'):
        short=point if len(point)<=64 else point[:61]+'…'
        text+=f"，其中 {short} 的排他{label}为 {fact['point_ns']/1e6:.3f} ms"
    if wait:=fact.get('wait'):
        text+=f"，最长已观测等待 {(wait['end_ns']-wait['start_ns'])/1e6:.3f} ms"
        if wait['waker_tid']>0:
            text+=f"，观察到 {wait['waker_name'] or wait['waker_tid']} 唤醒"
        locks=fact.get('lock_check')
        if locks and locks['observed'] and not locks['overlapping']:
            text+=f"，已观测的 {locks['observed']} 条锁记录均与该等待不重叠"
        text+='，阻塞起因待核实'
    return text+'。'
