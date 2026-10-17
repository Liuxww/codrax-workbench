"""Validate operator-supplied present-signal input mappings."""
import re

FIELD_EVENT_KINDS={
    'sched_switch','sched_wakeup','sched_wakeup_new','sched_waking','cpu_frequency','cpu_frequency_limits','cpu_idle',
    'sched_pi_setprio','sched_process_fork','task_newtask','sched_process_exit','sched_process_free',
    'sched_blocked_reason','binder_transaction','binder_transaction_received',
    'block_rq_issue','block_rq_insert','block_rq_complete',
    'mm_filemap_add_to_page_cache',
    'irq_handler_entry','irq_handler_exit','softirq_entry','softirq_exit','ipi_entry','ipi_exit',
}


FIELD_NAME=re.compile(r'^[A-Za-z_]\w*$')


def validate_present_fence_adapter(value):
    """Validate an explicit platform mapping for actual present signals.

    Event names are deliberately opt-in. A name containing ``fence`` is not
    evidence that the event is a display-present signal, so the generic trace
    reader never guesses one.
    """
    if value is None:
        value={}
    if not isinstance(value,dict):
        raise TraceExtractionError('present_fence_adapter must be an object')
    output=dict(value)
    output.setdefault('event_names',[])
    output.setdefault('display_field','display_id')
    output.setdefault('layer_field','layer_id')
    output.setdefault('sequence_field','active_sequence')
    output.setdefault('slot_field','slot_index')
    output.setdefault('refresh_hz_field','refresh_hz')
    output.setdefault('virtual_field','virtual_display')
    output.setdefault('assume_continuous',False)
    names=output['event_names']
    if not isinstance(names,list) or any(not isinstance(name,str) or not name.strip() for name in names):
        raise TraceExtractionError('present_fence_adapter.event_names must be a string array')
    names=list(dict.fromkeys(name.strip() for name in names))
    conflicts=sorted(set(names)&FIELD_EVENT_KINDS)
    if conflicts:
        raise TraceExtractionError('present_fence_adapter event conflicts with built-in event: '+','.join(conflicts))
    output['event_names']=names
    for key in ('display_field','layer_field','sequence_field','slot_field','refresh_hz_field','virtual_field'):
        field=output.get(key)
        if field is not None and (not isinstance(field,str) or not FIELD_NAME.match(field)):
            raise TraceExtractionError('present_fence_adapter.%s must be a field name or null' % key)
    if not isinstance(output['assume_continuous'],bool):
        raise TraceExtractionError('present_fence_adapter.assume_continuous must be boolean')
    return output


class TraceExtractionError(ValueError):
    pass

