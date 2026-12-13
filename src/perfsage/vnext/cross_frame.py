"""Shared input or saved-result helpers; native units own analysis decisions."""

from .anomaly import normalize_name

from ..analysis.rules import normalize_caller_symbol, normalize_thread_name

from ..analysis.model_candidates import is_llm_candidate

def _nested(hypothesis):
    if hypothesis.get('mechanism')!='sleep_dependency':return hypothesis
    return (hypothesis.get('sleep_detail') or {}).get('root_cause') or {}


def _signature(hypothesis):
    """Return the identity of a concrete cause, or None for a shallow clue."""
    mechanism=hypothesis.get('mechanism')
    if hypothesis.get('status')!='supported' or is_llm_candidate(hypothesis):return None
    if mechanism=='sleep_dependency':
        detail=hypothesis.get('sleep_detail') or {};root=detail.get('root_cause') or {}
        nested=_signature(root)
        if not nested:return None
        return (mechanism,normalize_name(detail.get('blocked_function') or ''),
                normalize_thread_name(detail.get('blocker_thread_name')) or '',nested)
    if mechanism=='function_load':
        detail=hypothesis.get('function_detail') or {}
        name=normalize_name(hypothesis.get('function') or detail.get('name') or '')
        return (mechanism,name) if name else None
    if mechanism=='lock_contention':
        caller=normalize_caller_symbol((hypothesis.get('wait_detail') or {}).get('caller'))
        return (mechanism,caller) if caller else None
    if mechanism=='io_blocking':
        detail=hypothesis.get('io_detail') or {}
        thread=normalize_thread_name(detail.get('thread_name')) or ''
        file_name=str(detail.get('file') or '')
        return (mechanism,thread,file_name) if thread or file_name else None
    if mechanism in ('cpu_supply','priority_insufficiency'):return (mechanism,)
    return None


def _title(hypothesis):
    mechanism=hypothesis.get('mechanism')
    if mechanism=='sleep_dependency':
        detail=hypothesis.get('sleep_detail') or {};root=detail.get('root_cause') or {}
        return '%s被%s阻塞，%s' % (
            str(detail.get('blocked_function') or '') or '主线程函数',
            normalize_thread_name(detail.get('blocker_thread_name')) or '未知线程',_title(root))
    if mechanism=='function_load':
        detail=hypothesis.get('function_detail') or {}
        return '%s高负载' % (str(hypothesis.get('function') or detail.get('name') or '') or '线程')
    if mechanism=='lock_contention':
        return '%s锁竞争' % (normalize_caller_symbol((hypothesis.get('wait_detail') or {}).get('caller')) or '线程')
    if mechanism=='io_blocking':
        detail=hypothesis.get('io_detail') or {}
        thread=normalize_thread_name(detail.get('thread_name')) or (
            '线程%s' % detail.get('thread_id') if detail.get('thread_id') is not None else '线程')
        return thread+('' if thread.startswith('线程') or thread.endswith('线程') else '线程')+'IO阻塞'
    if mechanism=='priority_insufficiency':return '优先级不足'
    if mechanism=='cpu_supply':return '供给不足'
    return '原因待确认'


def _impact_ns(hypothesis):
    root=_nested(hypothesis);mechanism=root.get('mechanism')
    if mechanism=='function_load':
        detail=root.get('function_detail') or {}
        return int(detail.get('equivalent_exclusive_running_ns',detail.get('exclusive_running_ns') or root.get('observed_ns') or 0))
    if mechanism=='lock_contention':
        return int(((root.get('wait_detail') or {}).get('impact_duration_ns')) or root.get('observed_ns') or 0)
    if mechanism=='io_blocking':
        return int(((root.get('io_detail') or {}).get('impact_duration_ns')) or root.get('observed_ns') or 0)
    if mechanism=='cpu_supply':
        return int(((root.get('supply_counterfactual') or {}).get('impact_duration_ns')) or 0)
    return int(root.get('observed_ns') or 0)


def hypothesis_signature(hypothesis):return _signature(hypothesis)


def hypothesis_title(hypothesis):return _title(hypothesis)


def hypothesis_impact_ns(hypothesis):return _impact_ns(hypothesis)
