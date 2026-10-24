"""Configuration preservation and package-launcher deployment failure checks."""
from contextlib import asynccontextmanager
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / 'deploy/workbench-linux/install_mcp.py'
spec = importlib.util.spec_from_file_location('linux_mcp_installer', SCRIPT)
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


@pytest.mark.parametrize(('machine', 'arch'), [('x86_64', 'x64'), ('aarch64', 'arm64')])
def test_node_manifest_selects_architecture_and_rejects_path_injection(machine, arch):
    filename = 'node-v24.10.0-linux-' + arch + '.tar.xz'
    assert installer.node_archive('a' * 64 + '  ' + filename, machine) == (filename, 'a' * 64)
    with pytest.raises(ValueError):
        installer.node_archive('a' * 64 + '  ../../' + filename, machine)


def test_checksum_mismatch_never_extracts_node(tmp_path, monkeypatch):
    def download(url, target):
        if url.endswith('SHASUMS256.txt'):
            target.write_text('a' * 64 + '  node-v24.10.0-linux-x64.tar.xz')
        else:
            target.write_bytes(b'corrupt archive')
    monkeypatch.setattr(installer, 'download', download)
    monkeypatch.setattr(installer.platform, 'machine', lambda: 'x86_64')
    monkeypatch.setattr(installer, 'run', lambda *a, **k: pytest.fail('must not extract corrupt archive'))
    with pytest.raises(ValueError, match='SHA256 mismatch'):
        installer.install_node(tmp_path)
    assert not (tmp_path / 'node').exists()


def test_uses_active_release_python_and_deployment_with_spaces(tmp_path):
    python = tmp_path / 'runtime/releases/fixed generation/venv/bin/python'
    config = tmp_path / 'private config/deployment.json'
    args = installer.service_command('ExecStart="' + str(python) + '" -m perfsage.workbench.cli serve --deployment "' + str(config) + '"')
    assert args[0] == str(python)
    assert args[-1] == str(config)
    with pytest.raises(ValueError, match='codrax Python module'):
        installer.service_command('ExecStart=/usr/bin/other-service')


def test_selects_configured_names_without_inserting_a_server_or_changing_args():
    value = {'agent_chat': {'enabled': False, 'mcp_servers': {
        'custom_a': {'command': 'npx', 'args': ['-y', '@company/custom@1.2', '--token', 'secret'], 'read_only': True},
        'custom_b': {'type': 'stdio', 'command': 'uvx', 'args': ['--from', 'private-tool', 'custom'], 'read_only': True},
        'remote': {'url': 'https://example.test/mcp', 'read_only': True}}}}
    before = json.dumps(value)
    selected = installer.stdio_servers(value)
    assert list(selected) == ['custom_a', 'custom_b']
    assert selected['custom_a']['args'] == ['-y', '@company/custom@1.2', '--token', 'secret']
    assert json.dumps(value) == before


def test_missing_unknown_executable_never_guesses_a_package(tmp_path, monkeypatch):
    monkeypatch.setattr(installer, 'install_node', lambda *a: pytest.fail('must not install unrelated runtime'))
    with pytest.raises(FileNotFoundError, match='no install source'):
        installer.prepare_launchers({'custom': {'command': 'private-mcp'}}, {'custom': None}, tmp_path, tmp_path)


def test_missing_absolute_launcher_is_installed_at_configured_path_without_rewriting(tmp_path, monkeypatch):
    command = str(tmp_path / 'configured path/bin/npx')
    server = {'command': command, 'args': ['-y', 'my-package']}
    links = []
    node = tmp_path / 'mcp/node/bin/node'
    monkeypatch.setattr(installer, 'install_node', lambda base: node)
    monkeypatch.setattr(installer.os, 'chmod', lambda *a: None)
    monkeypatch.setattr(installer, 'link_tool', lambda target, link: links.append((target, link)))
    installer.prepare_launchers({'custom': server}, {'custom': None}, tmp_path / 'mcp', tmp_path / 'tools')
    assert (node.parent / 'npx', Path(command)) in links
    assert server == {'command': command, 'args': ['-y', 'my-package']}


def test_existing_commands_need_no_runtime_download(tmp_path, monkeypatch):
    monkeypatch.setattr(installer, 'install_node', lambda *a: pytest.fail('unnecessary download'))
    installer.prepare_launchers({'custom': {'command': 'npx'}}, {'custom': '/usr/bin/npx'}, tmp_path, tmp_path)


def test_missing_npx_installs_only_launcher_links(tmp_path, monkeypatch):
    node = tmp_path / 'mcp/node/bin/node'
    links = []
    monkeypatch.setattr(installer, 'install_node', lambda base: node)
    monkeypatch.setattr(installer.os, 'chmod', lambda *a: None)
    monkeypatch.setattr(installer, 'link_tool', lambda target, link: links.append((target, link)))
    installer.prepare_launchers({'custom': {'command': 'npx'}}, {'custom': None}, tmp_path / 'mcp', tmp_path)
    assert {link.name for target, link in links} == {'node', 'npm', 'npx'}


def test_missing_uvx_installs_isolated_uv_then_links(tmp_path, monkeypatch):
    commands, links = [], []
    monkeypatch.setattr(installer, 'run', lambda args, **kw: commands.append(list(map(str, args))))
    monkeypatch.setattr(installer, 'link_tool', lambda target, link: links.append((target, link)))
    installer.prepare_launchers({'custom': {'command': 'uvx'}}, {'custom': None}, tmp_path / 'mcp', tmp_path)
    assert commands[0][1:3] == ['-m', 'venv']
    assert commands[1][-4:] == ['-m', 'pip', 'install', 'uv']
    assert {link.name for target, link in links} == {'uv', 'uvx'}


def test_probe_uses_existing_boundary_and_preserves_config_and_credentials(tmp_path, monkeypatch, capsys):
    from perfsage.workbench import agent_mcp
    value = {'assistant_model': {'api_key': 'provider-secret'}, 'agent_chat': {'mcp_servers': {
        'my_tools': {'command': 'npx', 'args': ['-y', '@company/my-tools', '--key', 'arg-secret'],
                     'read_only': True, 'allowed_tools': ['my_read_tool'], 'env': {'KEY': '${MY_KEY}'}}}}}
    config = tmp_path / 'deployment.json'
    original = json.dumps(value).encode()
    config.write_bytes(original)
    seen = []
    @asynccontextmanager
    async def tools(servers,**kwargs):
        seen.append(servers)
        yield [('my_tools', object(), 20)]
    monkeypatch.setattr(agent_mcp, 'tools_for_turn', tools)
    monkeypatch.setattr('perfsage.workbench.agent_filesystem.verify_isolation',lambda:'controlled-test-probe')
    monkeypatch.setattr(sys, 'argv', ['probe', str(config), 'initialize', '600'])
    exec(installer.PROBE, {})
    server = seen[0]['my_tools']
    assert server['args'] == value['agent_chat']['mcp_servers']['my_tools']['args']
    assert server['allowed_tools'] == ['my_read_tool']
    assert server['env']['KEY'] == '${MY_KEY}'
    assert config.read_bytes() == original
    output = capsys.readouterr().out
    assert 'my_tools: initialized' in output
    assert 'arg-secret' not in output and 'provider-secret' not in output


def test_transient_service_copies_environment_files_and_bounds_child_cleanup():
    properties = {'User': 'perfsage', 'Group': 'perfsage', 'Environment': 'PATH=/service/tools:/usr/bin HOME=/service/data',
                  'WorkingDirectory': '/service/data', 'UMask': '0077'}
    unit = 'EnvironmentFile=-/old\nEnvironmentFile=\nEnvironmentFile=-"/private config/model.env"\n'
    args = installer.transient_command(properties, unit, '/release/venv/bin/python', '/config.json', 'initialize', 1200, 600)
    assert '--property=Environment=PATH=/service/tools:/usr/bin HOME=/service/data' in args
    assert '--property=EnvironmentFile=-/private config/model.env' in args
    assert '--property=EnvironmentFile=-/old' not in args
    assert '--property=User=perfsage' in args
    assert '--property=KillMode=control-group' in args
    assert '--property=TimeoutStopSec=5' in args
    assert '--property=RuntimeMaxSec=1210' in args
    assert args[-1] == '600'


@pytest.mark.parametrize('outcome', ['probe_failed', 'config_changed', 'success'])
def test_main_never_changes_configuration_and_restarts_only_after_success(tmp_path, monkeypatch, outcome):
    config = tmp_path / 'private deployment.json'
    original = b'{"agent_chat":{"enabled":false,"mcp_servers":{"custom":{"command":"uvx","args":["my-package"],"read_only":true}}}}'
    config.write_bytes(original)
    python = tmp_path / 'active release/venv/bin/python'
    python.parent.mkdir(parents=True)
    python.touch()
    commands = []
    def run(args, **kwargs):
        commands.append(args)
        if args[:2] == ['systemctl', 'cat']:
            return subprocess.CompletedProcess(args, 0, stdout='ExecStart="' + str(python) + '" -m perfsage.workbench.cli serve --deployment "' + str(config) + '"')
        if args[:2] == ['systemctl', 'show']:
            return subprocess.CompletedProcess(args, 0, stdout='User=perfsage\nEnvironment=PATH=/service/tools:/usr/bin\n')
        if args[0] == 'systemd-run':
            if args[-2] == 'resolve':
                return subprocess.CompletedProcess(args, 0, stdout='{"custom":"/service/tools/uvx"}')
            if outcome == 'probe_failed':
                raise subprocess.CalledProcessError(1, args)
            if outcome == 'config_changed':
                config.write_bytes(original + b'\n')
        return subprocess.CompletedProcess(args, 0)
    monkeypatch.setattr(installer, 'run', run)
    import mcp_sandbox
    monkeypatch.setattr(mcp_sandbox,'supported',lambda binary:True)
    monkeypatch.setattr(installer.os, 'geteuid', lambda: 0, raising=False)
    monkeypatch.setattr(installer.shutil, 'which', lambda name: '/usr/bin/' + name)
    monkeypatch.setattr(sys, 'platform', 'linux')
    if outcome == 'probe_failed':
        with pytest.raises(subprocess.CalledProcessError):
            installer.main(['--project', str(tmp_path), '--restart'])
        assert not any(command[:2] == ['systemctl', 'restart'] for command in commands)
    elif outcome == 'config_changed':
        with pytest.raises(ValueError, match='Deployment changed'):
            installer.main(['--project', str(tmp_path), '--restart'])
        assert not any(command[:2] == ['systemctl', 'restart'] for command in commands)
    else:
        installer.main(['--project', str(tmp_path), '--restart'])
        assert any(command[:2] == ['systemctl', 'restart'] for command in commands)
    assert config.read_bytes() == original + (b'\n' if outcome == 'config_changed' else b'')
    assert not list(tmp_path.rglob('*.before-mcp-*'))
    assert not list(tmp_path.rglob('*.config.json'))


def test_windows_paths_fail_before_installation():
    with pytest.raises(ValueError, match='Windows command'):
        installer.stdio_servers({'agent_chat': {'mcp_servers': {'custom': {'command': 'G:\\tools\\node.exe'}}}})


def test_existing_tool_file_is_not_overwritten(tmp_path):
    existing = tmp_path / 'uvx'
    existing.write_bytes(b'existing private tool')
    with pytest.raises(ValueError, match='refusing to replace'):
        installer.link_tool(tmp_path / 'new-uvx', existing)
    assert existing.read_bytes() == b'existing private tool'
