"""Reuse published diagnosis and existing Trace overview views for the selected report frame."""
import asyncio
import tempfile
import time
from pathlib import Path
from threading import Event

import anyio

from .codrax_inquiry import _prepare, _export_trace, _public_trace_answer
from .contracts import WorkbenchError
from .frame_issue_replay import check_replay_access


async def query_frame(store, authorize, check_session, dispatch, job, selection, view, cache, deadline, *, call_name=''):
    """Only the report-locked turn owns this cache. Never keep the raw clip across calls."""
    identity = selection['observation_id']
    cancelled = Event()
    saved = view == 'diagnosis'
    try:
        if saved or identity not in cache:
            work = asyncio.create_task(dispatch.prepare(
                lambda: _prepare(store,authorize,job,selection['question'],[],None,cancelled.is_set,
                                 selected_frame=selection,diagnosis_only=saved),
                deadline,check_session,cancelled.is_set))
            try:
                prepared = await asyncio.wait_for(asyncio.shield(work),max(0,deadline-time.monotonic()))
            finally:
                if not work.done():
                    cancelled.set()
                    with anyio.CancelScope(shield=True):
                        await asyncio.gather(work,return_exceptions=True)
            if 'clarification' in prepared:
                return dict(status='insufficient',reason=prepared['clarification'])
            if saved:
                authorize(job['project_id'],'report.read')
                answer = prepared['published_diagnosis']
                if not answer:
                    return dict(status='unavailable',reason='该帧没有可复用的已发布诊断。')
                return dict(source='已发布单帧诊断',observation_id=identity,answer=_public_trace_answer(answer))
            root = store.root/'tmp'
            root.mkdir(exist_ok=True)
            prepared.update(measure_frame=True,views={})
            with tempfile.TemporaryDirectory(dir=root,prefix='frame-query-') as directory:
                await _export_trace(prepared,Path(directory)/'frame.ftrace',deadline,check_session,cancelled,
                                    prepare=dispatch.prepare)
            cache[identity] = selection['report_sha256'],prepared['source'],prepared['views']
        digest,source,views = cache[identity]
        if selection['report_sha256']!=digest:
            raise WorkbenchError('artifact_changed',409)
        check_replay_access(store,authorize,job,source,cancelled.is_set)
        if not views:
            return dict(status='insufficient',reason='原生查询未取得窗口证据，原因未知。')
        result = dict(source='Trace 原生快查',observation_id=identity,scheduler=views['scheduler'])
        if view!='scheduler':
            result['scope']='同名最内层调用的状态累计时间，包含在调度时间内，不能推断单次耗时。'
            if view=='context':
                result.update(window=views['window'],detail={k:views[k] for k in ('running','runnable','waiting')})
                if call_name:
                    key=call_name.casefold()
                    matches=[row for row in views['calls'] if key in row['name'].casefold()]
                    matches.sort(key=lambda row:(row['name'].casefold()!=key,-row['running_ns'],-row['runnable_ns'],row['name']))
                    result.update(matched_names=len(matches),calls=[
                        dict(name=_public_trace_answer(row['name'][:160],source),
                             **{k:row[k] for k in ('running_ns','runnable_ns','sleep_ns','blocked_ns')})
                        for row in matches[:5]])
                    result['scope']+=' 指定名称优先精确命中，最多返回五种调用，未命中只说明可见切片中未找到。'
            else:
                result['detail']=views[view]
        return result
    except (asyncio.TimeoutError,WorkbenchError) as error:
        if isinstance(error,WorkbenchError) and error.code!='codrax_timeout':
            raise
        return dict(status='timeout',reason='本轮查询超时，仅依据已取得的证据作答。')
