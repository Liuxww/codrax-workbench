"""Keep model suggestions separate from deterministic root-cause evidence."""


def is_llm_candidate(row):
    return row.get('source') in ('llm','codrax') or row.get('mechanism')=='llm_candidate'


def llm_candidates(finding):
    """Normalize and deduplicate suggestions, including the old prepended form.

    Citation validity only identifies supplied facts, never causal proof. Do not
    carry model-provided supported status or impact numbers into this projection.
    """
    items=list(finding.get('llm_candidates') or [])
    items.extend(finding.get('model_candidates') or [])
    if finding.get('llm_resolution'):items.append(finding['llm_resolution'])
    items.extend(row for key in ('hypotheses','validation_hypotheses')
                 for row in finding.get(key) or [] if is_llm_candidate(row))
    output=[];seen=set()
    for row in items:
        conclusion=str(row.get('conclusion') or row.get('summary') or row.get('cause') or '').strip()
        if not conclusion:continue
        ids=sorted({value for value in row.get('evidence_ids') or [] if isinstance(value,str)})
        key=(conclusion,tuple(ids))
        if key in seen:continue
        seen.add(key)
        output.append(dict(conclusion=conclusion,status='candidate',evidence_status='candidate',
                           source=row.get('source') or 'llm',evidence_ids=ids,
                           reason=str(row.get('reason') or ('；'.join(str(value) for value in row.get('evidence') or []))),
                           endpoint_id=row.get('endpoint_id')))
    return output


def separate_llm_candidates(finding):
    """Return a shallow projection; never copy Trace facts or mutate input lists."""
    candidates=llm_candidates(finding)
    result=dict(finding)
    for key in ('hypotheses','validation_hypotheses'):
        if any(is_llm_candidate(row) for row in finding.get(key) or []):
            result[key]=[row for row in finding[key] if not is_llm_candidate(row)]
    if candidates:result['llm_candidates']=candidates
    return result
