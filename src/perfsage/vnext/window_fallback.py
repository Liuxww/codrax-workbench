"""Bounded, evidence-grounded fallback for externally observed Trace windows."""
from pathlib import Path
import json
import logging

from .codrax_runner import _execute as execute_codrax, validate_config as validate_codrax
from .llm_runner import ask as ask_llm, validate_config as validate_llm, run_queue
from .trace_converter import convert as convert_trace, validate_config as validate_conversion


LOG=logging.getLogger('perfsage.vnext.windows')


def _facts(row):
    """Only facts already extracted from Trace; never send the raw Trace to an API."""
    facts=[]
    decision=row.get('frame_decision') or {}
    frame=decision.get('representative') or {}
    if frame:
        facts.append(dict(id='frame',text='%s TID %s %.3f ms' % (frame.get('name'),
            frame.get('thread_id'),(frame['end_ns']-frame['start_ns'])/1e6)))
    submission=row.get('renderthread_submission') or {}
    if submission.get('attribution')=='same_process':
        facts.append(dict(id='renderthread',text='same process RenderThread TIDs %s; '
            'swapBuffers in window %d' % (submission.get('thread_ids'),
                len(submission.get('markers') or []))))
    gap=(row.get('submission_gap_analysis') or {}).get('gap')
    if gap:
        facts.append(dict(id='submit_gap',text='no observed swapBuffers %.3f ms; '
            'Trace time %.3f..%.3f ms' % (gap['duration_ns']/1e6,
                gap['start_ns']/1e6,gap['end_ns']/1e6)))
    for index,observation in enumerate((row.get('submission_gap_analysis') or {}).get('observations') or []):
        if observation.get('states_ms'):
            facts.append(dict(id='gap_scheduler_%d' % index,text='TID %s %s states_ms %s' % (
                observation['thread_id'],observation.get('thread_name'),
                json.dumps(observation['states_ms'],ensure_ascii=False))))
        for position,name in enumerate(observation.get('functions') or []):
            if name:facts.append(dict(id='gap_function_%d_%d' % (index,position),
                text='TID %s function %s' % (observation['thread_id'],name)))
    for index,detail in enumerate(row.get('details') or []):
        states=detail.get('states_ms') or {}
        if states:
            facts.append(dict(id='scheduler_%d' % index,text='TID %s states_ms %s' % (
                detail['frame'].get('thread_id'),json.dumps(states,ensure_ascii=False))))
        functions=(detail.get('result') or {}).get('functions') or []
        for position,function in enumerate(functions[:8]):
            name=str(function.get('name') or function.get('function_name') or '').strip()
            if name:
                facts.append(dict(id='function_%d_%d' % (index,position),
                    text='TID %s function %s' % (detail['frame'].get('thread_id'),name[:160])))
    for index,detail in enumerate((row.get('submission_gap_analysis') or {}).get('details') or []):
        facts.append(dict(id='gap_cause_%d' % index,text='%s TID %s: %s, impact %.3f ms' % (
            detail.get('thread_name'),detail['thread_id'],detail['conclusion'],detail['impact_ms'])))
    return facts


def _llm_config(value):
    return validate_llm(value)


def _ask_llm(endpoint,row,timeout):
    facts=_facts(row)
    kind=row.get('analysis_kind') or 'fence-gap'
    question=('Identify a concrete cause of the startup delay from these Trace facts.' if kind=='startup'
        else 'Identify a concrete cause of this observed fence interval. '
             'swapBuffers proves submission, not presentation. An absent marker alone is not a cause.')
    answer=ask_llm(endpoint,dict(kind=kind,window_ms=[row['window']['start_ms'],
        row['window']['end_ms']],question=question),
        facts,timeout)
    if not answer:return None
    # At least one actual frame/scheduler/function fact must support a cause;
    # a no-submit interval alone cannot establish why a display fence was late.
    if not any(item.startswith(('scheduler_','function_','gap_cause_','gap_scheduler_','gap_function_'))
               for item in answer['evidence_ids']):
        return None
    return answer


def _parallel_jobs(rows,endpoints,limit,run_one,label):
    return run_queue(rows,endpoints,limit,lambda row:row['window']['row'],run_one,label)


def _codrax_request(row,trace_path):
    frame=(row.get('frame_decision') or {}).get('representative')
    if not frame:return None
    interval=(row.get('frame_decision') or {}).get('analysis_interval') or frame
    start=int(interval['start_ns']);end=int(interval['end_ns'])
    if end<=start:return None
    return dict(observation_id='window-%s' % row['window']['row'],
        trace=dict(path=str(trace_path)),frame=dict(thread_id=int(frame['thread_id']),
            start_time_us=start//1000,end_time_us=max(start//1000+1,(end+999)//1000)),
        metric=dict(kind='jank'),scope=dict(detector='external_fence_window'),
        preliminary=dict(status='unresolved',mechanism=None,reason='observed fence gap'))


def apply_fallbacks(rows,config,workspace,kind='fence-gap'):
    """Use one LLM pool for unresolved windows; Codrax remains frame-only."""
    unresolved=[row for row in rows if row.get('status')=='analyzed' and
        not (kind=='fence-gap' and 'reverse_chains' in (row.get('frame_decision') or {})) and
        not (kind=='fence-gap' and row.get('conclusion')=='未找到应用帧') and
        not (kind=='fence-gap' and (row.get('frame_decision') or {}).get('kind') in ('short_frames','fence_frame')) and
        not row.get('findings') and (row.get('frame_decision') or kind=='startup') and
        not (row.get('draw_sequence') or {}).get('count') and
        not (row.get('submission_sequence') or {}).get('count') and
        not (kind=='fence-gap' and (row.get('renderthread_submission') or {}).get('attribution')=='same_process'
             and (row.get('frame_decision') or {}).get('kind')!='long_frame'
             and (row.get('renderthread_submission') or {}).get('thread_ids')
             and not (row.get('renderthread_submission') or {}).get('markers') and not (
                 (row.get('renderthread_submission') or {}).get('association')=='frame_vsync_id' and
                 not (row.get('renderthread_submission') or {}).get('frame_id_link_available') and
                 (row.get('renderthread_submission') or {}).get('window_markers')))]
    def unresolved_label(row):
        if row.get('interval_work'):return row['interval_work'][0]['root_cause']
        experience=row.get('experience_impact') or {}
        if kind=='fence-gap' and experience.get('code')=='click_first_frame':
            return experience['conclusion']
        if kind=='fence-gap' and (row.get('frame_decision') or {}).get('kind')=='long_frame':
            return '长帧原因待确认'
        if kind=='fence-gap' and (row.get('draw_sequence') or {}).get('count'):
            return '应用未绘制'
        sequence=row.get('submission_sequence') or {}
        if kind=='fence-gap' and sequence.get('count'):
            return '前序帧未送显'
        if kind=='fence-gap' and (row.get('frame_decision') or {}).get('submission_classification')=='application_not_submitted':
            return '应用未送显'
        submission=row.get('renderthread_submission') or {}
        if (submission.get('association')=='frame_vsync_id' and
                not submission.get('frame_id_link_available') and submission.get('window_markers')):
            return '候选帧提交状态待确认（RenderThread缺少帧号）'
        if (kind=='fence-gap' and submission.get('attribution')=='same_process' and
                submission.get('thread_ids') and not submission.get('markers')):
            return '应用未送显'
        # Submission facts alone do not establish the cause of a fence gap.
        # Keep them in the evidence even for results produced by older builds.
        return '原因未明确'
    for row in rows:
        if kind=='fence-gap' and 'reverse_chains' not in (row.get('frame_decision') or {}) and (row.get('frame_decision') or {}).get('kind') in ('short_frames','fence_frame'):
            row['conclusion']=unresolved_label(row)
            row.pop('fallback',None)
    for row in unresolved:row['analysis_kind']=kind
    try:llm=_llm_config(config.get('llm') or config.get('window_llm'))
    except ValueError as exc:
        LOG.warning('stage=window_llm status=disabled reason=%s',exc)
        llm=dict(enabled=False)
    if llm['enabled'] and unresolved:
        answers=_parallel_jobs(unresolved,llm['endpoints'],llm['max_tasks_per_run'],
            lambda endpoint,row:_ask_llm(endpoint,row,llm['timeout_seconds']),'window_llm')
        for row in unresolved:
            answer=answers.get(row['window']['row'])
            if answer:
                row['fallback']=answer;row['conclusion']=answer['conclusion']
    try:codrax=validate_codrax(config.get('codrax'))
    except ValueError as exc:
        LOG.warning('stage=window_codrax status=disabled reason=%s',exc)
        codrax=dict(enabled=False)
    if not codrax['enabled']:
        for row in unresolved:
            if not row.get('fallback'):row['conclusion']=unresolved_label(row)
        return
    pending=[row for row in unresolved if (row.get('fallback') or {}).get('evidence_status')!='supported' and
        (row.get('frame_decision') or {}).get('representative')]
    if not pending:
        for row in unresolved:
            if not row.get('fallback'):row['conclusion']=unresolved_label(row)
        return
    text_cache={}
    def run_codrax(endpoint,row):
        source=Path(row['window']['local_trace']).resolve()
        trace_path=source
        if source.suffix.lower() not in ('.ftrace','.systrace','.txt','.trace'):
            converter=validate_conversion(codrax.get('text_conversion'))
            if not converter.get('enabled'):
                LOG.warning('stage=window_codrax row=%s status=skipped reason=binary_trace_requires_text_conversion',
                    row['window']['row'])
                return None
            # The converter has its own content-addressed on-disk cache. The
            # actual source digest is computed once per Trace, even with many
            # unresolved windows and concurrent Codrax executables.
            import hashlib
            from threading import Lock
            with conversion_lock:
                cached=text_cache.get(str(source))
                if cached is None:
                    hasher=hashlib.sha256()
                    with source.open('rb') as stream:
                        for chunk in iter(lambda:stream.read(1024*1024),b''):
                            hasher.update(chunk)
                    digest=hasher.hexdigest()
                    conversion=dict(converter,extensions=[source.suffix.lower()])
                    cached=convert_trace(source,digest,conversion,
                        Path(workspace)/'codrax-text-traces',
                        int(config['budgets']['max_trace_bytes']))['path']
                    text_cache[str(source)]=cached
            trace_path=Path(cached)
        request=_codrax_request(row,trace_path)
        if request is None:return None
        value=execute_codrax(endpoint,Path(workspace)/'codrax-window',request,
            float(codrax['timeout_seconds']))
        result=value['result']
        supported=next((item for item in result.get('conclusions') or []
            if item.get('causal_qualifier')=='proven'),None)
        if supported is None:return None
        return dict(conclusion=supported.get('summary') or supported['cause'],
            evidence_status='supported',source='codrax',endpoint_id=endpoint['id'],
            reason='；'.join(supported['evidence']),impact_ms=supported['impact_ms'])
    from threading import Lock
    conversion_lock=Lock()
    answers=_parallel_jobs(pending,codrax['executables'],codrax['max_tasks_per_run'],
        run_codrax,'window_codrax')
    for row in pending:
        answer=answers.get(row['window']['row'])
        if answer:
            row['fallback']=answer;row['conclusion']=answer['conclusion']
    for row in unresolved:
        if not row.get('fallback'):row['conclusion']=unresolved_label(row)
