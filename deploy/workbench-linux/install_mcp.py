#!/usr/bin/env python3
"""Prepare and verify the stdio MCP servers already configured for codrax."""
import argparse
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
from uuid import uuid4


PROBE = '''import asyncio,copy,json,os,shutil,sys,tempfile
from pathlib import Path
from perfsage.workbench.agent_mcp import tools_for_turn,transport,validate_servers,stdio_environment
config=json.loads(Path(sys.argv[1]).read_text(encoding='utf-8-sig'))
servers=validate_servers(config.get('agent_chat',{}).get('mcp_servers',{}))
servers={name:server for name,server in servers.items() if transport(server)=='stdio'}
if not servers:raise RuntimeError('No stdio MCP configured')
if sys.argv[2]=='resolve':
    result={}
    for name,server in servers.items():
        cwd=server.get('cwd') or tempfile.gettempdir()
        if not Path(cwd).is_dir():raise RuntimeError('MCP '+name+': cwd missing or inaccessible: '+cwd)
        env={**os.environ,**stdio_environment(server)}
        result[name]=shutil.which(server['command'],path=env.get('PATH'))
    print(json.dumps(result))
else:
    from perfsage.workbench.agent_filesystem import verify_isolation
    print('Verifying kernel-enforced MCP source isolation: '+verify_isolation(),flush=True)
    async def main():
        for name,original in servers.items():
            print('Initializing configured MCP: '+name,flush=True)
            server=copy.deepcopy(original)
            # Package fetching is a deployment step. The application budget stays unchanged.
            server.setdefault('timeouts',{})['startup_ms']=float(sys.argv[3])*1000
            if Path(server['command']).name in ('npx','npm'):
                server.setdefault('env',{}).setdefault('npm_config_yes','true')
            async with tools_for_turn({name:server},prepare_cache=True) as tools:
                print('MCP '+name+': initialized, '+str(len(tools))+' allowed tools available',flush=True)
            async with tools_for_turn({name:original}) as tools:
                print('MCP '+name+': isolated runtime recheck passed',flush=True)
    asyncio.run(main())
'''


def run(args, **kwargs):
    # Configured args/env may contain credentials. Never print command lines.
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


def service_command(unit):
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
    return args


def stdio_servers(value):
    servers = value.get('agent_chat', {}).get('mcp_servers', {})
    if not isinstance(servers, dict):
        raise ValueError('agent_chat.mcp_servers must be an object')
    selected = {}
    for name, server in servers.items():
        if not isinstance(server, dict):
            raise ValueError('Invalid MCP configuration: ' + name)
        kind = server.get('transport', server.get('type', 'stdio' if 'command' in server else 'streamable_http'))
        if kind != 'stdio':
            continue
        command = server.get('command')
        if not isinstance(command, str) or not command.strip():
            raise ValueError('MCP ' + name + ': command required')
        if '\\' in command or re.match(r'^[A-Za-z]:', command):
            raise ValueError('MCP ' + name + ': Windows command cannot run on Linux; configure its Linux equivalent')
        selected[name] = server
    if not selected:
        raise ValueError('No stdio MCP servers in deployment.json')
    return selected


def environment_files(unit):
    files = []
    for line in unit.splitlines():
        if line.startswith('EnvironmentFile='):
            value = line.partition('=')[2]
            if not value.strip():
                files.clear()
            else:
                files.extend(shlex.split(value))
    return files


def transient_command(properties, unit, python, config, mode, timeout, startup_timeout=None):
    args = ['systemd-run', '--quiet', '--wait', '--pipe', '--collect', '--service-type=exec',
            '--unit=codrax-mcp-install-' + uuid4().hex,
            '--property=KillMode=control-group', '--property=NoNewPrivileges=yes', '--property=TimeoutStopSec=5',
            '--property=RuntimeMaxSec=' + str(timeout + 10)]
    for key in ('User', 'Group', 'WorkingDirectory', 'UMask', 'Environment'):
        if properties.get(key):
            args.append('--property=' + key + '=' + properties[key])
    for path in environment_files(unit):
        args.append('--property=EnvironmentFile=' + path)
    args.extend(['--', python, '-B', '-c', PROBE, config, mode, str(startup_timeout or timeout)])
    return args


def link_tool(target, link):
    if link.is_symlink():
        if link.resolve() == target.resolve():
            return
        raise ValueError('Existing tool link differs; refusing to replace: ' + str(link))
    if link.exists():
        raise ValueError('Existing tool differs; refusing to replace: ' + str(link))
    link.symlink_to(target)


def prepare_launchers(servers, resolved, base, tools):
    needed = set()
    destinations = []
    for name, server in servers.items():
        if resolved.get(name):
            continue
        command = server['command']
        binary = Path(command).name
        if binary not in ('node', 'npm', 'npx', 'uv', 'uvx'):
            raise FileNotFoundError('MCP ' + name + ': executable missing: ' + command +
                                    '; configuration has no install source. Supply the program or use npx/uvx with its package in args')
        if command != binary:
            if not Path(command).is_absolute():
                raise ValueError('MCP ' + name + ': launcher must be a bare name or absolute path')
            destinations.append((binary, Path(command)))
        needed.add(binary)
    if needed & {'node', 'npm', 'npx'}:
        print('Installing Node.js/npm launchers for configured MCP commands', flush=True)
        node = install_node(base)
        os.chmod(base / 'node', 0o755)
        for binary in ('node', 'npm', 'npx'):
            link = tools / binary
            if not link.exists() and not link.is_symlink():
                link_tool(node.parent / binary, link)
    if needed & {'uv', 'uvx'}:
        print('Installing isolated uv/uvx launchers for configured MCP commands', flush=True)
        venv = base / 'uv-venv'
        if not (venv / 'bin/python').is_file():
            run([sys.executable, '-m', 'venv', venv], timeout=120)
        env = dict(os.environ, PIP_CACHE_DIR=str(base / 'pip-cache'), PYTHONDONTWRITEBYTECODE='1')
        if not (venv / 'bin/uvx').is_file():
            run([venv / 'bin/python', '-m', 'pip', 'install', 'uv'], env=env, timeout=600)
        for binary in ('uv', 'uvx'):
            link_tool(venv / 'bin' / binary, tools / binary)
    for binary, destination in destinations:
        if destination != tools / binary:
            destination.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            target = (base / 'node/bin' if binary in ('node', 'npm', 'npx') else base / 'uv-venv/bin') / binary
            link_tool(target, destination)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--deployment', type=Path, help='Default: --deployment from the active systemd ExecStart')
    parser.add_argument('--service', default='perfsage.service')
    parser.add_argument('--install-timeout', type=int, default=600, help='Seconds per MCP for first package download/initialization')
    parser.add_argument('--restart', action='store_true', help='Restart codrax only after every configured stdio MCP passes')
    args = parser.parse_args(argv)
    if not 30 <= args.install_timeout <= 3600:
        parser.error('--install-timeout must be between 30 and 3600 seconds')
    if sys.platform != 'linux' or os.geteuid() != 0:
        parser.error('Run with sudo python3 on the target Linux server')
    if not re.fullmatch(r'[A-Za-z0-9_@.-]+', args.service) or args.service.startswith('-'):
        parser.error('Invalid systemd service name')
    project = args.project.resolve()
    unit = run(['systemctl', 'cat', args.service], capture_output=True, text=True).stdout
    command = service_command(unit)
    python = Path(command[0])
    if args.deployment:
        config = args.deployment.resolve()
    else:
        if '--deployment' not in command:
            raise ValueError('No --deployment in service ExecStart; supply --deployment explicitly')
        config = Path(command[command.index('--deployment') + 1])
        if not config.is_absolute():
            raise ValueError('Service deployment path must be absolute')
    original = config.read_bytes()
    servers = stdio_servers(json.loads(original.decode('utf-8-sig')))
    raw = run(['systemctl', 'show', args.service, '-p', 'User', '-p', 'Group', '-p', 'WorkingDirectory',
               '-p', 'UMask', '-p', 'Environment', '--no-pager'], capture_output=True, text=True).stdout
    properties = dict(line.split('=', 1) for line in raw.splitlines() if '=' in line)
    from mcp_sandbox import ensure as ensure_mcp_sandbox
    ensure_mcp_sandbox(config,lambda command,env:run(command,env=env),dict(os.environ),force=True,project=project)
    for binary in ('tar', 'systemd-run'):
        if shutil.which(binary) is None:
            raise ValueError('Install prerequisite first: ' + binary)
    if not python.is_file():
        raise FileNotFoundError('Service interpreter missing: ' + str(python))
    tools = project / 'runtime/tools'
    base = tools / 'mcp'
    base.mkdir(parents=True, exist_ok=True, mode=0o755)
    def resolve():
        result = run(transient_command(properties, unit, python, config, 'resolve', 30),
                     stdout=subprocess.PIPE, text=True, timeout=60)
        return json.loads(result.stdout)
    print('Read-only deployment configuration: ' + str(config), flush=True)
    resolved = resolve()
    previous_umask = os.umask(0o022)
    try:
        os.chmod(base, 0o755)
        prepare_launchers(servers, resolved, base, tools)
    finally:
        os.umask(previous_umask)
    unresolved = [name for name, path in resolve().items() if not path]
    if unresolved:
        raise FileNotFoundError('MCP commands still unavailable in service PATH/env: ' + ', '.join(unresolved))
    print('Install configured packages and initialize as the actual service account', flush=True)
    timeout = args.install_timeout * len(servers)
    run(transient_command(properties, unit, python, config, 'initialize', timeout, args.install_timeout),
        text=True, timeout=timeout + 40)
    if config.read_bytes() != original:
        raise ValueError('Deployment changed during installation; refusing to restart. Rerun with current config')
    if args.restart:
        run(['systemctl', 'restart', args.service], timeout=90)
        run(['systemctl', 'is-active', '--quiet', args.service], timeout=10)
    print('All configured stdio MCP probes passed. deployment.json was not modified.')
    print('Retry a dialogue to verify the complete agent/model chain.')
    print('Service log: ' + str(project / 'runtime/logs/service.log'))


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as error:
        # subprocess commands may embed the unit environment. Do not echo them.
        print('MCP installation step failed, exit code ' + str(error.returncode) +
              '; see preceding service-account diagnostics. Configuration was not modified.', file=sys.stderr)
        sys.exit(1)
    except subprocess.TimeoutExpired:
        print('MCP installation timed out; systemd RuntimeMaxSec bounds cleanup. Configuration was not modified.', file=sys.stderr)
        sys.exit(1)
    except Exception as error:
        print('MCP installation failed: ' + type(error).__name__ + ': ' + str(error), file=sys.stderr)
        sys.exit(1)
