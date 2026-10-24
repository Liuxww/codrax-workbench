"""Old-bwrap reproduction and managed dependency preparation; no Linux kernel claim."""
import asyncio
from contextlib import contextmanager
import hashlib
import importlib.util
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from perfsage.workbench import agent_filesystem as fs,agent_mcp
from perfsage.workbench.contracts import WorkbenchError

spec=importlib.util.spec_from_file_location('sandbox_compat',Path(__file__).resolve().parents[1]/'deploy/workbench-linux/mcp_sandbox.py')
sandbox=importlib.util.module_from_spec(spec);spec.loader.exec_module(sandbox)


def test_old_bwrap_fails_before_cache_or_mcp_creation(monkeypatch,tmp_path,caplog):
    monkeypatch.setattr(fs.sys,'platform','linux')
    monkeypatch.setattr(fs,'_bwrap_program',lambda:'/usr/bin/bwrap')
    monkeypatch.setattr(fs.Path,'home',classmethod(lambda cls:tmp_path/'unused-home'))
    monkeypatch.setattr(fs.subprocess,'run',lambda *args,**kwargs:SimpleNamespace(stdout='--unshare-user --cap-drop'))
    with pytest.raises(WorkbenchError) as caught:
        with fs.isolated_stdio({'command':'private-command','args':[]}):pytest.fail('MCP launched with old bwrap')
    assert caught.value.code=='agent_mcp_sandbox_incompatible'
    assert '--disable-userns' in caplog.text
    assert '/usr/bin/bwrap' not in caught.value.message
    assert not (tmp_path/'unused-home').exists()


def test_runtime_prefers_managed_binary_and_accepts_required_capabilities(monkeypatch,tmp_path):
    candidate=tmp_path/'runtime/tools'/fs._sandbox_requirements()['launcher']
    candidate.parent.mkdir(parents=True);candidate.write_text('managed binary')
    monkeypatch.setattr(fs,'source_roots',lambda:[tmp_path])
    monkeypatch.setattr(fs.shutil,'which',lambda name:'/usr/bin/bwrap')
    monkeypatch.setattr(fs.subprocess,'run',lambda *args,**kwargs:SimpleNamespace(stdout=' '.join(fs._sandbox_requirements()['required_options'])))
    assert fs._bwrap_program()==str(candidate)
    fs._require_bwrap(str(candidate))


def test_kernel_failure_is_reported_before_sdk_or_configured_program(monkeypatch,caplog):
    import anyio
    @contextmanager
    def isolated(*args):yield '/trusted/bwrap',['--disable-userns','--','private-command','private-token']
    monkeypatch.setattr(agent_mcp,'isolated_stdio',isolated)
    async def failed(args,**kwargs):
        assert args==['/trusted/bwrap','--disable-userns','--','/bin/true']
        return SimpleNamespace(returncode=1,stderr=b'bwrap: Creating new namespace failed: Operation not permitted')
    monkeypatch.setattr(anyio,'run_process',failed)
    async def run():
        async with agent_mcp._stdio_tools({'command':'private-command','args':['private-token']}):pytest.fail('SDK launched')
    with pytest.raises(WorkbenchError) as caught:asyncio.run(run())
    assert caught.value.code=='agent_mcp_sandbox_start_failed'
    assert 'Operation not permitted' in caplog.text
    assert 'private-token' not in caplog.text+caught.value.message


@pytest.mark.parametrize('upgrade_works',[True,False])
def test_existing_old_binary_is_upgraded_or_replaced_without_config_mutation(monkeypatch,tmp_path,upgrade_works):
    config=tmp_path/'deployment.json';config.write_text('{"agent_chat":{"enabled":true,"mcp_servers":{"custom":{}}}}')
    original=config.read_bytes();calls=[];managed=[]
    monkeypatch.setattr(sandbox.shutil,'which',lambda name:'/usr/bin/'+name if name in ('bwrap','apt-get') else None)
    monkeypatch.setattr(sandbox,'supported',lambda binary:bool(calls) and upgrade_works)
    monkeypatch.setattr(sandbox,'install_managed',lambda *args:managed.append(args))
    sandbox.ensure(config,lambda args,env:calls.append(args),{},project=tmp_path)
    assert calls==[['apt-get','update'],['apt-get','install','-y','bubblewrap']]
    assert bool(managed)==(not upgrade_works)
    assert config.read_bytes()==original


@pytest.mark.parametrize('valid',[True,False])
def test_offline_archive_is_verified_before_extraction(tmp_path,valid):
    archive=tmp_path/'bubblewrap.tar.xz';archive.write_bytes(b'synthetic source archive')
    policy={'archive':archive.name,'sha256':hashlib.sha256(archive.read_bytes()).hexdigest() if valid else '0'*64}
    target=tmp_path/'copied.tar.xz'
    if valid:
        sandbox.prepare_archive(policy,target,tmp_path)
        assert target.read_bytes()==archive.read_bytes()
    else:
        with pytest.raises(ValueError,match='SHA256 mismatch'):sandbox.prepare_archive(policy,target,tmp_path)
    assert not (tmp_path/'source').exists()


def test_missing_offline_source_does_not_download(tmp_path,monkeypatch):
    monkeypatch.setattr(sandbox,'urlopen',lambda *args,**kwargs:pytest.fail('offline network attempt'))
    with pytest.raises(ValueError,match='Offline sandbox source missing'):
        sandbox.prepare_archive({'archive':'missing.tar.xz'},tmp_path/'target',tmp_path)


@pytest.mark.skipif(__import__('sys').platform=='win32',reason='Publishing Unix symlinks needs Linux; build is still simulated')
def test_managed_build_publishes_only_after_capability_check(tmp_path,monkeypatch):
    monkeypatch.setattr(sandbox,'build_prerequisites',lambda:True)
    monkeypatch.setattr(sandbox,'prepare_archive',lambda policy,target,wheelhouse:target.write_bytes(b'verified'))
    monkeypatch.setattr(sandbox,'supported',lambda binary:Path(binary).is_file())
    calls=[]
    def runner(args,env):
        calls.append(args)
        if args[0]=='ninja':
            build=Path(args[2]);build.mkdir();(build/'bwrap').write_bytes(b'simulated compiled executable')
    result=sandbox.install_managed(tmp_path,runner,{},None)
    assert result.is_symlink() and result.resolve().name=='bwrap'
    assert result.resolve().is_relative_to(tmp_path/'runtime/tools')
    assert result.stat().st_mode & 0o7777==0o755
    assert not list((tmp_path/'runtime/build').iterdir())
    sandbox.install_managed(tmp_path,lambda *args:pytest.fail('unnecessary rebuild'),{},None)


def test_failed_build_never_publishes_launcher(tmp_path,monkeypatch):
    monkeypatch.setattr(sandbox,'build_prerequisites',lambda:True)
    monkeypatch.setattr(sandbox,'supported',lambda binary:False)
    monkeypatch.setattr(sandbox,'prepare_archive',lambda *args:None)
    def failed(*args):raise subprocess.CalledProcessError(1,['tar'])
    with pytest.raises(subprocess.CalledProcessError):sandbox.install_managed(tmp_path,failed,{},None)
    assert not (tmp_path/'runtime/tools'/sandbox.requirements()['launcher']).exists()
    assert not list((tmp_path/'runtime/build').iterdir())


def test_unowned_launcher_is_preserved(tmp_path):
    launcher=tmp_path/'runtime/tools'/sandbox.requirements()['launcher']
    launcher.parent.mkdir(parents=True);launcher.write_text('existing unrelated tool')
    with pytest.raises(ValueError,match='unowned'):sandbox.install_managed(tmp_path,lambda *args:pytest.fail('build before ownership check'),{},None)
    assert launcher.read_text()=='existing unrelated tool'
