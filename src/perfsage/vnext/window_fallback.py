"""Bounded, evidence-grounded fallback for externally observed Trace windows."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Empty, Queue
from urllib.request import Request, urlopen
import json
import logging
import os

from .codrax_runner import _execute as execute_codrax, validate_config as validate_codrax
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
    value=value or {}
    if not isinstance(value,dict):raise ValueError('window_llm must be an object')
    output=dict(value);output.setdefault('enabled',False);output.setdefault('endpoints',[])
    output.setdefault('max_tasks_per_run',32);output.setdefault('timeout_seconds',60)
    if not output['enabled']:return output
    if isinstance(output['max_tasks_per_run'],bool) or not isinstance(output['max_tasks_per_run'],int) or \
            output['max_tasks_per_run']<0:
        raise ValueError('window_llm.max_tasks_per_run must be a nonnegative integer')
    if isinstance(output['timeout_seconds'],bool) or not isinstance(output['timeout_seconds'],(int,float)) or \
            output['timeout_seconds']<=0:
        raise ValueError('window_llm.timeout_seconds must be positive')
    if not isinstance(output['endpoints'],list) or not output['endpoints']:
        raise ValueError('window_llm.endpoints requires at least one API')
    seen=set()
    for endpoint in output['endpoints']:
        if not isinstance(endpoint,dict) or not all(endpoint.get(key) for key in ('id','url','model','api_key_env')):
            raise ValueError('window_llm endpoint requires id, url, model and api_key_env')
        if endpoint['id'] in seen:raise ValueError('window_llm endpoint ids must be unique')
        seen.add(endpoint['id'])
        if not str(endpoint['url']).startswith('https://'):
            raise ValueError('window_llm endpoint must use https')
        if not os.environ.get(endpoint['api_key_env']):
            raise ValueError('window_llm API key environment variable is missing: '+endpoint['api_key_env'])
    return output


def _ask_llm(endpoint,row,timeout):
    facts=_facts(row)
    if not facts:return None
    allowed={item['id'] for item in facts}
    prompt={'window_ms':[row['window']['start_ms'],row['window']['end_ms']],
        'question':'What concrete thread, function, lock, IO file, or supply issue delayed this observed interval? '
                   'A swapBuffers marker proves submission only, not actual display. '
                   'Do not infer causality from absence of markers alone. '
                   'If facts cannot establish a concrete cause, return status unresolved.',
        'facts':facts,'response_schema':{'status':'explained|unresolved',
            'cause':'short concrete cause or empty','evidence_ids':['fact id'],
            'reason':'one short sentence grounded in the cited facts'}}
    body=json.dumps({'model':endpoint['model'],'messages':[
        {'role':'system','content':'Analyze only provided Trace facts. Respond with one JSON object. '
         'Never invent a thread, function, file, lock or duration. No markdown.'},
        {'role':'user','content':json.dumps(prompt,ensure_ascii=False)}]},ensure_ascii=False).encode('utf-8')
    request=Request(endpoint['url'],data=body,headers={'Content-Type':'application/json',
        'Authorization':'Bearer '+os.environ[endpoint['api_key_env']]},method='POST')
    with urlopen(request,timeout=float(endpoint.get('timeout_seconds') or timeout)) as response:
        reply=json.load(response)
    content=reply['choices'][0]['message']['content']
    if isinstance(content,list):content=''.join(part.get('text','') for part in content if isinstance(part,dict))
    value=json.loads(content)
    ids=value.get('evidence_ids') or []
    cause=str(value.get('cause') or '').strip()
    if value.get('status')!='explained' or not cause or not isinstance(ids,list) or not ids or \
            any(item not in allowed for item in ids) or len(cause)>120:
        return None
    # At least one actual frame/scheduler/function fact must support a cause;
    # a no-submit interval alone cannot establish why a display fence was late.
    if not any(item.startswith(('scheduler_','function_','gap_cause_','gap_scheduler_','gap_function_'))
               for item in ids):
        return None
    return dict(conclusion=cause,evidence_status='candidate',source='llm',
        evidence_ids=ids,reason=str(value.get('reason') or '')[:320],endpoint_id=endpoint['id'])


def _parallel_jobs(rows,endpoints,limit,run_one,label):
    selected=rows[:max(0,int(limit))]
    queue=Queue()
    for row in selected:queue.put(row)
    output={}
    def worker(endpoint):
        local=[]
        while True:
            try:row=queue.get_nowait()
            except Empty:break
            try:local.append((row['window']['row'],run_one(endpoint,row)))
            except Exception as exc:
                LOG.warning('stage=%s row=%s endpoint=%s status=failed error=%s',
                    label,row['window']['row'],endpoint['id'],type(exc).__name__)
                local.append((row['window']['row'],None))
            finally:queue.task_done()
        return local
    with ThreadPoolExecutor(max_workers=len(endpoints)) as pool:
        for batch in pool.map(worker,endpoints):output.update(batch)
    return output


def _codrax_request(row,trace_path):
    frame=(row.get('frame_decision') or {}).get('representative')
    if not frame:return None
    start=int(frame['start_ns']);end=int(frame['end_ns'])
    if end<=start:return None
    return dict(observation_id='window-%s' % row['window']['row'],
        trace=dict(path=str(trace_path)),frame=dict(thread_id=int(frame['thread_id']),
            start_time_us=start//1000,end_time_us=max(start//1000+1,(end+999)//1000)),
        metric=dict(kind='jank'),scope=dict(detector='external_fence_window'),
        preliminary=dict(status='unresolved',mechanism=None,reason='observed fence gap'))


def apply_fallbacks(rows,config,workspace):
    """First LLM, then Codrax, only for still-unexplained fence windows."""
    unresolved=[row for row in rows if row.get('status')=='analyzed' and
        not row.get('findings') and row.get('frame_decision')]
    try:llm=_llm_config(config.get('window_llm'))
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
            if not row.get('fallback'):row['conclusion']='原因未明确'
        return
    pending=[row for row in unresolved if not row.get('fallback')]
    if not pending:return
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
        if not row.get('fallback'):row['conclusion']='原因未明确'
