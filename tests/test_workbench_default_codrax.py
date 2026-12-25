import json
from pathlib import Path
import pytest
from perfsage.workbench.cli import basic_profile
from perfsage.workbench.storage import Store,encode
from perfsage.workbench.default_codrax import connect_defaults,require_default_tool
from perfsage.workbench.contracts import WorkbenchError


def read(store):
    with store.db() as db:return dict(db.execute('SELECT * FROM profiles').fetchone())


def test_default_connects_discovered_tool_idempotently_without_invoking(tmp_path):
    store=Store(tmp_path/'service').initialize();basic_profile(store)
    tool=tmp_path/'codrax';tool.write_text('synthetic, not executable')
    assert connect_defaults(store,lambda name:str(tool))==1
    row=read(store);config=json.loads(row['config'])
    assert config['codrax']['enabled'] and config['codrax']['executables'][0]['id']=='Codrax 01'
    assert '{output_json}' in config['codrax']['executables'][0]['args']
    assert connect_defaults(store,lambda name:pytest.fail('existing endpoint takes priority'))==0
    assert read(store)==row
    with store.db() as db:require_default_tool(db,row)
    tool.write_text('synthetic upgrade')
    assert connect_defaults(store,lambda name:None)==1
    assert read(store)['revision']==row['revision']+1


def test_agent_revision_requires_matching_binary_and_never_uses_workbench_commit(tmp_path, monkeypatch):
    import hashlib
    import subprocess
    from perfsage.workbench.default_codrax import agent_versions
    store = Store(tmp_path/'service').initialize()
    basic_profile(store)
    tool = tmp_path/'codrax'
    tool.write_bytes(b'local build')
    connect_defaults(store, executable=str(tool))
    monkeypatch.setattr(subprocess, 'run', lambda args, **kwargs: subprocess.CompletedProcess(
        args, 0, stdout=b'codrax dev (built unknown; revision unknown)\n'))
    manifest = tmp_path/'release.json'
    revision = 'bc12' * 10
    receipt = dict(git_revision='a' * 40, codrax_sha256=hashlib.sha256(tool.read_bytes()).hexdigest())
    manifest.write_text(json.dumps(receipt))
    assert agent_versions(store) == [dict(version='dev', revision=None)]
    manifest.write_text(json.dumps(dict(receipt, codrax_revision=revision)))
    assert agent_versions(store) == [dict(version='dev', revision=revision)]
    tool.write_bytes(b'replacement')
    assert agent_versions(store) == [dict(version='dev', revision=None)]
    manifest.write_text('{')
    assert agent_versions(store) == [dict(version='dev', revision=None)]


def test_preserves_registered_endpoints_and_operator_configuration(tmp_path):
    store=Store(tmp_path/'service').initialize();basic_profile(store)
    tool=tmp_path/'codrax';tool.write_text('synthetic')
    row=read(store);config=json.loads(row['config']);config['workers']=5
    config['codrax'].update(semantic_version='operator-v1',executables=[dict(id='custom',path=str(tool),args=['--request','{request_prompt}','--root-causes-out','{output_json}'])])
    with store.db(write=True) as db:db.execute('UPDATE profiles SET config=?',(encode(config),))
    connect_defaults(store,lambda name:pytest.fail('must not replace registered endpoint'))
    new=json.loads(read(store)['config'])
    assert new['workers']==5 and new['codrax']['semantic_version']=='operator-v1'
    assert new['codrax']['executables'][0]['id']=='custom'
    assert new['codrax']['executables'][0]['args']==config['codrax']['executables'][0]['args']


def test_missing_tool_keeps_history_available_but_rejects_default_admission(tmp_path):
    store=Store(tmp_path).initialize();basic_profile(store)
    assert connect_defaults(store,lambda name:None)==0
    with store.db() as db:
        with pytest.raises(WorkbenchError) as error:require_default_tool(db,read(store))
        assert error.value.code=='codrax_unavailable'
    assert read(store)['revision']==1


def test_removed_registered_tool_does_not_stop_service_initialization(tmp_path):
    store=Store(tmp_path/'service').initialize();basic_profile(store)
    tool=tmp_path/'codrax';tool.write_text('synthetic')
    connect_defaults(store,lambda name:str(tool));tool.unlink()
    assert connect_defaults(store,lambda name:None)==0
    with store.db() as db:
        with pytest.raises(WorkbenchError):require_default_tool(db,read(store))


def test_central_config_replaces_default_endpoints_idempotently(tmp_path):
    store=Store(tmp_path/'service').initialize();basic_profile(store)
    first=tmp_path/'first';first.write_text('synthetic')
    second=tmp_path/'second';second.write_text('synthetic second')
    managed={'enabled':True,'executables':[{'id':'one','path':str(first)},{'id':'two','path':str(second)}]}
    assert connect_defaults(store,configuration=managed)==1
    row=read(store);config=json.loads(row['config'])
    assert [item['id'] for item in config['codrax']['executables']]==['one','two']
    assert config['codrax']['semantic_version'].startswith('codrax-auto-cli/1:')
    assert connect_defaults(store,configuration=managed)==0
    assert read(store)==row
    managed['executables']=managed['executables'][:1]
    assert connect_defaults(store,configuration=managed)==1
    assert read(store)['revision']==row['revision']+1
    with store.db() as db:assert db.execute('SELECT COUNT(*) FROM profiles').fetchone()[0]==1
    assert config['codrax']['executables'][1]['id']=='two'  # Old frozen request data remains intact.


def test_central_config_disabled_and_invalid_do_not_fall_back(tmp_path):
    store=Store(tmp_path/'service').initialize();basic_profile(store)
    tool=tmp_path/'tool';tool.write_text('synthetic')
    connect_defaults(store,lambda name:str(tool))
    row=read(store)
    with pytest.raises(ValueError):
        connect_defaults(store,configuration={'enabled':True,'executables':[{'path':str(tmp_path/'missing')}]})
    assert read(store)==row
    connect_defaults(store,lambda name:pytest.fail('disabled config fell back'),configuration={'enabled':False})
    assert not json.loads(read(store)['config'])['codrax']['enabled']
    with store.db() as db:
        with pytest.raises(WorkbenchError):require_default_tool(db,read(store))


def test_serve_reads_central_file_before_starting_scheduler(tmp_path,monkeypatch):
    monkeypatch.setenv('PERFSAGE_FRAME_MARKER_STATS',str(tmp_path/'marker-statistics.sqlite'))
    from perfsage.workbench.cli import main
    from perfsage.workbench import app,scheduler
    import uvicorn
    store=Store(tmp_path/'service').initialize()
    with store.db(write=True) as db:
        db.execute("INSERT INTO users(id,username,password_hash) VALUES('u','test','unused')")
    tool=tmp_path/'codrax';tool.write_text('synthetic')
    path=tmp_path/'deployment.json'
    path.write_text(json.dumps({'schema':'workbench-deployment/1','allowed_hosts':['127.0.0.1:8765'],
        'allowed_origins':['http://127.0.0.1:8765'],'secure_cookies':False,
        'codrax':{'enabled':True,'executables':[{'id':'central','path':str(tool)}]}}))
    calls=[]
    class Scheduler:
        def __init__(self,*args,**kwargs):pass
        def start(self):
            assert json.loads(read(store)['config'])['codrax']['executables'][0]['id']=='central'
            calls.append('start')
        def stop(self):calls.append('stop')
    def create_app(*args,**kwargs):
        assert 'codrax' not in kwargs
        return object()
    monkeypatch.setattr(scheduler,'Scheduler',Scheduler)
    monkeypatch.setattr(app,'create_app',create_app)
    monkeypatch.setattr(uvicorn,'run',lambda *args,**kwargs:calls.append('serve'))
    main(['--workspace',str(store.root),'serve','--deployment',str(path)])
    first=read(store)
    main(['--workspace',str(store.root),'serve','--deployment',str(path)])
    assert read(store)==first and calls==['start','serve','stop']*2
