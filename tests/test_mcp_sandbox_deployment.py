"""Update prerequisite failures never authorize a service stop or config rewrite."""
import json
from pathlib import Path
import importlib.util

import pytest

spec=importlib.util.spec_from_file_location('sandbox_deployment',Path(__file__).resolve().parents[1]/'deploy/workbench-linux/mcp_sandbox.py')
sandbox=importlib.util.module_from_spec(spec);spec.loader.exec_module(sandbox)


@pytest.mark.parametrize('manager',['apt-get','dnf','yum'])
def test_package_manager_installs_missing_sandbox_without_touching_config(tmp_path,monkeypatch,manager):
    config=tmp_path/'deployment.json';config.write_text(json.dumps({'agent_chat':{'enabled':True,'mcp_servers':{'custom':{'command':'custom','args':[]}}}}))
    original=config.read_bytes();calls=[]
    monkeypatch.setattr(sandbox.shutil,'which',lambda name:'/usr/bin/'+name if name==manager else None)
    monkeypatch.setattr(sandbox,'supported',lambda binary:bool(calls))
    sandbox.ensure(config,lambda args,env:calls.append(args),{})
    assert any('bubblewrap' in args for args in calls)
    assert not any('systemctl' in args for args in calls)
    assert config.read_bytes()==original


def test_install_failure_stops_preparation_without_service_mutation(tmp_path,monkeypatch):
    config=tmp_path/'deployment.json';config.write_text('{"agent_chat":{"enabled":true,"mcp_servers":{"mcp":{}}}}')
    monkeypatch.setattr(sandbox.shutil,'which',lambda name:'/usr/bin/apt-get' if name=='apt-get' else None)
    calls=[]
    def failed(args,env):calls.append(args);raise RuntimeError('OS package install failed')
    with pytest.raises(RuntimeError):sandbox.ensure(config,failed,{})
    assert calls==[['apt-get','update']]


def test_preflight_uses_service_identity_privilege_policy_and_existing_config(tmp_path):
    config=tmp_path/'deployment.json';config.write_text('{"agent_chat":{"enabled":true,"mcp_servers":{"mcp":{"command":"custom"}}}}')
    calls=[]
    sandbox.verify(config,tmp_path,tmp_path/'candidate',tmp_path/'scratch',lambda args,env:calls.append(args),{})
    args=calls[0]
    assert '--property=User=perfsage' in args and '--property=NoNewPrivileges=yes' in args
    assert '--property=KillMode=control-group' in args
    assert str(config)==args[-1] and 'install_mcp.py' in args[-2]
    assert not any('systemctl' in call for call in calls)


def test_no_configured_mcp_does_not_install_or_probe(tmp_path):
    missing=tmp_path/'none.json'
    def forbidden(*args):pytest.fail('unnecessary dependency work')
    sandbox.ensure(missing,forbidden,{})
    sandbox.verify(missing,tmp_path,tmp_path,tmp_path,forbidden,{})
