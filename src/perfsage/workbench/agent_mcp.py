"""Server-owned MCP configuration and per-turn transport/session ownership."""
import asyncio
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import timedelta
import os
import re
import tempfile
import logging
from urllib.parse import urlsplit

from .contracts import WorkbenchError, fields
from .agent_filesystem import isolated_stdio


def transport(server):
    return server.get('transport', server.get('type', 'stdio' if 'command' in server else 'streamable_http'))


def timeouts(server):
    base = server.get('timeout', 20000)
    value = server.get('timeouts', {})
    return value.get('startup_ms', base) / 1000, value.get('tool_ms', base) / 1000


def validate_servers(servers):
    if not isinstance(servers, dict) or len(servers) > 4:
        raise WorkbenchError('invalid_agent_configuration')
    env_name = r'[A-Za-z_][A-Za-z0-9_]*'
    def text(value, maximum):
        return isinstance(value, str) and len(value) <= maximum and not any(c in value for c in '\x00\r\n')
    def milliseconds(value):
        return type(value) in (int, float) and 100 <= value <= 60000
    for name, server in servers.items():
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,39}', name) or not isinstance(server, dict):
            raise WorkbenchError('invalid_agent_configuration')
        fields(server, ('transport', 'type', 'name', 'url', 'headers_env', 'command', 'args', 'cwd', 'env',
                        'timeout', 'timeouts', 'allowed_tools', 'read_only'), ('read_only',))
        kind = transport(server)
        names = server.get('allowed_tools')
        limits = server.get('timeouts', {})
        if (kind not in ('stdio', 'streamable_http')
                or ('type' in server and 'transport' in server and server['type'] != server['transport'])
                or ('name' in server and (not text(server['name'], 128) or not server['name'].strip()))
                or server['read_only'] is not True
                or ('allowed_tools' in server and (not isinstance(names, list) or not 1 <= len(names) <= 12
                    or any(not isinstance(n, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', n) for n in names)
                    or len(set(names)) != len(names)))
                or not milliseconds(server.get('timeout', 20000))
                or not isinstance(limits, dict) or set(limits) - {'startup_ms', 'tool_ms'}
                or any(not milliseconds(v) for v in limits.values())):
            raise WorkbenchError('invalid_agent_configuration')
        if kind == 'stdio':
            command, args, env = server.get('command'), server.get('args'), server.get('env', {})
            if (set(server) & {'url', 'headers_env'} or not text(command, 2048) or not command.strip()
                    or not isinstance(args, list) or len(args) > 64 or any(not text(a, 8192) for a in args)
                    or sum(len(a) for a in args) > 65536
                    or ('cwd' in server and (not text(server['cwd'], 4096) or not os.path.isabs(server['cwd'])))
                    or not isinstance(env, dict) or len(env) > 32
                    or any(not isinstance(k, str) or not re.fullmatch(env_name, k) or not text(v, 8192) for k, v in env.items())):
                raise WorkbenchError('invalid_agent_configuration')
        else:
            try:
                url = server['url']
                parsed = urlsplit(url)
                valid = (parsed.scheme in ('http', 'https') and parsed.hostname and not parsed.username
                         and not parsed.password and not parsed.query and not parsed.fragment
                         and not any(c.isspace() for c in url) and parsed.port != 0)
            except (KeyError, ValueError, TypeError):valid = False
            headers = server.get('headers_env', {})
            if (not valid or set(server) & {'command', 'args', 'cwd', 'env'} or not isinstance(headers, dict)
                    or any(not isinstance(k, str) or not re.fullmatch(r'[A-Za-z0-9-]+', k) or not isinstance(v, str)
                           or not re.fullmatch(env_name, v) for k, v in headers.items())):
                raise WorkbenchError('invalid_agent_configuration')
    return servers


def stdio_environment(server):
    # SDK also supplies its small standard OS environment; never copy the whole service environment.
    env = {k: os.environ[k] for k in ('TEMP', 'TMP', 'TMPDIR') if k in os.environ}
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    def expand(match):
        value = os.environ.get(match.group(1))
        if value is None:raise WorkbenchError('agent_mcp_unavailable', 503, message='MCP 环境变量未就绪。')
        return value
    env.update({k: re.sub(r'\$\{([A-Za-z_][A-Za-z0-9_]*)\}', expand, v)
                for k, v in server.get('env', {}).items()})
    return env


@asynccontextmanager
async def _stdio_tools(server,trace_paths=(),prepare_cache=False):
    import anyio
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from langchain_mcp_adapters.tools import load_mcp_tools
    startup, tool = timeouts(server)
    # stderr is not a model result and may contain credentials or arbitrary program diagnostics.
    with isolated_stdio(server,trace_paths,prepare_cache) as (command,args), open(os.devnull, 'w') as errors:
        # Probe only trusted sandbox setup, never the configured program/argv or
        # provider stderr: this exposes OS failures without logging credentials.
        with anyio.fail_after(min(5,startup)):
            probe=await anyio.run_process([command,*args[:args.index('--')], '--','/bin/true'],check=False,
                                         env=stdio_environment(server))
        if probe.returncode:
            logging.getLogger(__name__).error('agent_mcp_sandbox_start_failed returncode=%s stderr=%s',
                probe.returncode,probe.stderr.decode('utf8','replace')[:4096])
            raise WorkbenchError('agent_mcp_sandbox_start_failed',503,
                message='MCP 隔离环境无法启动，请管理员查看服务日志 agent_mcp_sandbox_start_failed；未启动 MCP。')
        params = StdioServerParameters(command=command,args=args,
            cwd=tempfile.gettempdir(),env=stdio_environment(server))
        async with stdio_client(params, errlog=errors) as (read, write):
            async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=max(startup, tool))) as session:
                # Keep SDK cancel scopes and their teardown in this same task.
                with anyio.fail_after(startup):
                    await session.initialize()
                    tools = await load_mcp_tools(session)
                yield tools


@asynccontextmanager
async def tools_for_turn(servers,trace_paths=(),prepare_cache=False):
    """A stdio server is started once and shared by discovery/calls for this turn."""
    if not servers:
        yield []
        return
    # A remote server's file privileges cannot be restricted by this host.
    if any(transport(server)!='stdio' for server in servers.values()):
        raise WorkbenchError('agent_mcp_source_isolation_required',403,
            message='聊天仅接入具备本机文件权限隔离的 stdio MCP；远程 MCP 未开放。')
    async with AsyncExitStack() as stack:
        selected = []
        for name, server in servers.items():
            remote = await stack.enter_async_context(_stdio_tools(server,trace_paths,prepare_cache))
            names = server.get('allowed_tools')
            allowed = remote if names is None else [tool for tool in remote if tool.name in names]
            if len(allowed) > 128:
                raise WorkbenchError('agent_mcp_unavailable', 503, message='MCP 工具超过128个，请使用 allowed_tools 缩小范围。')
            if names is not None and {tool.name for tool in allowed} != set(names):
                raise WorkbenchError('agent_mcp_unavailable', 503, message='MCP 白名单工具未完整提供。')
            selected.extend((name, tool, timeouts(server)[1]) for tool in allowed)
        yield selected
