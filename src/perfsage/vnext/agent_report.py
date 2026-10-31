"""Shared configured-agent report transport; no analysis decisions."""
import logging
import subprocess
import time

from perfsage.report_recovery import atomic_json,atomic_text
from perfsage.startup_report_projection import without_request_html,without_request_markdown
from .execution_control import check_cancelled
from .importer import digest

LOG=logging.getLogger(__name__)


def invoke_report(endpoint,directory,packet,timeout,cancelled,*,argument_builder,task_name):
    from perfsage.workbench.processes import ProcessTree
    from perfsage.codrax_capacity import endpoint_slot
    from perfsage.codrax_runtime import ENDPOINT_CONCURRENCY,running
    from perfsage.failure_diagnostics import preserve_failure
    request_path=directory/'request.json';html_path=directory/'report.html';md_path=directory/'report.md'
    for path in (html_path,md_path):path.unlink(missing_ok=True)
    atomic_json(request_path,packet,ensure_ascii=False,allow_nan=False)
    args=argument_builder(endpoint,packet,html_path,md_path,request_path)
    def check():check_cancelled(cancelled);return False
    check();failure=None;tree=None
    started=time.monotonic()
    identity=dict(run_id=packet.get('run_id'),task=packet.get('analysis_task') or task_name,
        operation_id=(packet.get('operation') or {}).get('operation_id'),endpoint=endpoint['id'],
        executable=endpoint['path'],timeout_seconds=timeout,log_path=str(directory/'agent.log'))
    def log(status,**details):
        fields=dict(identity,status=status,pid=tree.pid if tree is not None else None,
            elapsed_s=round(time.monotonic()-started,3),**details)
        LOG.warning('stage=codrax_report %s',' '.join('%s=%r'%(key,value) for key,value in fields.items()))
    with endpoint_slot(endpoint,ENDPOINT_CONCURRENCY,check):
        try:
            tree=ProcessTree([endpoint['path']]+args,log_path=directory/'agent.log',cwd=directory)
            log('started')
            tree.process.stdin.close()
            with running(directory,endpoint,tree.pid):
                deadline=time.monotonic()+timeout
                while True:
                    check();remaining=deadline-time.monotonic()
                    if remaining<=0:raise TimeoutError('%s agent exceeded %.1f seconds'%(task_name,timeout))
                    try:tree.process.wait(timeout=min(.25,remaining));break
                    except subprocess.TimeoutExpired:tree.sample()
            if tree.process.returncode:
                with (directory/'agent.log').open('rb') as stream:
                    stream.seek(max(0,(directory/'agent.log').stat().st_size-4000))
                    detail=stream.read().decode('utf-8','replace')
                raise RuntimeError('%s agent exited with code %s: %s'%(task_name,tree.process.returncode,detail))
            for path,project in ((html_path,without_request_html),(md_path,without_request_markdown)):
                if not path.is_file() or not 0<path.stat().st_size<=32*1024*1024:
                    raise ValueError('%s agent report missing, empty or oversized: %s'%(task_name,path))
                text=path.read_text(encoding='utf-8-sig');cleaned=project(text)
                if cleaned!=text:atomic_text(path,cleaned)
            check()
            report=dict(html_path=str(html_path),markdown_path=str(md_path),
                html_sha256=digest(html_path),markdown_sha256=digest(md_path),endpoint_id=endpoint['id'])
            log('report_ready',exit_code=tree.process.returncode)
            return report
        except BaseException as exc:
            failure=exc
            log('failed',error_type=type(exc).__name__,error=str(exc))
            raise
        finally:
            if tree is not None:
                try:
                    with preserve_failure(failure,task_name+'_agent_process_cleanup'):tree.terminate()
                finally:tree.close()
