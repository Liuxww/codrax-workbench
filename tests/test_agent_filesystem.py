"""Capability/profile checks here; real kernel acceptance is Linux-only."""
import asyncio
import json
from pathlib import Path
import sys

import pytest

from perfsage.workbench import agent_filesystem as fs,agent_mcp
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.agent_trace_sources import get_trace_source,trace_grants
from test_agent_trace_sources import admitted_trace
from test_workbench_app import service


def test_unsupported_os_fails_before_mcp_start(monkeypatch):
    monkeypatch.setattr(fs.sys,'platform','win32')
    with pytest.raises(WorkbenchError) as caught:
        with fs.isolated_stdio(dict(command='python',args=[])):pytest.fail('unisolated MCP was exposed')
    assert caught.value.code=='agent_mcp_sandbox_unavailable'


def test_missing_bwrap_fails_closed(monkeypatch,tmp_path):
    monkeypatch.setattr(fs.sys,'platform','linux')
    monkeypatch.setattr(fs.shutil,'which',lambda name:None)
    with pytest.raises(WorkbenchError):fs.sandbox_arguments(dict(command='python',args=[]),tmp_path)


def test_permission_probe_rejects_an_unsandboxed_negative_control(monkeypatch,caplog):
    from contextlib import contextmanager
    @contextmanager
    def unsandboxed(server,*args):yield server['command'],server['args']
    monkeypatch.setattr(fs,'isolated_stdio',unsandboxed)
    with pytest.raises(WorkbenchError) as caught:fs.verify_isolation()
    assert caught.value.code=='agent_mcp_sandbox_unavailable'
    assert 'source read unexpectedly succeeded' in caplog.text
    assert 'SyntaxError' not in caplog.text


def test_empty_filesystem_only_mounts_dependencies_and_exact_grants(monkeypatch,tmp_path):
    monkeypatch.setattr(fs.sys,'platform','linux')
    monkeypatch.setattr(fs.shutil,'which',lambda name:str(tmp_path/'bwrap') if name=='bwrap' else name)
    trace=tmp_path/'source.ftrace';trace.write_bytes(b'only this file')
    _,args=fs.sandbox_arguments(dict(command='python',args=[],cwd=str(tmp_path)),tmp_path/'scratch',
        trace_paths=[dict(path=str(trace),pinned_source='/proc/123/fd/7')])
    mounts=[args[index+1:index+3] for index,value in enumerate(args) if value in ('--bind','--ro-bind')]
    assert ['/','/'] not in mounts
    assert [str(tmp_path),str(tmp_path)] not in mounts
    assert ['/proc/123/fd/7',str(trace)] in mounts
    assert not any(pair[0] in ('/etc','/home','/root','/run','/var/log') for pair in mounts)
    assert '--unshare-pid' in args and '--disable-userns' in args
    assert 'ALL' in args


def test_python_inline_probe_target_is_data_not_a_runtime_script(monkeypatch,tmp_path):
    monkeypatch.setattr(fs.sys,'platform','linux')
    monkeypatch.setattr(fs.shutil,'which',lambda name:str(tmp_path/'bwrap') if name=='bwrap' else sys.executable)
    private=str(Path(fs.__file__).resolve())
    original=['-B','-c','pass',private]
    _,args=fs.sandbox_arguments(dict(command=sys.executable,args=original,cwd=str(tmp_path)),tmp_path/'scratch')
    assert args[args.index('--')+2:]==original
    assert not any(args[index+2]==private for index,value in enumerate(args) if value=='--ro-bind')


@pytest.mark.parametrize(('command','arguments','expected'),[
    ('python3',['-B','-c','pass','private.py'],None),
    ('python3',['-Iucpass','private.py'],None),
    ('python3',['-m','package','private.py'],None),
    ('python3',['-X','dev','-Wignore','server.py','payload.py'],3),
    ('python3',['--','server.py','-c','payload.py'],1),
    ('python3',['-','payload.py'],None),
    ('node',['--eval=process.exit(0)','private.js'],None),
    ('node',['-e','process.exit(0)','private.js'],None),
    ('node',['-r','package','--no-warnings','server.js','payload.js'],3),
    ('npx',['custom-mcp','private.py'],None),
    ('python3',['--unknown-mode','private.py'],None),
])
def test_only_interpreter_entry_operand_can_grant_a_file(command,arguments,expected):
    assert fs._script_index(command,arguments)==expected


@pytest.mark.parametrize(('interpreter','entry'),[('python3','server.py'),('node','server.cjs')])
def test_entry_file_is_mounted_but_payload_file_stays_ungranted(monkeypatch,tmp_path,interpreter,entry):
    monkeypatch.setattr(fs.sys,'platform','linux')
    monkeypatch.setattr(fs.shutil,'which',lambda name:str(tmp_path/'bwrap') if name=='bwrap' else interpreter)
    program=tmp_path/entry;program.write_text('runtime entry')
    payload=tmp_path/'unrelated.py';payload.write_text('not an authorized runtime file')
    _,args=fs.sandbox_arguments(dict(command=interpreter,args=[entry,str(payload)],cwd=str(tmp_path)),tmp_path/'scratch')
    targets=[args[index+2] for index,value in enumerate(args) if value=='--ro-bind']
    assert str(program) in targets and str(payload) not in targets
    assert args[-2:]==[str(program),str(payload)]


def test_real_source_entry_remains_forbidden_with_step_diagnostic(monkeypatch,tmp_path,caplog):
    monkeypatch.setattr(fs.sys,'platform','linux')
    monkeypatch.setattr(fs.shutil,'which',lambda name:str(tmp_path/'bwrap') if name=='bwrap' else sys.executable)
    with pytest.raises(WorkbenchError) as caught:
        fs.sandbox_arguments(dict(command=sys.executable,args=[str(Path(fs.__file__))],cwd=str(tmp_path)),tmp_path/'scratch')
    assert caught.value.code=='agent_source_forbidden'
    assert 'operation=mcp_script' in caplog.text


def test_permission_probe_reaches_subprocess_without_granting_negative_targets(monkeypatch,tmp_path):
    from types import SimpleNamespace
    monkeypatch.setattr(fs.sys,'platform','linux')
    monkeypatch.setattr(fs.shutil,'which',lambda name:str(tmp_path/'bwrap') if name=='bwrap' else sys.executable)
    monkeypatch.setattr(fs.Path,'home',classmethod(lambda cls:tmp_path/'home'))
    observed=[]
    def controlled_run(arguments,**kwargs):
        if arguments[-1]=='--help':return SimpleNamespace(stdout=' '.join(fs._sandbox_requirements()['required_options']))
        observed.append(arguments)
        program=arguments[arguments.index('--')+1:]
        assert program[1:3]==['-B','-c']
        compile(program[3],'<permission-probe>','exec')
        targets=[arguments[index+2] for index,value in enumerate(arguments) if value=='--ro-bind']
        assert program[4] not in targets and program[6] not in targets
        assert program[5] in targets
        return SimpleNamespace(returncode=0,stdout='controlled permission plan',stderr='')
    monkeypatch.setattr(fs.subprocess,'run',controlled_run)
    assert fs.verify_isolation()=='controlled permission plan'
    assert len(observed)==1


@pytest.mark.parametrize('python_venv',[False,True])
def test_runtime_launch_keeps_python_prefix_and_node_relative_imports(monkeypatch,tmp_path,python_venv):
    monkeypatch.setattr(fs.sys,'platform','linux')
    root=tmp_path/'runtime';(root/'bin').mkdir(parents=True)
    real=root/'lib/node_modules/npm/bin/npx-cli.js';real.parent.mkdir(parents=True);real.write_text('runtime entrypoint')
    (root/'bin/node').touch()
    if python_venv:
        (root/'pyvenv.cfg').touch();alias=root/'bin/python';alias.touch()
    else:
        alias=tmp_path/'launchers/npx';alias.parent.mkdir();alias.touch()
    original=fs.Path.resolve
    monkeypatch.setattr(fs.Path,'resolve',lambda path,*args,**kwargs:real if path==alias else original(path,*args,**kwargs))
    monkeypatch.setattr(fs.shutil,'which',lambda name:str(tmp_path/'bwrap') if name=='bwrap' else str(alias))
    _,args=fs.sandbox_arguments(dict(command='configured',args=[],cwd=str(tmp_path)),tmp_path/'scratch')
    assert args[args.index('--')+1]==str(alias if python_venv else real)


def test_code_disguised_as_registered_trace_is_denied_before_hashing(service,monkeypatch):
    store,accepted,_,_=admitted_trace(service)
    with store.db(write=True) as db:
        manifest=json.loads(db.execute('SELECT manifest FROM datasets WHERE id=?',(accepted['id'],)).fetchone()[0])
        manifest['entries'][0]['path']=str(Path(fs.__file__))
        db.execute('UPDATE datasets SET manifest=? WHERE id=?',(json.dumps(manifest),accepted['id']))
    monkeypatch.setattr('perfsage.workbench.inputs.validate_manifest_entry',lambda *args:pytest.fail('source file reached the reader'))
    with pytest.raises(WorkbenchError) as caught:get_trace_source(store,lambda *args:None,accepted['asset_id'])
    assert caught.value.code=='agent_source_forbidden'


def test_grants_are_request_selected_files_not_model_paths(service):
    store,accepted,path,_=admitted_trace(service)
    assert trace_grants(store,lambda *args:None,[])=={}
    grants=trace_grants(store,lambda *args:None,[accepted['id']])
    assert set(grants)=={accepted['asset_id']}
    assert grants[accepted['asset_id']]['path']==str(path.absolute())
    assert grants[accepted['asset_id']]['fingerprint']


def test_grant_budget_rejects_before_reading_any_files(service,monkeypatch):
    store,accepted,_,_=admitted_trace(service)
    with store.db(write=True) as db:
        for index in range(32):
            db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,sha256,size,side,kind) '
                       'SELECT ?,dataset_id,project_id,name,storage_path,sha256,size,side,kind FROM assets WHERE id=?',
                       ('extra-'+str(index),accepted['asset_id']))
    monkeypatch.setattr('perfsage.workbench.agent_trace_sources.get_trace_source',lambda *args,**kwargs:pytest.fail('over-budget grant read a file'))
    with pytest.raises(WorkbenchError) as caught:trace_grants(store,lambda *args:None,[accepted['id']])
    assert caught.value.code=='agent_trace_scope_exceeded'


def test_client_cannot_supply_host_file_grants(service):
    from fastapi.testclient import TestClient
    app,*_=service
    with TestClient(app) as client:
        login=client.post('/api/workbench/v1/login',json={'username':'analyst','password':'synthetic-password-1234'},headers={'Origin':'http://testserver'}).json()
        response=client.post('/api/workbench/v1/agent/chat',json={'message':'你好','trace_paths':['/etc/shadow']},
            headers={'Origin':'http://testserver','X-CSRF-Token':login['csrf']})
        assert response.status_code==422


def test_per_turn_cache_writes_do_not_persist_and_changed_file_is_not_granted(monkeypatch,tmp_path):
    from perfsage.source_identity import fingerprint
    monkeypatch.setattr(fs.sys,'platform','linux')
    monkeypatch.setattr(fs,'_require_bwrap',lambda binary:None)
    monkeypatch.setattr(fs.shutil,'which',lambda name:str(tmp_path/'bwrap') if name=='bwrap' else name)
    monkeypatch.setattr(fs.Path,'home',classmethod(lambda cls:tmp_path/'home'))
    cache=tmp_path/'home/.cache/codrax-mcp';cache.mkdir(parents=True)
    (cache/'dependency').write_text('installed runtime')
    with fs.isolated_stdio(dict(command='synthetic',args=[],cwd=str(tmp_path))) as (_,args):
        pairs=[args[index+1:index+3] for index,value in enumerate(args) if value=='--bind']
        clone=Path(next(src for src,dst in pairs if dst==str(cache)))
        assert (clone/'dependency').read_text()=='installed runtime'
        (clone/'user-data').write_text('must not cross turns')
    assert not clone.exists() and not (cache/'user-data').exists()
    trace=tmp_path/'source.ftrace';trace.write_bytes(b'original')
    grant=dict(path=str(trace),fingerprint=fingerprint(trace.stat()))
    trace.write_bytes(b'changed file')
    with pytest.raises(WorkbenchError) as caught:
        with fs.isolated_stdio(dict(command='synthetic',args=[],cwd=str(tmp_path)),[grant]):pytest.fail('changed Trace granted')
    assert caught.value.code=='input_changed'


def test_source_roots_are_not_assistant_directory_capabilities(service):
    from perfsage.workbench.assistant_actions import resource_context
    app,_,_,project,_=service
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',
            ('source-private',project['id'],str(fs.source_roots()[0]),'source'))
    assert 'source-private' not in {row['id'] for row in resource_context(app.state.store)['roots']}


@pytest.mark.skipif(sys.platform!='linux',reason='Actual bubblewrap permission proof must run on Linux')
def test_actual_kernel_source_and_unrelated_file_denial_with_trace_read():
    assert fs.verify_isolation()=='source-denied unrelated-denied trace-readable'
