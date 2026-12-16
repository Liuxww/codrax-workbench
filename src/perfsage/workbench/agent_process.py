"""Per-turn Agent process; only authorized tool RPC crosses the workbench boundary."""
import asyncio
import json
import logging
import multiprocessing
import os
import time
import tempfile
from pathlib import Path

from .contracts import WorkbenchError
from .agent_limits import TOOL_CALL_LIMIT, TURN_SECONDS
from .agent_tool_calls import validate_tool_calls

# Allow stdio MCPs to inspect Trace sources beyond the former 1 GiB ceiling.
# Linux: per-process virtual address space, inherited by children; Windows: Job total.
MEMORY_BYTES = 8 * 1024 * 1024 * 1024
CPU_SECONDS = 30
WALL_SECONDS = TURN_SECONDS
PACKET_BYTES = 256 * 1024


def _send(connection, value):
    data = json.dumps(value, ensure_ascii=False).encode('utf-8')
    if len(data) > PACKET_BYTES:
        raise WorkbenchError('agent_budget_exceeded', 429)
    connection.send_bytes(data)


def _receive(connection):
    data=connection.recv_bytes(PACKET_BYTES)
    try:return json.loads(data)
    except json.JSONDecodeError as error:
        logging.getLogger(__name__).error('agent_packet_invalid pid=%s bytes=%s offset=%s reason=%s',
                                         os.getpid(),len(data),error.pos,error.msg)
        raise


async def _receive_async(connection):
    """Cancel readiness waiting without leaving an executor reading this pipe.

    Cancelling to_thread(recv_bytes) does not cancel the OS read: it can still
    consume a later RPC packet. Only start the bounded receive when ready.
    """
    while not connection.poll():
        await asyncio.sleep(.01)
    return _receive(connection)


def _limit_worker():
    import psutil
    process = psutil.Process()
    # Keep the CPU bound without lowering priority: under batch saturation a
    # BELOW_NORMAL worker can starve even during imports and kernel file reads.
    process.cpu_affinity(process.cpu_affinity()[-1:])
    if os.name == 'nt':
        process.nice(psutil.NORMAL_PRIORITY_CLASS)
    else:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
        resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _worker(connection):
    """No Store, request, session cookie or task executor is passed to this process."""
    try:
        # Parent assigns the Windows Job before opening this gate.
        _send(connection, {'type': 'spawned', 'pid': os.getpid()})
        if _receive(connection) != {'gate': 'start'}:
            return
        _limit_worker()
        _send(connection, {'type': 'ready'})
        value = _receive(connection)
        if value.get('temporary_root'):
            for name in ('TMPDIR','TMP','TEMP'):os.environ[name]=value['temporary_root']
            tempfile.tempdir=None
        async def run():
            if os.name != 'nt':
                import signal
                asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, asyncio.current_task().cancel)
            from .agent_chat import reply
            lock = asyncio.Lock()
            async def call(name, arguments):
                async with lock:
                    _send(connection, dict(type='call', name=name, arguments=arguments))
                    answer = await _receive_async(connection)
                    if 'error' in answer:
                        error = answer['error']
                        raise WorkbenchError(error['code'], error['status'], message=error['message'])
                    return answer['value']
            async def resources():return await call('list_resources', {})
            async def report(job_id, question, excerpt_id='', filters=None):
                return await call('read_report',dict(job_id=job_id,question=question,
                    **({'excerpt_id':excerpt_id} if excerpt_id else {}),**({'filters':filters} if filters is not None else {})))
            async def prepare():return await call('prepare_task', {})
            async def trace_files(dataset_id, after=''):return await call('list_trace_files',dict(dataset_id=dataset_id,after=after))
            async def trace_source(asset_id):return await call('get_trace_source',dict(asset_id=asset_id))
            handlers = dict(list_resources=resources, read_report=report)
            if value.get('trace_sources'):
                handlers.update(list_trace_files=trace_files,get_trace_source=trace_source)
            if value['mode'] == 'task':handlers['prepare_task'] = prepare
            async for event in reply(value['configuration'], value['model'], value['message'], value['history'],
                                     value['mode'], handlers, lambda: None,trace_paths=value.get('trace_paths',()),
                                     intent_focus=value.get('intent_focus')):
                _send(connection, dict(type='event', value=event))
        asyncio.run(run())
    except asyncio.CancelledError:
        pass
    except WorkbenchError as error:
        try:_send(connection, dict(type='error', code=error.code, status=error.status, message=error.message))
        except (OSError, EOFError):pass
    except Exception:
        try:_send(connection, dict(type='error', code='agent_unavailable', status=503,
                                  message='调查进程未完成，已停止本轮对话；没有提交分析任务。'))
        except (OSError, EOFError):pass
    finally:
        connection.close()


def _children(pid):
    import psutil
    try:return psutil.Process(pid).children(recursive=True)
    except psutil.NoSuchProcess:return []


def _stop_process(process, job, started, parent, child, observed):
    """SDK stdio uses separate Unix sessions, so retain identities for forced cleanup."""
    descendants = dict(observed)
    if started:
        descendants.update((p.pid,p) for p in _children(process.pid))
    descendants = list(descendants.values())
    try:
        if job:job.terminate()
        if started:
            if process.is_alive():process.terminate()
            process.join(5)
            if process.is_alive():process.kill();process.join(5)
            if job:
                deadline = time.monotonic() + 5
                while job.active_processes() and time.monotonic() < deadline:time.sleep(.01)
                if job.active_processes():
                    raise WorkbenchError('agent_process_stop_failed',503,message='调查进程组未能完全退出，请联系维护人员。')
            if descendants and not job:
                import psutil
                deadline = time.monotonic() + 2
                for item in reversed(descendants):
                    try:
                        try:
                            item.wait(timeout=0)
                            continue
                        except psutil.TimeoutExpired:pass
                        for extra in item.children(recursive=True):extra.kill()
                        item.kill()
                    except psutil.NoSuchProcess:pass
                alive = []
                for item in descendants:
                    try:item.wait(timeout=max(0, deadline-time.monotonic()))
                    except psutil.TimeoutExpired:alive.append(item)
                    except psutil.NoSuchProcess:pass
                if alive:
                    raise WorkbenchError('agent_process_stop_failed', 503, message='调查辅助进程未能完全退出，请联系维护人员。')
            if process.is_alive():
                raise WorkbenchError('agent_process_stop_failed',503,message='调查主进程未能退出，进程句柄已保留；请联系维护人员。')
            process.close()
    finally:
        if job:job.close()
        parent.close();child.close()


async def reply(configuration, model_settings, message, history, mode, handlers, check_session,*,trace_paths=(),turn_deadline=None,intent_focus=None):
    """Own and reap one bounded child, even on disconnect, timeout or revocation."""
    from .report_references import ReportReferences
    references = ReportReferences()
    deadline = min(time.monotonic()+WALL_SECONDS,turn_deadline) if turn_deadline is not None else time.monotonic()+WALL_SECONDS
    context = multiprocessing.get_context('spawn')
    parent, child = context.Pipe()
    process = context.Process(target=_worker, args=(child,), daemon=True)
    job = None
    started = False
    monitor = None
    observed = {}
    trusted_plan = None
    calls = 0
    tool_calls = []
    started_at=time.monotonic()
    phase='spawn'
    temporary=tempfile.TemporaryDirectory(prefix='codrax-inquiry-')
    temporary_root=Path(temporary.name)
    process.agent_temporary=temporary  # Retain ownership if a still-live process needs recovery.
    try:
        check_session()
        process.start();started = True
        child.close()
        if os.name == 'nt':
            from types import SimpleNamespace
            from .processes import WindowsJob
            job = WindowsJob(memory_bytes=MEMORY_BYTES, cpu_seconds=CPU_SECONDS)
            job.assign(SimpleNamespace(_handle=process.sentinel))
        spawned = await asyncio.wait_for(_receive_async(parent),
                                        max(.001, deadline-time.monotonic()))
        if (spawned.get('type') != 'spawned' or type(spawned.get('pid')) is not int
                or spawned['pid'] <= 0):
            raise WorkbenchError('invalid_agent_response', 503)
        if job:job.assign_pid(spawned['pid'])
        phase='worker_limits'
        async def watch_children():
            while True:
                children = await asyncio.to_thread(_children, process.pid)
                observed.update((p.pid,p) for p in children)
                await asyncio.sleep(.1)
        monitor = asyncio.create_task(watch_children())
        await asyncio.to_thread(_send, parent, {'gate': 'start'})
        initialized = False
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:raise asyncio.TimeoutError()
            try:
                packet = await asyncio.wait_for(_receive_async(parent), remaining)
            except asyncio.TimeoutError:
                raise
            except (EOFError, OSError):
                raise WorkbenchError('agent_process_stopped', 503,
                    message='调查进程已退出或达到资源限额，请缩小问题后重试；没有提交分析任务。') from None
            check_session()
            kind = packet.get('type')
            if kind == 'ready' and not initialized:
                initialized = True
                phase='component_loading'
                await asyncio.to_thread(_send, parent, dict(configuration=configuration, model=model_settings,
                    message=message, history=history, mode=mode,trace_paths=list(trace_paths),temporary_root=str(temporary_root),intent_focus=intent_focus,
                    trace_sources=mode=='inquiry' and all(name in handlers for name in ('list_trace_files','get_trace_source'))))
            elif kind == 'call' and initialized:
                name, arguments = packet.get('name'), packet.get('arguments')
                phase='tool_'+str(name)
                calls += 1
                if calls > 6:raise WorkbenchError('agent_budget_exceeded', 429)
                if name not in ('list_resources', 'read_report', 'prepare_task', 'list_trace_files', 'get_trace_source') or name not in handlers:
                    raise WorkbenchError('agent_read_only', 403)
                if name == 'prepare_task' and mode != 'task':raise WorkbenchError('agent_read_only', 403)
                if name in ('list_trace_files','get_trace_source') and mode != 'inquiry':raise WorkbenchError('agent_read_only', 403)
                if not isinstance(arguments, dict):raise WorkbenchError('invalid_agent_query')
                try:
                    if name == 'prepare_task' and trusted_plan is not None:
                        value = trusted_plan
                    else:
                        value = await asyncio.wait_for(handlers[name](**arguments), max(.001, deadline-time.monotonic()))
                    check_session()
                    if name == 'prepare_task':trusted_plan = value
                    if name == 'read_report':value = references.register(value, arguments['question'])
                    if len(json.dumps(value, ensure_ascii=False).encode('utf-8')) > 48 * 1024:
                        value = dict(status='too_large', message='查询结果超过本轮预算，请缩小范围。')
                    answer = dict(value=value)
                except WorkbenchError as error:
                    answer = dict(error=dict(code=error.code, status=error.status, message=error.message))
                await asyncio.to_thread(_send, parent, answer)
            elif kind == 'event' and initialized:
                event = packet['value']
                if event.get('type')=='status':phase=event.get('phase','investigating')
                if event.get('type') == 'result':
                    # Only the original parent-side planner may supply an actionable draft.
                    if mode == 'task' and trusted_plan is not None:
                        event['result'] = dict(trusted_plan, provider='langchain', execution='confirm')
                    else:
                        event['result'] = references.finish(event['result']['reply'])
                    if tool_calls:
                        event['result']['tool_calls'] = tool_calls
                    yield event
                    return
                if event.get('type') == 'tool_call':
                    record = validate_tool_calls([event.get('call')],limit=TOOL_CALL_LIMIT)[0]
                    previous = next((row for row in tool_calls if row['id'] == record['id']), None)
                    if previous is None:
                        if record['status'] != 'running' or len(tool_calls) >= TOOL_CALL_LIMIT:
                            raise WorkbenchError('invalid_agent_response', 503)
                        tool_calls.append(dict(record))
                    else:
                        if (previous['status'] != 'running' or record['status'] == 'running'
                                or any(previous[key] != record[key] for key in ('kind', 'server', 'tool'))):
                            raise WorkbenchError('invalid_agent_response', 503)
                        previous.update(record)
                if event.get('type') not in ('status', 'text', 'heartbeat', 'tool_call'):
                    raise WorkbenchError('invalid_agent_response', 503)
                yield event
            elif kind == 'error':
                raise WorkbenchError(packet['code'], packet['status'], message=packet['message'])
            else:raise WorkbenchError('invalid_agent_response', 503)
    except asyncio.TimeoutError:
        logging.getLogger(__name__).error('agent_process_timeout phase=%s elapsed_seconds=%.3f wall_seconds=%s tool_calls=%s',phase,time.monotonic()-started_at,WALL_SECONDS,calls)
        raise WorkbenchError('agent_budget_exceeded', 503, message='本轮调查超过%g秒（阶段：%s），已停止调查进程。'%(WALL_SECONDS,phase)) from None
    except WorkbenchError:
        raise
    except Exception as error:
        logging.getLogger(__name__).error('agent_process_failed phase=%s error_type=%s elapsed_seconds=%.3f',phase,type(error).__name__,time.monotonic()-started_at)
        raise WorkbenchError('agent_unavailable', 503, message='调查进程无法启动或通信失败（阶段：%s），请使用任务助手。'%phase) from error
    finally:
        # Readiness waits are cancellable; no executor owns a pending pipe read.
        import anyio
        with anyio.CancelScope(shield=True):
            if monitor:
                monitor.cancel();await asyncio.gather(monitor, return_exceptions=True)
            await asyncio.to_thread(_stop_process, process, job, started, parent, child, observed)
            if (temporary_root.parent.resolve()!=Path(tempfile.gettempdir()).resolve() or temporary_root.is_symlink()
                    or not temporary_root.name.startswith('codrax-inquiry-')):
                raise WorkbenchError('agent_process_stop_failed',503,message='调查临时目录身份异常，未自动清理。')
            await asyncio.to_thread(temporary.cleanup)
