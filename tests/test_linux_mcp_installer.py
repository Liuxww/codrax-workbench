"""Portable failure checks; actual service-account MCP probing runs on Linux."""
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


def test_config_update_preserves_model_secrets_and_other_mcp_servers(tmp_path):
    original = dict(assistant_model=dict(api_key='private-value'),
                    agent_chat=dict(enabled=False, mcp_servers=dict(other=dict(url='https://example.test/mcp'))))
    server = installer.filesystem_server(tmp_path, tmp_path / 'docs with spaces')
    candidate = installer.configured(original, server)
    assert candidate['assistant_model'] == original['assistant_model']
    assert candidate['agent_chat']['mcp_servers']['other'] == original['agent_chat']['mcp_servers']['other']
    assert candidate['agent_chat']['enabled'] is True
    assert original['agent_chat']['enabled'] is False
    assert 'filesystem' not in original['agent_chat']['mcp_servers']
    assert server['args'][1] == str(tmp_path / 'docs with spaces')
    assert set(server['allowed_tools']) == set(installer.TOOLS)


def test_full_mcp_configuration_is_not_silently_truncated(tmp_path):
    with pytest.raises(ValueError, match='Four MCP servers'):
        installer.configured({'agent_chat': {'mcp_servers': {str(i): {} for i in range(4)}}}, {})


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


def test_uses_active_release_python_with_spaces(tmp_path):
    python = tmp_path / 'runtime/releases/fixed generation/venv/bin/python'
    assert installer.service_python('ExecStart="' + str(python) + '" -m perfsage.workbench.cli serve') == python
    with pytest.raises(ValueError, match='codrax Python module'):
        installer.service_python('ExecStart=/usr/bin/other-service')


def test_config_backup_is_exact_and_concurrent_edits_are_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(installer.os, 'chown', lambda *a: None, raising=False)
    config = tmp_path / 'deployment.json'
    original = b'{"assistant_model":{"api_key":"secret"}}\n'
    config.write_bytes(original)
    backup = installer.apply_config(config, {'new': True}, original)
    assert backup.read_bytes() == original
    assert json.loads(config.read_text()) == {'new': True}
    with pytest.raises(ValueError, match='changed during installation'):
        installer.apply_config(config, {}, original)
    assert json.loads(config.read_text()) == {'new': True}


@pytest.mark.parametrize('probe_fails', [True, False])
def test_apply_and_restart_require_successful_service_user_handshake(tmp_path, monkeypatch, probe_fails):
    config = tmp_path / 'runtime/config/deployment.json'
    config.parent.mkdir(parents=True)
    original = b'{"agent_chat":{"enabled":false}}'
    config.write_bytes(original)
    python = tmp_path / 'runtime/venv/bin/python'
    python.parent.mkdir(parents=True)
    python.touch()
    commands = []
    def run(args, **kwargs):
        commands.append(args)
        if args[:2] == ['systemctl', 'cat']:
            return subprocess.CompletedProcess(args, 0, stdout='ExecStart="' + str(python) + '" -m perfsage.workbench.cli serve')
        if args[:2] == ['systemctl', 'show']:
            return subprocess.CompletedProcess(args, 0, stdout='perfsage\n')
        if args[0] == 'runuser':
            assert args[1:4] == ['-u', 'perfsage', '--']
            if probe_fails:
                raise subprocess.CalledProcessError(1, args)
        return subprocess.CompletedProcess(args, 0)
    monkeypatch.setattr(installer, 'run', run)
    monkeypatch.setattr(installer, 'install_node', lambda base: base / 'node/bin/node')
    monkeypatch.setattr(installer.os, 'chmod', lambda *a: None)
    monkeypatch.setattr(installer.os, 'chown', lambda *a: None, raising=False)
    monkeypatch.setattr(installer.os, 'geteuid', lambda: 0, raising=False)
    monkeypatch.setattr(installer.shutil, 'which', lambda name: '/usr/bin/' + name)
    # Patch only after constructing native Windows paths; pathlib still uses the host implementation.
    monkeypatch.setattr(sys, 'platform', 'linux')
    if probe_fails:
        with pytest.raises(subprocess.CalledProcessError):
            installer.main(['--project', str(tmp_path), '--apply', '--restart'])
        assert config.read_bytes() == original
        assert not any(command[:2] == ['systemctl', 'restart'] for command in commands)
        assert not list(config.parent.glob('*.before-mcp-*'))
    else:
        installer.main(['--project', str(tmp_path), '--apply', '--restart'])
        assert json.loads(config.read_text())['agent_chat']['mcp_servers']['filesystem']['read_only'] is True
        assert next(config.parent.glob('*.before-mcp-*')).read_bytes() == original
        probe_index = next(i for i, command in enumerate(commands) if command[0] == 'runuser')
        restart_index = next(i for i, command in enumerate(commands) if command[:2] == ['systemctl', 'restart'])
        assert probe_index < restart_index
