"""File-only invocation of a trusted, operator-installed version data tool.

Business response validation and process ownership are supplied by composition.
No shell, environment credentials or model-generated code is accepted here.
"""
import json
import os
from pathlib import Path
import tempfile
import time


class VersionToolFailure(Exception):
    def __init__(self,code):self.code=code;super().__init__(code)


def invoke_version_tool(script, settings, workspace, message, seconds, launch,
                        cancelled=lambda:False, monitor=lambda:None, download=None):
    directory=Path(workspace).resolve()/'tmp'/'version-source'
    directory.mkdir(parents=True,exist_ok=True)
    if directory.resolve()!=directory.absolute():raise VersionToolFailure('provider_unavailable')
    with tempfile.TemporaryDirectory(prefix='call-',dir=str(directory)) as call:
        call=Path(call);os.chmod(str(call),0o700)
        for name,value in (('request.json',message),('config.json',settings)):
            path=call/name
            with path.open('x',encoding='utf-8') as stream:
                os.chmod(str(path),0o600)
                json.dump(value,stream,ensure_ascii=False)
        result_path=call/'result.json'
        arguments=[str(script),'--request-json',str(call/'request.json'),
                   '--result-json',str(result_path),'--config-json',str(call/'config.json')]
        if download is not None:arguments.extend(('--download-file',str(Path(download).absolute())))
        if cancelled():raise VersionToolFailure('cancelled')
        deadline=time.monotonic()+seconds
        tree=launch(arguments)
        try:
            while True:
                if cancelled():raise VersionToolFailure('cancelled')
                if time.monotonic()>=deadline:raise VersionToolFailure('timeout')
                monitor()
                code=tree.process.poll()
                if code is not None:break
                time.sleep(min(0.05,max(0,deadline-time.monotonic())))
            if result_path.is_symlink():raise VersionToolFailure('provider_unavailable')
            try:
                with result_path.open('rb') as stream:data=stream.read(1024*1024+1)
                if len(data)>1024*1024:raise VersionToolFailure('version_metadata_too_large')
                result=json.loads(data)
            except (OSError,ValueError):raise VersionToolFailure('provider_unavailable') from None
            if isinstance(result,dict) and 'error_code' in result:
                allowed=('provider_unavailable','authentication_failed','rate_limited','snapshot_expired',
                         'object_unavailable','version_content_changed','timeout','cancelled','capacity_exceeded')
                raise VersionToolFailure(result['error_code'] if result['error_code'] in allowed else 'provider_unavailable')
            if code!=0:raise VersionToolFailure('provider_unavailable')
            return result
        finally:
            # The supplied owner stops descendants even after a tool's root exits.
            tree.close()
