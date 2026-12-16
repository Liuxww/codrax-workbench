"""Shared result labels, evidence and impact projections (no Trace queries)."""
def function_work_text(detail):
    """Describe the selected work without re-estimating it from the frame."""
    raw = detail['exclusive_running_ns'] / 1e6
    equivalent = detail.get('equivalent_exclusive_running_ns')
    if equivalent is None:
        return 'Running %.2f ms' % raw
    text = '排他 Running %.2f ms，等效大核 %.2f ms' % (raw, equivalent / 1e6)
    if detail.get('uncovered_exclusive_running_ns'):
        text += '（其中 %.3f ms 缺频点未折算）' % (detail['uncovered_exclusive_running_ns'] / 1e6)
    if 'baseline_equivalent_exclusive_running_ns' in detail:
        text += '，基线等效大核 %.2f ms' % (detail['baseline_equivalent_exclusive_running_ns'] / 1e6)
        if detail.get('baseline_uncovered_exclusive_running_ns'):
            text += '（其中 %.3f ms 缺频点未折算）' % (detail['baseline_uncovered_exclusive_running_ns'] / 1e6)
    if 'equivalent_exclusive_running_delta_ns' in detail:
        text += '，等效增量 %+.3f ms' % (detail['equivalent_exclusive_running_delta_ns'] / 1e6)
    return text


def frame_supply_amounts(supply):
    """Format native measurements at a common precision for cards and summaries."""
    amounts = {
        '整帧供给损失': supply.get('impact_duration_ns', supply.get('compute_saved_ns')),
        '频率损失': supply.get('frequency_total_saved_ns'),
        '核簇损失': supply.get('cluster_saved_ns'),
        '限频': supply.get('limit_saved_ns'),
        '提频慢': supply.get('ramp_saved_ns'),
        '未归因': supply.get('unexplained_saved_ns'),
    }
    # Use more digits only when rounding hides a positive amount or breaks
    # either displayed sum. Never fill in missing measurements on old cards.
    for digits in range(3, 7):
        unit = 10 ** (6 - digits)
        shown = [round(ns / unit) if ns is not None else None for ns in amounts.values()]
        total, frequency, cluster, limit, ramp, unknown = shown
        if any(ns and not value for ns, value in zip(amounts.values(), shown)):
            continue
        if None not in shown[:3] and frequency + cluster != total:
            continue
        if None in (frequency, limit, ramp, unknown) or limit + ramp + unknown == frequency:
            break
    return {name: f'{value / 10**digits:.{digits}f} ms'
            for name, value in zip(amounts, shown) if value is not None}


def sustained_low_evidence(supply):
    """This observation explains part of the residual without adding a cause."""
    loss = supply.get('sustained_low_saved_ns')
    if not loss:
        return ''
    running = supply['sustained_low_running_ns']
    return (f'；持续低频运行累计 {running/1e6:.3f} ms，各段内未见升频，'
            f'对应损失 {loss/1e6:.{6 if loss < 1000 else 3}f} ms 已计入未归因部分')


def frame_supply_evidence(supply):
    """Describe saved native frame work; never infer a wall-clock saving."""
    if supply.get('schema') != 'frame-work-supply/1':
        return None
    amount = supply.get('impact_duration_ns')
    if amount is None:
        return '整帧供给计量不完整；已知累计 CPU 工作损失 %.3f ms，未确认总量' % (supply.get('known_saved_ns', 0)/1e6)
    fields = frame_supply_amounts(supply)
    detail = ''
    if supply.get('frequency_total_saved_ns') and supply.get('limit_saved_ns') == supply.get('ramp_saved_ns') == 0:
        detail = '（全部未归因，证据不足以确认限频或提频慢）'
    elif supply.get('frequency_total_saved_ns'):
        parts = [name + ' ' + fields[name] for name, key in (
            ('限频','limit_saved_ns'), ('提频慢','ramp_saved_ns'), ('未归因','unexplained_saved_ns'))
            if supply.get(key)]
        if parts:
            prefix = '旧记录仅列已归因部分：' if '未归因' not in fields else ''
            detail = '（' + prefix + '、'.join(parts) + '）'
    return (f"整帧累计 CPU 供给损失（估算） {fields['整帧供给损失']}；"
            f"其中频率损失 {fields.get('频率损失', '未确认')}{detail}，"
            f"核簇供给损失 {fields.get('核簇损失', '未确认')}{sustained_low_evidence(supply)}"
            '；不等于帧墙钟收益')


from .rules import normalize_thread_name, normalize_caller_symbol
from .labels import mechanism_label
from .model_candidates import is_llm_candidate


def _native_display_title(hypothesis):
    """Validate an existing native display envelope; do not manufacture a title."""
    saved_display=hypothesis.get('root_cause_display') or {}
    if (isinstance(saved_display,dict) and saved_display.get('schema')=='native-root-cause-display/1' and
            saved_display.get('mechanism')==(hypothesis.get('mechanism') or hypothesis.get('root_cause_id')) and
            isinstance(saved_display.get('title'),str) and saved_display['title']):
        return saved_display['title']
    return None


def _hypothesis_title(hypothesis):
    if hypothesis.get('impact_admission') in ('below_threshold','not_quantified'):
        return '原因待确认'
    saved_display=_native_display_title(hypothesis)
    if saved_display:return saved_display
    if (hypothesis.get('source')=='native_content_submission' and
            hypothesis.get('mechanism')=='window_presentation' and
            hypothesis.get('status')=='supported' and
            hypothesis.get('causal_claim') is False):
        # The native window packet already chose this observation. Its source
        # describes the saved producer evidence, not a separate root mechanism.
        return hypothesis.get('summary') or '原因待确认'
    if hypothesis.get('source') in ('window_observation','window_execution'):
        return hypothesis.get('summary') or '原因待确认'
    if hypothesis.get('source')=='codrax':
        return hypothesis.get('summary') or hypothesis.get('cause') or '原因待确认'
    detail=hypothesis.get('sleep_detail') or {}
    if (hypothesis.get('mechanism')=='synchronous_wait' and
            detail.get('blocker_thread_name') and detail.get('contribution_ns',0)>0):
        observation=detail.get('blocker_state_observation') or {}
        summary=observation.get('summary') if isinstance(observation,dict) and observation.get('schema')=='native-blocker-state-observation/1' else None
        return '%s被%s阻塞，%s' % (
            detail.get('blocked_function') or '主线程函数',
            normalize_thread_name(detail['blocker_thread_name']),summary or '阻塞线程根因待确认')
    if (hypothesis.get('mechanism')=='lock_contention' and
            hypothesis.get('status')!='supported' and
            hypothesis.get('reason')=='D状态增加，但没有可关联到D区间的caller证据'):
        return 'D状态增加'
    if hypothesis.get('mechanism')=='sleep_dependency':
        detail=hypothesis.get('sleep_detail') or {}
        nested=detail.get('root_cause') or {}
        if nested:
            return '%s被%s阻塞，%s' % (
                detail.get('blocked_function') or '主线程函数',
                normalize_thread_name(detail.get('blocker_thread_name')) or '未知线程',_hypothesis_title(nested))
        return detail.get('cause') or hypothesis.get('cause') or '原因待确认'
    return mechanism_label(hypothesis,normalize_thread=normalize_thread_name,
                           normalize_caller=normalize_caller_symbol)


def project_native_cause_titles(rows):
    """Final display projection, after merges; never changes cause identity/count."""
    result=[]
    for row in rows:
        if isinstance(row,dict):
            if title:=row.get('lock_display_title'):
                row=dict(row,root_cause=title)
            elif _native_display_title(row):
                row=dict(row,root_cause=_hypothesis_title(row))
        result.append(row)
    return result


def _display_hypothesis(finding):
    """Retain a confirmed primary; otherwise expose confirmed core-state evidence."""
    # Validation retains raw kernel verdicts for audit. A published downgrade
    # must remain unresolved; audit evidence cannot promote it in a report.
    hypotheses=[row for row in finding.get('hypotheses') or []
        if not row.get('supplementary') and not is_llm_candidate(row)]
    for row in hypotheses:
        if row.get('status')=='supported' and _hypothesis_title(row)!='原因待确认':return row
    for primary in hypotheses:
        analysis=primary.get('state_analysis') or {}
        selected=set(analysis.get('selected_states') or [])|set(analysis.get('switching_states') or [])
        for row in analysis.get('branches') or []:
            if 'selected_states' in analysis and row.get('state') not in selected:continue
            if (row.get('status')=='supported' and not is_llm_candidate(row) and
                    _hypothesis_title(row)!='原因待确认'):
                return dict(row,state_analysis=analysis)
    return hypotheses[0] if hypotheses else {}


def function_load_evidence(detail, impact_ns, *, name=None):
    """Keep the measured impact visible before the optional object breakdown."""
    text = '%s：%s，调用 %d 次，影响时长 %.2f ms' % (
        detail.get('name') or name or '线程', function_work_text(detail),
        detail.get('calls') or 0, impact_ns / 1e6)
    return text + '；' + detail['object_evidence'] if detail.get('object_evidence') else text


def wait_evidence_text(h):
    text=_wait_evidence_text(h)
    if h.get('reason')=='trace_capture_integrity_incomplete':
        text='Trace 完整性不足；根因待确认，影响时长未量化。以下为调查记录，其中原有估计不作为有效影响量：'+text
    if h.get('mechanism')=='priority_inversion':
        from .result_formatting import priority_pair_text
        text=priority_pair_text(h)+'；'+text
    context=h.get('thread_business_context')
    if context:
        from .thread_business import describe
        return describe(context)+'；'+text
    return text


def _wait_evidence_text(h):
    """Measured details, not the generic rule-engine evidence-status message."""
    if h.get('network_detail'):return h['reason']
    if h.get('running_clue'):
        from .running_clues import describe
        return describe(h['running_clue'])
    sleep=h.get('sleep_detail') or {}
    if sleep:
        nested=sleep.get('root_cause') or {}
        def with_observed_states(text):
            from .result_formatting import blocker_state_text
            measured=blocker_state_text(sleep.get('blocker_state_observation'))
            return text+'；'+measured if measured else text
        context=(sleep.get('analysis_diagnostic') or {}).get('thread_business_context')
        if context:
            from .thread_business import describe
            if context==nested.get('thread_business_context'):return with_observed_states(wait_evidence_text(nested))
            return with_observed_states(describe(context)+'；'+wait_evidence_text(nested))
        if nested.get('running_clue') and not sleep.get('cause'):return with_observed_states(wait_evidence_text(nested))
        return with_observed_states('%s；%s'%(sleep.get('cause',''),wait_evidence_text(nested)))
    if h.get('mechanism')=='thread_high_load' and h.get('evidence_kind') in (
            'observed_thread_running_without_work_calls','observed_thread_running_without_specific_cause'):
        return '已观测线程 Running %.3f ms'%(h['observed_work_ns']/1e6)
    f=h.get('function_detail') or {}
    if f:
        text='%s：%s，调用 %s 次'%(f['name'],function_work_text(f),f['calls'])
        return text+'；'+f['object_evidence'] if f.get('object_evidence') else text
    lock=h.get('wait_detail') or {}
    if lock:
        from .result_formatting import impact_text
        return '%s：影响时长 %s'%(lock.get('caller','锁竞争'),impact_text(lock,h))
    io=h.get('io_detail') or {}
    if io:
        from .result_formatting import impact_text,io_object_label
        return 'IO对象：%s；%s；影响时长 %s'%(io_object_label(io) or '未记录文件路径或 dev/ino',
            '%s次'%io['count'] if io.get('count') is not None else '次数未记录',impact_text(io,h))
    supply=h.get('supply_counterfactual') or {}
    if supply:
        return frame_supply_evidence(supply) or '供给 %.1f%%，影响时长 %.2f ms%s'%(
            supply.get('supply_ratio',0)*100,supply.get('impact_duration_ns',0)/1e6,sustained_low_evidence(supply))
    priority=h.get('priority_detail') or {}
    if priority:
        selected=next((priority[key] for key in ('target_priority','selected_priority','blocker_thread_priority')
            if priority.get(key) is not None),'未记录')
        return '优先级 %s，Runnable %.2f ms'%(selected,priority.get('runnable_ns',h.get('observed_ns',0))/1e6)
    from .result_formatting import impact_text
    measured=impact_text(h)
    if measured!='未量化':return '影响时长 '+measured
    candidate=h.get('candidate_impact_ns')
    if isinstance(candidate,(int,float)) and candidate>0:return '候选影响时长 %.2f ms'%(candidate/1e6)
    return h.get('reason') or '影响时长未量化'


def wait_impact_ns(h):
    sleep=h.get('sleep_detail') or {}
    if sleep:
        return min(int(sleep.get('contribution_ns') or sleep.get('blocking_contribution_ns') or h.get('observed_ns',0)),
                   wait_impact_ns(sleep.get('root_cause') or {}))
    if h.get('function_detail'):
        detail=h['function_detail']
        return int(detail.get('equivalent_exclusive_running_delta_ns',
                              detail.get('equivalent_exclusive_running_ns',detail['exclusive_running_ns'])))
    for key in ('wait_detail','io_detail','supply_counterfactual'):
        if h.get(key):return int(h[key].get('impact_duration_ns') or 0)
    return int(h.get('candidate_impact_ns') or 0)
