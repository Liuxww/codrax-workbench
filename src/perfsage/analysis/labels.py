"""Single mechanism-to-conclusion mapping, with legacy display normalization."""
from .network import LABELS as NETWORK_LABELS

MECHANISM_LABELS={'cpu_supply':'供给不足','priority_insufficiency':'优先级不足',
                  'priority_inversion':'优先级反转','cpu_scheduling_delay':'CPU调度延迟'}
MECHANISM_LABELS.update(NETWORK_LABELS)


def mechanism_label(hypothesis, *, normalize_thread, normalize_caller=None):
    mechanism=hypothesis.get('mechanism')
    if mechanism in MECHANISM_LABELS:return MECHANISM_LABELS[mechanism]
    if mechanism=='function_load':
        detail=hypothesis.get('function_detail') or {}
        return str(hypothesis.get('function') or detail.get('name') or '线程')+'高负载'
    if mechanism=='thread_high_load' and hypothesis.get('evidence_kind') in (
            'observed_thread_running_without_work_calls','observed_thread_running_without_specific_cause'):
        return hypothesis.get('title') or '线程高负载'
    if mechanism=='lock_contention':
        caller=(hypothesis.get('wait_detail') or {}).get('caller')
        caller=normalize_caller(caller) if normalize_caller is not None else caller
        return str(caller or '线程')+'锁竞争'
    if mechanism=='io_blocking':
        detail=hypothesis.get('io_detail') or {}
        thread=normalize_thread(detail.get('thread_name')) or ('线程%s' % detail.get('thread_id')
            if detail.get('thread_id') is not None else '线程')
        return thread+('' if thread.startswith('线程') or thread.endswith('线程') else '线程')+'IO阻塞'
    return '原因待确认'
