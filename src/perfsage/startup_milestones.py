"""Shared startup milestone semantics: submission is not presentation."""

RESPONSE_PROXIES={
    'startActivityInner_system_request_proxy',
    'startActivity_proxy',
    'first_application_startup_work_proxy',
    'launcher_swapBuffers',
    'desktop_presentation_not_observed',
}


def response_observed(row):
    evidence=row.get('milestone_evidence') or {}
    return (row.get('response_us') is not None and
            evidence.get('response') not in RESPONSE_PROXIES and
            evidence.get('start')!='application_lifecycle_start_not_input_up')


def phase_before_first_frame(row,ts):
    if not response_observed(row):return 'startup_work'
    return 'response' if ts<row['response_us'] else 'present'


def response_anchor(row):
    return row['response_us'] if response_observed(row) else row.get('response_anchor_us',row['start_us'])
