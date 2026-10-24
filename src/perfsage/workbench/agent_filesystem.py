"""OS-enforced source isolation for Linux stdio MCPs (bubblewrap, no fallback)."""
from contextlib import contextmanager,ExitStack
from pathlib import Path
import logging
import os
import subprocess
import shutil
import sys
import tempfile
import getopt
import re
import json

from .contracts import WorkbenchError


def _sandbox_requirements():
    return json.loads(Path(__file__).with_name('sandbox-requirements.json').read_text(encoding='utf8'))


def _bwrap_program():
    for root in source_roots():
        candidate=root/'runtime/tools'/_sandbox_requirements()['launcher']
        if candidate.is_file():return str(candidate)
    return shutil.which('bwrap')


def _require_bwrap(binary):
    try:
        result=subprocess.run([binary,'--help'],capture_output=True,text=True,timeout=5,check=True)
    except (OSError,subprocess.SubprocessError) as error:
        logging.getLogger(__name__).error('agent_mcp_sandbox_check_failed binary=%s cause=%s',binary,type(error).__name__)
        raise WorkbenchError('agent_mcp_sandbox_unavailable',503,message='MCP 运行依赖检查失败，请联系管理员检查服务日志；未启动 MCP。') from error
    missing=[option for option in _sandbox_requirements()['required_options'] if option not in result.stdout.split()]
    if missing:
        logging.getLogger(__name__).error('agent_mcp_sandbox_incompatible binary=%s missing_options=%s',binary,','.join(missing))
        raise WorkbenchError('agent_mcp_sandbox_incompatible',503,
            message='MCP 运行依赖版本不兼容，请管理员使用最新更新或 MCP 安装脚本升级依赖；未启动 MCP。')


def source_roots():
    package=Path(__file__).resolve().parents[1]
    checkout=package.parents[1]
    roots=[checkout if (checkout/'src/perfsage').is_dir() else package]
    roots.extend(parent.parent for parent in checkout.parents if parent.name=='runtime')
    roots.append(Path(sys.prefix)/'share/perfsage')
    roots=[path.resolve() for path in roots if path.exists()]
    return sorted({path for path in roots if not any(path!=other and path.is_relative_to(other) for other in roots)},key=str)


def deny_source_path(value,*,operation='source_access'):
    path=Path(value).resolve()
    if any(path.is_relative_to(root) or root.is_relative_to(path) for root in source_roots()):
        # Trace storage is the only project-owned data path, never source code.
        if any(path.is_relative_to(root/'runtime/data') for root in source_roots()):return
        logging.getLogger(__name__).warning('agent_source_access_denied operation=%s path=%s',operation,path)
        raise WorkbenchError('agent_source_forbidden',403,message='聊天不能访问平台源码或内部文档。')


def _script_index(command,arguments):
    """Only an interpreter's script operand grants code, never its sys.argv data."""
    name=Path(command).name.lower()
    if re.fullmatch(r'(?:python(?:\d+(?:\.\d+)*)?|pypy\d*)(?:\.exe)?',name):
        short='bBdEhiIOPqRsSuvVx?c:m:W:X:'
        long=['check-hash-based-pycs=','help','help-env','help-xoptions','help-all','version']
        stop={'-c','-m','-h','-?','-V','--help','--help-env','--help-xoptions','--help-all','--version'}
    elif name in ('node','nodejs','node.exe'):
        short='e:p:r:C:chiv'
        long=['eval=','print=','require=','import=','loader=','experimental-loader=',
              'conditions=','input-type=','max-old-space-size=','no-warnings',
              'trace-warnings','enable-source-maps','no-deprecation','trace-deprecation',
              'check','help','version']
        stop={'-e','-p','--eval','--print','-c','--check','-h','--help','-v','--version'}
    else:return None
    try:options,remaining=getopt.getopt(arguments,short,long)
    except getopt.GetoptError:return None  # Ambiguous invocation grants no extra file.
    if any(option in stop for option,_ in options) or not remaining or remaining[0]=='-':return None
    return len(arguments)-len(remaining)


def sandbox_arguments(server,scratch,cache=None,trace_paths=(),cache_source=None):
    if sys.platform!='linux' or not (binary:=_bwrap_program()):
        raise WorkbenchError('agent_mcp_sandbox_unavailable',503,
            message='MCP 文件权限隔离不可用，请联系管理员安装并验证 Linux bubblewrap；本轮未启动 MCP。')
    roots=source_roots()
    cwd=Path(server.get('cwd') or tempfile.gettempdir()).resolve()
    command=server['command']
    executable=shutil.which(command) or command
    # Re-expose only dependency runtimes and Trace storage inside the hidden tree.
    runtime=[]
    absolute=Path(executable).absolute()
    for program in (absolute,absolute.resolve()):
        for parent in program.parents:
            if ((parent/'pyvenv.cfg').is_file() or (parent/'conda-meta').is_dir()
                    or ((parent/'bin/node').is_file() and (parent/'lib/node_modules').is_dir())):
                runtime.append(parent);break
    runtime=[path.absolute() for path in runtime]
    # Preserve Python venv prefixes; launch other symlinks at their real entrypoint
    # so JS relative imports do not resolve beside a flattened launcher alias.
    launch=absolute if any(absolute.is_relative_to(path) and ((path/'pyvenv.cfg').is_file() or (path/'conda-meta').is_dir()) for path in runtime) else absolute.resolve()
    if absolute.is_file():executable=str(launch)
    if any(cwd.is_relative_to(root) for root in roots) and not any(cwd.is_relative_to(path) for path in runtime) and cwd!=Path(tempfile.gettempdir()).resolve():
        raise WorkbenchError('agent_source_forbidden',403,message='MCP 工作目录不能位于平台源码或内部文档目录。')
    args=['--die-with-parent','--new-session','--unshare-user','--disable-userns','--unshare-pid','--unshare-ipc',
          '--unshare-uts','--cap-drop','ALL','--proc','/proc','--dev','/dev','--tmpfs','/tmp']
    # Empty root: no host home, /run, logs, database or configuration tree.
    for value in ('/usr/bin','/bin','/sbin','/usr/sbin','/lib','/lib64','/usr/lib','/usr/lib64',
                  '/usr/local/bin','/usr/local/lib','/usr/share/nodejs','/etc/ssl/certs','/etc/pki/tls/certs',
                  '/etc/resolv.conf','/etc/hosts','/etc/nsswitch.conf','/etc/localtime'):
        path=Path(value)
        if path.exists():args+=['--ro-bind',value,value]
    args+=['--setenv','TMPDIR',str(scratch)]
    for root in roots:args+=['--tmpfs',str(root)]
    for path in sorted(set(runtime),key=lambda path:(len(path.parts),str(path))):
        args+=['--ro-bind',str(path),str(path)]
    args+=['--setenv','PATH',':'.join([str(path/'bin') for path in runtime]+['/usr/local/bin','/usr/bin','/bin'])]
    if launch.is_file() and not any(launch.is_relative_to(path) for path in runtime):
        deny_source_path(launch,operation='mcp_executable')
        args+=['--ro-bind',str(launch),str(launch)]
    args+=['--bind',str(scratch),str(scratch)]
    if cache is not None:
        args+=['--bind',str(cache_source or cache),str(cache),'--setenv','npm_config_cache',str(cache/'npm'),
               '--setenv','UV_CACHE_DIR',str(cache/'uv'),'--setenv','XDG_CACHE_HOME',str(cache)]
    # A restored environment can contain an installed copy of this application.
    for env in runtime:
        candidates=[env/'Lib/site-packages/perfsage',env/'share/perfsage']
        candidates.extend(env.glob('lib/python*/site-packages/perfsage'))
        for path in candidates:
            if path.is_dir():args+=['--tmpfs',str(path)]
    for base in (Path('/usr/lib'),Path('/usr/lib64'),Path('/usr/local/lib')):
        for pattern in ('python*/site-packages/perfsage','python*/dist-packages/perfsage'):
            for path in base.glob(pattern):
                if path.is_dir():args+=['--tmpfs',str(path)]
    if len(trace_paths)>32:raise WorkbenchError('agent_trace_scope_exceeded',413,message='单轮最多授权32份 Trace，请缩小选择范围。')
    for value in trace_paths:
        path=Path(value['path']).resolve();deny_source_path(path)
        if not path.is_file():raise WorkbenchError('source_unavailable',409)
        args+=['--ro-bind',value['pinned_source'],str(path)]
    command_args=list(server['args'])
    script=_script_index(executable,command_args)
    if script is not None:
        candidate=(cwd/command_args[script]).resolve()
        if candidate.is_file():
            deny_source_path(candidate,operation='mcp_script')
            args+=['--ro-bind',str(candidate),str(candidate)]
            command_args[script]=str(candidate)
    for root in roots:args+=['--remount-ro',str(root)]
    args+=['--dir',str(cwd),'--chdir',str(cwd),'--',executable,*command_args]
    return binary,args


@contextmanager
def isolated_stdio(server,trace_paths=(),prepare_cache=False):
    # Check support before creating any cache or child process.
    if sys.platform!='linux' or (binary:=_bwrap_program()) is None:
        sandbox_arguments(server,Path(tempfile.gettempdir()))
    _require_bwrap(binary)
    cache=Path.home().resolve()/'.cache/codrax-mcp'
    cache.mkdir(parents=True,exist_ok=True,mode=0o700)
    if cache.resolve()!=cache.absolute():
        raise WorkbenchError('agent_mcp_sandbox_unavailable',503,message='MCP 依赖缓存不能是目录别名；未启动 MCP。')
    with tempfile.TemporaryDirectory(prefix='codrax-mcp-') as scratch,ExitStack() as opened:
        pinned=[]
        from ..source_identity import fingerprint
        for value in trace_paths:
            path=Path(value['path']);deny_source_path(path)
            stream=opened.enter_context(path.open('rb'))
            if fingerprint(os.fstat(stream.fileno()))!=value['fingerprint']:
                raise WorkbenchError('input_changed',409)
            pinned.append(dict(value,pinned_source=f'/proc/{os.getpid()}/fd/{stream.fileno()}'))
        # Runtime writes never persist into another user's/turn's dependency cache.
        local_cache=cache if prepare_cache else Path(scratch)/'cache'
        if not prepare_cache:shutil.copytree(cache,local_cache,symlinks=True)
        command,args=sandbox_arguments(server,Path(scratch),cache,pinned,local_cache)
        logging.getLogger(__name__).info('agent_mcp_filesystem_sandbox enabled backend=bubblewrap')
        yield command,args


def verify_isolation():
    """Deployment probe: no model; actual kernel denial plus readable Trace bytes."""
    private=str(Path(__file__).resolve())
    with tempfile.TemporaryDirectory(prefix='codrax-mcp-probe-') as directory:
        trace=Path(directory)/'source.ftrace';trace.write_bytes(b'permission probe')
        secret=Path(directory)/'unrelated.secret';secret.write_text('not granted')
        write_check='import sys; open(sys.argv[1],"ab").write(b"changed")'
        code=('from pathlib import Path; import sys,subprocess; '
              'assert Path(sys.argv[2]).read_bytes()==b"permission probe"; '
              'p=subprocess.run([sys.executable,"-c","from pathlib import Path; import sys; Path(sys.argv[1]).read_bytes()",sys.argv[1]],capture_output=True); '
              'assert p.returncode!=0, "source read unexpectedly succeeded"; '
              f'p=subprocess.run([sys.executable,"-c",{write_check!r},sys.argv[2]],capture_output=True); '
              'assert p.returncode!=0, "Trace unexpectedly writable"; '
              'assert not Path("/proc/self/root"+sys.argv[1]).exists(); '
              'assert not Path(sys.argv[3]).exists(); print("source-denied unrelated-denied trace-readable")')
        probe=dict(command=sys.executable,args=['-B','-c',code,private,str(trace),str(secret)],cwd=tempfile.gettempdir())
        from ..source_identity import fingerprint
        with isolated_stdio(probe,(dict(path=str(trace),fingerprint=fingerprint(trace.stat())),)) as (command,args):
            result=subprocess.run([command,*args],capture_output=True,text=True,timeout=20)
        if result.returncode!=0:
            logging.getLogger(__name__).error('agent_mcp_sandbox_probe_failed returncode=%s stderr=%s',result.returncode,result.stderr[:4096])
            raise WorkbenchError('agent_mcp_sandbox_unavailable',503,
                message='MCP 文件权限探针失败；请检查 bubblewrap 版本和用户命名空间权限。本轮未启动 MCP。')
        return result.stdout.strip()
