"""Shared configured-agent report transport; no analysis decisions."""
import logging
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time

from perfsage.report_recovery import atomic_json,atomic_text
from perfsage.startup_report_projection import without_request_html,without_request_markdown
from .execution_control import check_cancelled
from .importer import digest

LOG=logging.getLogger(__name__)
REPORT_TIMEOUT_SECONDS=None
DEEP_STALL_TIMEOUT_SECONDS=12*60
_PROGRESS_POLL_SECONDS=1


class CodraxExecutionTimeout(TimeoutError):
    """The launched program exceeded its execution budget."""


class CodraxStalledError(CodraxExecutionTimeout):
    """A deep investigation stopped making observable progress."""


class CodraxRateLimited(RuntimeError):
    """The CLI has exhausted the task's consecutive rate limit allowance."""


def _verified_fact_packet(packet,cancelled):
    """Verify the complete saved input before registering it with the CLI."""
    if packet.get('input_delivery')!='attached_log_catalog':return packet
    path=Path(packet['evidence_path']);checksum=hashlib.sha256();size=count=0;guidance_lines=[];supported_lines=[]
    with path.open('rb') as stream:
        for line in stream:
            check_cancelled(cancelled);checksum.update(line);size+=len(line);count+=1
            # Bounded navigation only: preserve source order, never rank causes
            # or recompute report statistics. The full source remains attached.
            if count>1 and (len(guidance_lines)<8 or len(supported_lines)<8):
                row=json.loads(line)
                causes=row.get('conclusions',row.get('explanations',[]))
                if len(guidance_lines)<8 and (row.get('optimization_proposals') or
                    any(cause.get('code_guidance') for cause in causes)):
                    guidance_lines.append(count)
                if len(supported_lines)<8 and any(cause.get('status')=='supported' for cause in causes):
                    supported_lines.append(count)
    actual=dict(input_bytes=size,input_record_count=count,input_sha256=checksum.hexdigest())
    for key,value in actual.items():
        if value!=packet[key]:
            raise ValueError('fact input verification failed: %s expected=%r actual=%r path=%s'%(
                key,packet[key],value,path))
    return dict(packet,input_integrity=dict(status='verified',**actual),saved_guidance_lines=guidance_lines,
        saved_supported_lines=supported_lines)


def invoke_report(endpoint,directory,packet,timeout,cancelled,*,argument_builder,task_name,preserve_original=False,
                  endpoint_concurrency=None,endpoint_admitted=False,command_timing=None,watch_progress=False,
                  frame_budget=None,reserve_idle=None):
    from perfsage.workbench.processes import ProcessTree
    from perfsage.codrax_capacity import endpoint_slot
    from perfsage.codrax_runtime import ENDPOINT_CONCURRENCY,running,invocation_environment,invocation_timeout_seconds
    from perfsage.failure_diagnostics import preserve_failure
    request_path=directory/'request.json';html_path=directory/'report.html';md_path=directory/'report.md'
    for path in (html_path,md_path):path.unlink(missing_ok=True)
    packet=_verified_fact_packet(packet,cancelled)
    atomic_json(request_path,packet,ensure_ascii=False,allow_nan=False)
    args=argument_builder(endpoint,packet,html_path,md_path,request_path)
    def check():check_cancelled(cancelled);return False
    check();failure=None;tree=None
    started=time.monotonic()
    identity=dict(run_id=packet.get('run_id'),task=packet.get('analysis_task') or task_name,schema=packet.get('schema'),
        operation_id=(packet.get('operation') or {}).get('operation_id'),endpoint=endpoint['id'],
        executable=endpoint['path'],timeout_seconds=timeout,
        configured_timeout_seconds=packet.get('configured_timeout_seconds'),
        input_delivery=packet.get('input_delivery'),input_record_count=packet.get('input_record_count'),
        input_integrity=(packet.get('input_integrity') or {}).get('status'),
        saved_guidance_lines=packet.get('saved_guidance_lines'),
        log_path=str(directory/'agent.log'))
    def log(status,**details):
        fields=dict(identity,status=status,pid=tree.pid if tree is not None else None,
            elapsed_s=round(time.monotonic()-started,3),**details)
        LOG.warning('stage=codrax_report %s',' '.join('%s=%r'%(key,value) for key,value in fields.items()))
    def waiting_check():
        check()
        if timeout is not None and time.monotonic()-started>=timeout:
            raise TimeoutError('%s agent capacity wait exceeded %.1f seconds'%(task_name,timeout))
        return False
    from contextlib import nullcontext
    slot=nullcontext() if endpoint_admitted else endpoint_slot(endpoint,endpoint_concurrency or ENDPOINT_CONCURRENCY,waiting_check)
    # CreateProcess limits the working directory even for extended-length file paths.
    long_cwd=os.name=='nt' and len(str(directory).encode('utf-16-le'))>=260*2
    with slot, (TemporaryDirectory(prefix='codrax-') if long_cwd else nullcontext(directory)) as cwd:
        try:
            remaining=None if timeout is None else timeout-(time.monotonic()-started)
            if remaining is not None and remaining<=0:
                raise TimeoutError('%s agent deadline exhausted before launch'%task_name)
            timeout=invocation_timeout_seconds(remaining)
            log_path=directory/'agent.log'
            progress=None
            limited=0
            if watch_progress:
                from perfsage.workbench.inquiry_log import InquiryLog,investigation_progress
                from functools import partial
                progress=InquiryLog(log_path,project=partial(investigation_progress,include_wait=bool(frame_budget)),
                    offset=log_path.stat().st_size if log_path.is_file() else 0)
                high_water={}
                waiting=False
            started=time.monotonic()
            identity.update(timeout_seconds=timeout,timeout_timezone='UTC+08:00')
            tree=ProcessTree([endpoint['path']]+args,log_path=log_path,cwd=cwd,env=invocation_environment())
            log('started')
            tree.process.stdin.close()
            with running(directory,endpoint,tree.pid):
                deadline=started+timeout
                last_progress=started
                next_progress_check=started
                while True:
                    check();now=time.monotonic();remaining=deadline-now
                    if remaining<=0:raise CodraxExecutionTimeout('%s agent exceeded %.1f seconds'%(task_name,timeout))
                    if progress is not None and (now>=next_progress_check or now-last_progress>=DEEP_STALL_TIMEOUT_SECONDS):
                        next_progress_check=now+_PROGRESS_POLL_SECONDS
                        for counters in progress.read(final=False,max_bytes=1024*1024):
                            for key,counter in counters:
                                if key=='model wait':
                                    if not waiting and not limited:frame_budget.notify(0,waiting=True)
                                    waiting=True
                                    continue
                                if key=='model retry':
                                    if (waiting or limited) and not counter and frame_budget:frame_budget.rate_limit(0)
                                    waiting=False
                                    limited=limited+1 if counter else 0
                                    if limited>=3 and reserve_idle and all(
                                            k in ('→ 正在理解问题','→ Understanding the request','Trace 已准备，开始分析')
                                            for k in high_water) and tree.process.poll() is None and reserve_idle():
                                        if frame_budget:frame_budget.rate_limit(0)
                                        raise CodraxRateLimited('初始请求连续限流，已取得空闲端点')
                                    if frame_budget and limited:
                                        frame_budget.rate_limit(limited)
                                        if frame_budget.reason=='rate_limited':
                                            raise CodraxRateLimited('模型连续限流，已暂停本次逐帧深查')
                                    continue
                                if counter>high_water.get(key,-1):
                                    if (waiting or limited) and frame_budget:frame_budget.rate_limit(0)
                                    waiting=False
                                    limited=0
                                    high_water[key]=counter
                                    last_progress=now
                        if now-last_progress>=DEEP_STALL_TIMEOUT_SECONDS and tree.process.poll() is None:
                            identity['without_progress_seconds']=round(now-last_progress,3)
                            raise CodraxStalledError('%s agent made no progress for %.1f seconds'%(
                                task_name,DEEP_STALL_TIMEOUT_SECONDS))
                    try:
                        tree.process.wait(timeout=min(.25,remaining))
                        if command_timing is not None:command_timing['elapsed_seconds']=time.monotonic()-started
                        break
                    except subprocess.TimeoutExpired:tree.sample()
            if tree.process.returncode:
                if limited>=3:
                    raise CodraxRateLimited('模型连续限流后命令退出')
                with (directory/'agent.log').open('rb') as stream:
                    stream.seek(max(0,(directory/'agent.log').stat().st_size-4000))
                    detail=stream.read().decode('utf-8','replace')
                raise RuntimeError('%s agent exited with code %s: %s'%(task_name,tree.process.returncode,detail))
            for path,project in ((html_path,without_request_html),(md_path,without_request_markdown)):
                if preserve_original and path==md_path and not path.is_file():continue
                if not path.is_file() or not 0<path.stat().st_size or (not preserve_original and path.stat().st_size>32*1024*1024):
                    raise ValueError('%s agent report missing, empty or oversized: %s'%(task_name,path))
                if preserve_original:continue
                text=path.read_text(encoding='utf-8-sig');cleaned=project(text)
                if cleaned!=text:atomic_text(path,cleaned)
            check()
            report=dict(html_path=str(html_path),markdown_path=str(md_path) if md_path.is_file() else None,
                html_sha256=digest(html_path),markdown_sha256=digest(md_path) if md_path.is_file() else None,endpoint_id=endpoint['id'])
            log('report_ready',exit_code=tree.process.returncode)
            return report
        except BaseException as exc:
            failure=exc
            if tree is not None and command_timing is not None:
                command_timing.setdefault('elapsed_seconds',time.monotonic()-started)
            log('failed',error_type=type(exc).__name__,error=str(exc))
            raise
        finally:
            if tree is not None:
                try:
                    with preserve_failure(failure,task_name+'_agent_process_cleanup'):tree.terminate()
                finally:tree.close()
