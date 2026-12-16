"""Format saved native verdicts; never investigate facts or promote candidates."""
import math

from ..analysis.model_candidates import is_llm_candidate


def _title(verdict):
    from ..analysis.results import _hypothesis_title,_native_display_title
    from ..analysis.mechanisms import mechanism_label
    from ..analysis.explanations import FUNCTION_RULES
    from ..analysis.public_mechanisms import baseline
    mechanism=verdict.get('mechanism') or verdict.get('root_cause_id')
    if _native_display_title(verdict):return _hypothesis_title(verdict)
    title=verdict.get('root_cause') or mechanism_label(mechanism)
    if title:return title
    for identity,label,*_ in FUNCTION_RULES:
        if identity==mechanism:return label
    for rule in baseline().get('mechanisms',[]):
        if rule['id']==mechanism:return rule['title']
    if mechanism=='gc_execution':return 'GC执行耗时'
    if mechanism=='gc_completion_wait':return 'GC完成等待'
    return _hypothesis_title(dict(verdict,mechanism=mechanism))


def _append_agent_investigation_details(existing,finding):
    """Display native-authored insufficient outcomes as investigation details."""
    if not existing:return existing
    notes=[]
    for verdict in finding.get('hypotheses') or []:
        if verdict.get('source')!='codrax_agent' or verdict.get('status')!='insufficient':continue
        note='codrax agent 调查记录（原因未确认）：'+'；'.join(filter(None,
            [_title(verdict),verdict.get('cause')]+list(verdict.get('evidence') or [])))
        if note not in notes:notes.append(note)
    if not notes:return existing
    first=dict(existing[0]);saved=first.get('evidence_details') or ''
    for note in notes:
        if note not in saved:saved+='\n'+note
    first['evidence_details']=saved.strip()
    return [first]+list(existing[1:])


def append_native_supplementary(existing,finding,*,stage='all'):
    """Append saved supported verdicts, preserving every existing display slot.

    Primary selection, causal decisions, impact measurement and population
    accounting remain with their existing owners. Canonical identity is the
    shared conclusion contract, used here only to avoid duplicate display rows.
    """
    from ..analysis.report_kernel import identify_conclusions
    from ..analysis.results import _hypothesis_title,function_load_evidence,wait_evidence_text
    output=list(existing)
    candidates=[row for index,row in enumerate(finding.get('hypotheses') or [])
                if (index>0 or row.get('supplementary')) and row.get('status')=='supported'
                and not is_llm_candidate(row)]
    pending=[]
    for verdict in candidates:
        mechanism=verdict.get('mechanism') or verdict.get('root_cause_id')
        work=mechanism=='function_load' and 'equivalent_exclusive_running_ns' in (verdict.get('function_detail') or {})
        # A merge may give the same verdict a more specific mechanism name.
        # Only submit each verdict once, even if its display identity changes.
        if stage!='all' and work!=(stage=='work'):continue
        if not mechanism or mechanism in ('unknown','excluded_by_constraint'):continue
        title=_title(verdict)
        if title in ('原因待确认','原因未明确'):continue
        evidence=verdict.get('evidence') or {}
        detail=evidence if isinstance(evidence,dict) else {}
        markers=verdict.get('trace_markers') or detail.get('markers') or []
        impact=verdict.get('impact_duration_ns',verdict.get('impact_ns'))
        measured=isinstance(impact,(int,float)) and not isinstance(impact,bool) and math.isfinite(impact) and impact>=0
        if verdict.get('source')=='codrax_agent':
            text='；'.join(filter(None,[verdict.get('cause')]+list(verdict.get('evidence') or [])))
        elif work and measured:
            text=function_load_evidence(verdict['function_detail'],impact,name=verdict.get('function'))
        else:text=wait_evidence_text(verdict) if _hypothesis_title(verdict)!='原因待确认' else ''
        if not text:text=verdict.get('reason') or title
        row=dict(root_cause=title,root_cause_id=mechanism,status='supported',
            source='codrax_agent' if verdict.get('source')=='codrax_agent' else 'native_frame_decision',supplementary=True,
            native_decision_id=verdict.get('id'),evidence=text,
            thread_id=verdict.get('thread_id',finding.get('thread_id')),
            trace_markers=markers,state_hypothesis=verdict,
            high_load_threads=[],priority_competitors=[])
        if work:
            from ..analysis.evidence_dedup import primary_function_evidence
            row.update(primary_function_evidence(finding,verdict))
        if measured:
            row['impact_duration_ns']=impact
            if verdict.get('source')=='codrax_agent':
                row['evidence']+='；影响时长 %.2f ms'%(impact/1e6)
            elif not work:
                row['evidence']+=('；估算影响 %.2f ms' if mechanism=='cpu_supply' else '；实测贡献 %.2f ms')%(impact/1e6)
        for field in ('signature_key','thread_role','root_cause_scope','function_detail',
                      'io_detail','wait_detail','network_detail','priority_detail','sleep_detail','scheduler_state',
                      'impact_threshold_ns','impact_ratio','impact_admission','supply_output_rule',
                      'supply_counterfactual','impact_group','impact_is_additive','impact_caliber','causal_qualifier'):
            if verdict.get(field) is not None:row[field]=verdict[field]
        pending.append(row)
    if pending:
        normalized=identify_conclusions(output+pending,finding)
        keys=[(row.get('root_cause_id'),row.get('root_cause_scope')) for row in normalized]
        seen=set(keys[:len(output)])
        for index,row in enumerate(pending,start=len(output)):
            identity=keys[index]
            if identity in seen:continue
            seen.add(identity)
            output.append(dict(row,rank=len(output)+1))
    if stage=='work':return output
    return _project_saved_lock_aliases(_append_agent_investigation_details(output,finding),finding)


def _project_saved_lock_aliases(existing,finding):
    """Consume native source-call decisions; never match intervals or infer locks."""
    plan=finding.get('lock_conclusion_projection') or {}
    if plan.get('schema')!='native-lock-conclusion-projection/1':return existing
    decisions={row['decision_id']:row for row in plan['decisions']}
    causes=finding.get('native_frame_explanations') or []
    def key(row):
        group=row.get('lock_group')
        return (tuple(group),row.get('thread_id')) if group else None
    target_keys={key(causes[index]) for row in decisions.values() for index in row['target_indices']}
    from ..analysis.results import _display_hypothesis, _native_display_title
    primary=_display_hypothesis(finding)
    if not primary.get('id'):
        primary=finding.get('primary_conclusion') or {}
    primary_id=primary.get('id') if primary.get('status')=='supported' else None
    output=[];emitted={}
    for row in existing:
        identity=row.get('native_decision_id') or (row.get('state_hypothesis') or {}).get('id')
        decision=decisions.get(identity)
        if decision is None:
            group=key(row)
            if group in target_keys:
                if group in emitted:continue
                emitted[group]=len(output)
            output.append(dict(row))
            continue
        if not output and primary_id and identity==primary_id:
            # Only an unambiguous, fully covered wait may borrow the native
            # group title. Keep the primary decision and its own measurement.
            aliases=list(row.get('lock_wait_aliases') or [])
            if decision not in aliases:aliases.append(decision)
            details=list(row.get('merged_explanations') or [])
            for index in decision['target_indices']:
                saved=causes[index];emitted[key(saved)]=len(output)
                detail=dict(saved,root_cause=_title(saved))
                if detail not in details:details.append(detail)
            projected=dict(row,lock_wait_aliases=aliases,merged_explanations=details)
            indices=decision['target_indices']
            if len(indices)==1 and decision.get('residual_intervals')==[]:
                if title:=_native_display_title(causes[indices[0]]):
                    projected['lock_display_title']=title
            output.append(projected)
            continue
        for index in decision['target_indices']:
            saved=causes[index];group=key(saved)
            if group in emitted:
                position=emitted[group];aliases=list(output[position].get('lock_wait_aliases') or [])
                if decision not in aliases:aliases.append(decision)
                output[position]=dict(output[position],lock_wait_aliases=aliases)
                continue
            emitted[group]=len(output)
            projected=dict(saved,root_cause=_title(saved),rank=row.get('rank',len(output)+1))
            projected['lock_wait_aliases']=[decision]
            output.append(projected)
        residual=decision.get('residual_verdict')
        if residual and residual.get('status')=='supported':
            from ..analysis.results import wait_evidence_text
            output.append(dict(row,root_cause=_title(residual),state_hypothesis=residual,
                native_decision_id=residual['id'],
                wait_detail=residual['wait_detail'],impact_duration_ns=residual['impact_duration_ns'],
                impact_admission=residual['impact_admission'],evidence=wait_evidence_text(residual)))
    return [dict(row,rank=index+1) for index,row in enumerate(output)]


def append_content_submission_summaries(existing,finding):
    """Publish native range summaries without recounting paths or judging display."""
    output=list(existing)
    from ..analysis.results import _native_display_title,_hypothesis_title
    for summary in finding.get('content_submission_summaries') or []:
        if summary.get('display_as_conclusion') is False:
            # Unverified submissions remain frame facts, not another cause's evidence.
            continue
        if _native_display_title(summary):summary=dict(summary,root_cause=_hypothesis_title(summary))
        output.append(dict(summary,rank=len(output)+1,high_load_threads=[],priority_competitors=[]))
    return output


def append_native_investigation_evidence(existing,finding):
    """Keep rejected native wait evidence in details, never promote a root."""
    output=list(existing)
    evidence=[row for row in finding.get('native_frame_explanation_evidence') or []
              if row.get('blocking_status') and isinstance(row.get('evidence'),str)]
    if not output or not evidence:return output
    def duration_ms(row,stem):
        for unit,scale in (('ns',1e6),('ms',1)):
            value=row.get(stem+'_'+unit)
            if isinstance(value,(int,float)) and not isinstance(value,bool):
                try:measured=float(value)/scale
                except OverflowError:continue
                if math.isfinite(measured) and measured>=0:return measured
        return None
    # Frame-level rejected evidence is not evidence for an unrelated root.
    # Keep it in the finding for inquiry; unresolved rows retain the explanation.
    if output[0].get('status')=='supported':return output
    primary=dict(output[0]);notes=[]
    for row in evidence:
        note='未准入根因的调查证据：'+row['evidence']
        if row.get('impact_admission')=='below_threshold':
            impact=duration_ms(row,'impact_duration');threshold=duration_ms(row,'impact_threshold')
            if impact is not None and threshold is not None:
                note+='；实测影响 %.2f ms，低于原生准入门槛 %.2f ms'%(impact,threshold)
            elif impact is not None:
                note+='；实测影响 %.2f ms；原生判定低于准入门槛（门槛值未保存）'%impact
            else:
                note+='；原生判定低于准入门槛（影响时长未保存）'
        notes.append(note)
    primary['evidence']='；'.join(filter(None,[primary.get('evidence')]+notes))
    primary['native_investigation_evidence']=evidence
    output[0]=primary
    return output
