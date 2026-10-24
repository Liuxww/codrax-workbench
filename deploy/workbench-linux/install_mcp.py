#!/usr/bin/env python3
"""Install the official Filesystem stdio MCP in an existing Linux deployment."""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen


PACKAGE = '@modelcontextprotocol/server-filesystem'
TOOLS = ['list_allowed_directories', 'list_directory', 'read_text_file', 'search_files']
PROBE = '''import asyncio,json,sys
from datetime import timedelta
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
async def main():
    server=json.load(sys.stdin)
    params=StdioServerParameters(command=server['command'],args=server['args'],cwd=server['cwd'])
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write,read_timeout_seconds=timedelta(seconds=20)) as session:
            await session.initialize()
            names={tool.name for tool in (await session.list_tools()).tools}
            missing=set(server['allowed_tools'])-names
            if missing:raise RuntimeError('Missing MCP tools: '+str(sorted(missing)))
            print('MCP initialized; all four allowed tools available.')
asyncio.run(main())
'''


def run(args, **kwargs):
    print('+ ' + shlex.join(map(str, args)), flush=True)
    return subprocess.run(list(map(str, args)), check=True, **kwargs)


def download(url, target):
    print('Download ' + url, flush=True)
    with urlopen(url, timeout=60) as response, target.open('wb') as output:
        shutil.copyfileobj(response, output)


def node_archive(manifest, machine):
    arch = {'x86_64': 'x64', 'aarch64': 'arm64', 'arm64': 'arm64'}.get(machine)
    if arch is None:
        raise ValueError('Unsupported Linux architecture: ' + machine)
    matches = []
    for line in manifest.splitlines():
        parts = line.split()
        if len(parts) == 2 and re.fullmatch(r'node-v24\.\d+\.\d+-linux-' + arch + r'\.tar\.xz', parts[1]):
            if not re.fullmatch(r'[a-f0-9]{64}', parts[0]):
                raise ValueError('Invalid Node.js SHA256')
            matches.append((parts[1], parts[0]))
    if len(matches) != 1:
        raise ValueError('Expected exactly one Node.js 24 archive for ' + machine)
    return matches[0]


def install_node(base):
    node = base / 'node/bin/node'
    if node.is_file():
        version = run([node, '--version'], capture_output=True, text=True).stdout.strip()
        if not re.fullmatch(r'v24\.\d+\.\d+', version):
            raise ValueError('Expected dedicated Node.js 24, found ' + version)
        return node
    if (base / 'node').exists():
        raise ValueError('Incomplete Node.js installation: ' + str(base / 'node'))
    with tempfile.TemporaryDirectory(prefix='download-', dir=base) as temporary:
        stage = Path(temporary)
        url = 'https://nodejs.org/dist/latest-v24.x/'
        download(url + 'SHASUMS256.txt', stage / 'SHASUMS256.txt')
        filename, expected = node_archive((stage / 'SHASUMS256.txt').read_text(), platform.machine())
        archive = stage / filename
        download(url + filename, archive)
        digest = hashlib.sha256()
        with archive.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(block)
        if digest.hexdigest() != expected:
            raise ValueError('Node.js archive SHA256 mismatch; nothing extracted')
        extracted = stage / 'node'
        extracted.mkdir()
        run(['tar', '-xJf', archive, '-C', extracted, '--strip-components=1'])
        extracted.rename(base / 'node')
    return node


def filesystem_server(base, docs):
    return dict(type='stdio', command=str(base / 'node/bin/node'), args=[
        str(base / 'filesystem/node_modules/@modelcontextprotocol/server-filesystem/dist/index.js'),
        str(docs)], cwd=str(docs), read_only=True, allowed_tools=list(TOOLS), timeout=20000)


def configured(value, server):
    result = copy.deepcopy(value)
    agent = result.setdefault('agent_chat', {})
    servers = agent.setdefault('mcp_servers', {})
    if 'filesystem' not in servers and len(servers) >= 4:
        raise ValueError('Four MCP servers already configured; no slot for filesystem')
    agent['enabled'] = True
    servers['filesystem'] = server
    return result


def service_python(unit):
    # Same quoted ExecStart format as the existing project/release unit renderer.
    commands = re.findall(r'^ExecStart=(.*)$', unit, re.M)
    commands = [line for line in commands if line.strip()]
    if len(commands) != 1:
        raise ValueError('Expected one ExecStart in the service unit')
    args = shlex.split(commands[0])
    if len(args) < 3 or args[1:3] != ['-m', 'perfsage.workbench.cli']:
        raise ValueError('Expected codrax Python module in service ExecStart')
    python = Path(args[0])
    if not python.is_absolute():
        raise ValueError('Service Python must use an absolute path')
    return python


def apply_config(path, value, original):
    if path.read_bytes() != original:
        raise ValueError('Deployment configuration changed during installation; refusing to overwrite')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    backup = path.with_name(path.name + '.before-mcp-' + stamp)
    shutil.copy2(path, backup)
    metadata = path.stat()
    os.chown(backup, metadata.st_uid, metadata.st_gid)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.mcp-', delete=False) as output:
            temporary = Path(output.name)
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write('\n')
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, metadata.st_mode & 0o777)
        os.chown(temporary, metadata.st_uid, metadata.st_gid)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return backup


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--docs', type=Path, help='Existing directory MCP may read; default: runtime/tools/mcp/docs')
    parser.add_argument('--service', default='perfsage.service')
    parser.add_argument('--apply', action='store_true', help='Back up and update only agent_chat.mcp_servers.filesystem; enable agent_chat')
    parser.add_argument('--restart', action='store_true', help='Restart codrax after applying configuration')
    args = parser.parse_args(argv)
    if args.restart and not args.apply:
        parser.error('--restart requires --apply')
    if sys.platform != 'linux' or os.geteuid() != 0:
        parser.error('Run with sudo python3 on the target Linux server')
    if not re.fullmatch(r'[A-Za-z0-9_@.-]+', args.service) or args.service.startswith('-'):
        parser.error('Invalid systemd service name')
    project = args.project.resolve()
    config = project / 'runtime/config/deployment.json'
    if config.is_symlink():
        raise ValueError('Deployment config must be a regular file')
    original = config.read_bytes()
    value = json.loads(original)
    unit = run(['systemctl', 'cat', args.service], capture_output=True, text=True).stdout
    python = service_python(unit)
    user = run(['systemctl', 'show', args.service, '-p', 'User', '--value'],
               capture_output=True, text=True).stdout.strip() or 'root'
    for binary in ('tar', 'runuser'):
        if shutil.which(binary) is None:
            raise ValueError('Install prerequisite first: ' + binary)
    if not python.is_file():
        raise FileNotFoundError('Service interpreter missing: ' + str(python))
    base = project / 'runtime/tools/mcp'
    base.mkdir(parents=True, exist_ok=True, mode=0o755)
    docs = args.docs.resolve() if args.docs else base / 'docs'
    if args.docs is None:
        docs.mkdir(exist_ok=True, mode=0o755)
    if not docs.is_dir():
        raise NotADirectoryError('MCP document directory missing: ' + str(docs))
    server = filesystem_server(base, docs)
    candidate = configured(value, server)
    node = install_node(base)
    package = base / 'filesystem'
    package.mkdir(exist_ok=True, mode=0o755)
    env = dict(os.environ, PATH=str(node.parent) + os.pathsep + os.environ.get('PATH', ''),
               npm_config_cache=str(base / 'npm-cache'), npm_config_engine_strict='true')
    npm = node.parent / 'npm'
    if (package / 'package-lock.json').exists():
        run([npm, 'ci', '--prefix', package, '--omit=dev', '--ignore-scripts'], env=env, timeout=600)
    else:
        run([npm, 'install', '--prefix', package, '--save-exact', '--omit=dev', '--ignore-scripts', PACKAGE],
            env=env, timeout=600)
    # TemporaryDirectory is private by default; installed assets must be traversable by the service user.
    os.chmod(base / 'node', 0o755)
    print('Verify MCP initialize/list_tools as service user: ' + user, flush=True)
    run(['runuser', '-u', user, '--', 'env', 'PYTHONDONTWRITEBYTECODE=1', python, '-B', '-c', PROBE],
        input=json.dumps(server), text=True, cwd=docs, timeout=45)
    snippet = base / 'filesystem.config.json'
    snippet.write_text(json.dumps(dict(agent_chat=dict(enabled=True, mcp_servers=dict(filesystem=server))),
                                  indent=2) + '\n', encoding='utf-8')
    print('Configuration snippet: ' + str(snippet))
    if args.apply:
        backup = apply_config(config, candidate, original)
        print('Configuration applied. Backup: ' + str(backup), flush=True)
        print('Rollback: ' + shlex.join(['cp', '-p', str(backup), str(config)]))
        if args.restart:
            run(['systemctl', 'restart', args.service], timeout=90)
            run(['systemctl', 'is-active', '--quiet', args.service], timeout=10)
        else:
            print('Restart when ready: ' + shlex.join(['systemctl', 'restart', args.service]))
    print('Probe passed for filesystem only; retry a dialogue to verify the complete agent/model chain.')
    print('Service log: ' + str(project / 'runtime/logs/service.log'))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('MCP installation failed: ' + type(error).__name__ + ': ' + str(error), file=sys.stderr)
        sys.exit(1)
