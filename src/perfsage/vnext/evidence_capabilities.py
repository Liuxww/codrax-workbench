"""Observed source capabilities, separate from causal judgment and device validation."""
VERSION='evidence-capabilities/1'
FAMILIES=(
    ('scheduler','states','thread_state_intervals'),
    ('wakeup','wakes','wakeup_relationship'),
    ('blocked_reason','blocked_reasons','kernel_blocked_reason'),
    ('frequency','cpu_frequencies','frequency_points'),
    ('frequency_limit','cpu_frequency_limits','explicit_cpu_limit_points'),
    ('function','functions','function_intervals'),
)


def source_capabilities(source,raw=None):
    """A missing event means unobserved, not zero cost or unsupported format.

    Endpoint Binder pairs support delivery timing only. A complete service
    lifecycle needs additional request/reply identity and critical-path proof.
    Probe consumers must never interpret this inventory as a root conclusion.
    """
    readable=raw is not None and source.get('status')=='observed'
    raw=raw or {}
    partial=bool(raw.get('quality_issue_count'))
    counts={family:sum(len(rows) for rows in (raw.get(key) or {}).values())
            for family,key,_ in FAMILIES}
    counts['binder_endpoint']=len(raw.get('binder_events') or [])
    counts['binder_delivery']=len((raw.get('binder_pairs') or {}).get('pairs') or [])
    definitions=[(family,semantics) for family,_,semantics in FAMILIES]+[
        ('binder_endpoint','transaction_endpoint_only'),('binder_delivery','delivery_only_not_service_owner')]
    rows=[]
    for family,semantics in definitions:
        count=counts[family] if readable else None
        status='partial' if count and partial else 'observed' if count else 'unobserved' if readable else 'unavailable'
        rows.append(dict(family=family,event_count=count,evidence_status=status,
            missing_reason=None if count else 'events_not_observed' if readable else source.get('error') or source.get('status','unavailable'),
            semantics=semantics,judgment_status='requires_scoped_evidence',device_validation='not_verified'))
    return dict(schema=VERSION,source_id=source.get('source_id'),format=source.get('format'),
        adapter_version=raw.get('extractor_backend') or 'unknown',
        clock_domain='trace-local',unit='ns',start_ns=raw.get('first_ns'),end_ns=raw.get('last_ns'),
        read_status='partial' if readable and partial else 'read' if readable else source.get('status','unavailable'),
        families=rows)
