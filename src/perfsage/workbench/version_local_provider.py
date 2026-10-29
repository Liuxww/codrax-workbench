# -*- coding: utf-8 -*-
"""Local version tools use the same catalog and asset contracts as HTTP tools."""
import json
import os
from pathlib import Path
import signal
import sys

from perfsage.vnext.version_tools import invoke_version_tool,VersionToolFailure
from .contracts import WorkbenchError,fields
from .processes import ProcessTree
from .version_source_contract import download_receipt


def validate_local_provider(value,project_root=None):
    fields(value,('transport','id','revision','script','settings','timeout_seconds','download_seconds','download'),
           ('transport','id','revision','script'))
    result=dict(value)
    if 'download' in result:
        from .version_path_downloads import validate_download
        result['download']=validate_download(result['download'])
    for key in ('id','revision'):
        if not isinstance(result[key],str) or not result[key].strip() or len(result[key])>256:
            raise WorkbenchError('invalid_version_provider')
    script=result['script']
    if not isinstance(script,str) or not script or '\x00' in script:raise WorkbenchError('invalid_version_provider')
    path=Path(script)
    if not path.is_absolute():
        if project_root is None:raise WorkbenchError('invalid_version_provider',message='相对工具路径需要 runtime/config/deployment.json 配置布局；其他布局请填写绝对路径。')
        path=Path(project_root)/path
    path=path.absolute();resolved=path.resolve()
    root=Path(project_root).resolve() if project_root else resolved.parent.parent
    tools=root/'local_tools'
    try:relative=resolved.relative_to(tools)
    except ValueError:raise WorkbenchError('invalid_version_provider') from None
    if path!=resolved or len(relative.parts)!=1 or resolved.suffix!='.py' or not resolved.is_file():
        raise WorkbenchError('invalid_version_provider')
    result['script']=str(resolved)
    result.setdefault('settings',{})
    if not isinstance(result['settings'],dict):raise WorkbenchError('invalid_version_provider')
    try:encoded=json.dumps(result['settings'])
    except (TypeError,ValueError):raise WorkbenchError('invalid_version_provider') from None
    if len(encoded.encode('utf-8'))>65536:raise WorkbenchError('invalid_version_provider')
    for name,default,maximum in (('timeout_seconds',30,120),('download_seconds',3600,86400)):
        result.setdefault(name,default)
        if type(result[name]) is not int or not 1<=result[name]<=maximum:raise WorkbenchError('invalid_version_provider')
    return result


class ToolProcess(ProcessTree):
    def close(self):
        if hasattr(self,'process'):
            if os.name!='nt':
                try:os.killpg(self.pid,signal.SIGKILL)
                except ProcessLookupError:pass
            elif self.job:self.job.terminate()
            self.process.wait(timeout=10)
        super().close()


class LocalVersionProvider:
    def __init__(self,settings,workspace):
        self.settings=validate_local_provider(settings);self.workspace=workspace

    def invoke(self,message,seconds,cancelled=lambda:False,monitor=lambda:None,download=None,download_owner=None):
        def launch(arguments):
            tree=ToolProcess([sys.executable]+arguments,log_path=os.devnull)
            try:
                if download_owner:download_owner(tree.pid)
                tree.process.stdin.close()
            except BaseException as exc:
                from ..failure_diagnostics import preserve_failure
                with preserve_failure(exc,'version_tool_owner_cleanup'):tree.close()
                raise
            return tree
        try:
            return invoke_version_tool(self.settings['script'],self.settings['settings'],self.workspace,
                message,seconds,launch,cancelled,monitor,download)
        except VersionToolFailure as exc:
            raise WorkbenchError(exc.code,409 if exc.code in ('cancelled','version_content_changed','snapshot_expired') else 503,
                                 retryable=exc.code in ('provider_unavailable','timeout','rate_limited')) from None
        except OSError:raise WorkbenchError('provider_unavailable',503,retryable=True) from None

    def catalog(self,message,timeout=None):
        return self.invoke(message,timeout or self.settings['timeout_seconds'])

    def transfer(self,message,sink,cancelled):
        sink.prepare_external(message['expected_size'])
        try:
            receipt=self.invoke(message,self.settings['download_seconds'],cancelled,
                lambda:sink.check_external(message['expected_size']),sink.temporary,sink.bind_external)
        except BaseException as exc:
            from ..failure_diagnostics import preserve_failure
            with preserve_failure(exc,'version_tool_owner_release'):sink.external_finished(aborting=True)
            raise
        else:sink.external_finished()
        download_receipt(receipt,message)
        sink.accept_external(cancelled)
        if sink.size!=message['expected_size'] or sink.digest.hexdigest()!=message['expected_sha256']:
            raise WorkbenchError('version_content_changed',409)
        return receipt
