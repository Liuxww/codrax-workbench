"""Present an explicitly published native frame-local observation, not audit rules."""


def running_observation_text(conclusion):
    text = '帧内实测 Running %.2f ms；此为执行占用观测，不表示相对基线新增耗时。' % (
        conclusion['observed_work_ns'] / 1e6)
    if conclusion.get('evidence_kind') == 'observed_running_with_insufficient_function_coverage':
        text += ' 函数覆盖 %.2f%%，未解释 %.2f ms；具体执行内容待定位。' % (
            conclusion['coverage_ratio'] * 100, conclusion['unexplained_running_ns'] / 1e6)
    return text


def frame_local_observation(finding):
    """Validate persisted identity/authorization and format the native result.

    No threshold, cause selection, scheduler inference or validation promotion
    belongs here. Original hypotheses and statistical inputs remain untouched.
    """
    saved = finding.get('frame_local_conclusion')
    if not isinstance(saved, dict):
        return None
    if (saved.get('schema') != 'native-frame-local-conclusion/1' or
            saved.get('domain') != 'frame_local_absolute' or
            saved.get('eligible') is not True or saved.get('status') != 'supported' or
            saved.get('closed_scope') is not True or saved.get('constraints_applied') is not True or
            saved.get('causal_claim') is not False):
        return None
    for key in ('source_id', 'observation_id', 'thread_id', 'start_ns', 'end_ns'):
        if saved.get(key) is None or saved.get(key) != finding.get(key):
            return None
    if not saved.get('source_id') or not saved.get('observation_id'):
        return None
    conclusion = saved.get('conclusion')
    if not isinstance(conclusion, dict) or conclusion.get('status') != 'supported' or not conclusion.get('title'):
        return None
    amount = conclusion.get('observed_work_ns')
    if not isinstance(amount, (int, float)):
        return None
    result = dict(root_cause=conclusion['title'], root_cause_id=conclusion.get('root_cause_id'),
        status='supported', domain='frame_local_absolute', causal_claim=False,
        evidence=running_observation_text(conclusion),
        observed_work_ns=amount, impact_duration_ns=None, rank=1,
        evidence_kind=conclusion.get('evidence_kind'), function=conclusion.get('function'),
        source_id=saved['source_id'], observation_id=saved['observation_id'],
        thread_id=saved['thread_id'], start_ns=saved['start_ns'], end_ns=saved['end_ns'])
    detail = conclusion.get('function_detail') or {}
    if 'equivalent_exclusive_running_ns' in detail:
        from ..analysis.results import function_work_text
        result['function_detail'] = detail
        result['evidence'] = '帧内' + function_work_text(detail) + '。该时长只描述本帧，不能据此判断相对基线的增量。'
    if conclusion.get('evidence_kind') == 'observed_running_with_insufficient_function_coverage':
        for key in ('covered_running_ns', 'unexplained_running_ns', 'coverage_ratio'):
            result[key] = conclusion[key]
        if conclusion.get('accounting') == 'independent_thread_time':
            result['accounting'] = conclusion['accounting']
            result['participants'] = conclusion['participants']
            result['evidence'] += ' 主线程与渲染线程按区间分别计量；累计 CPU 工作量不等于帧墙钟耗时。'
    return result
