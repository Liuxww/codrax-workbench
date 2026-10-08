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
