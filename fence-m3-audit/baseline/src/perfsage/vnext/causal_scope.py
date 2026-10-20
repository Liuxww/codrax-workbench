"""A presentation timestamp does not establish application-frame ownership."""


def application_association_complete(row):
    scope=row.get('scope') or {}
    if scope.get('detector')!='present_fence':return True
    proof=scope.get('application_frame_link') or {}
    return (proof.get('complete') is True and proof.get('method') in ('buffer_identity','platform_frame_identity')
            and proof.get('observation_id')==row.get('observation_id') and bool(proof.get('evidence_refs'))
            and proof.get('source_id')==row.get('source_id') and bool(proof.get('source_id')))
