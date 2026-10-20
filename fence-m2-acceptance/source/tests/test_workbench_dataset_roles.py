import pytest
from perfsage.workbench.dataset_roles import apply_role, validate_roles
from perfsage.workbench.contracts import WorkbenchError


def test_dataset_roles_are_analysis_local_and_do_not_mutate_input():
    entry={'side':'target','path':'test.ftrace'}
    request={'dataset_roles':{'data':'baseline'}}
    assert apply_role(entry,request,'data')['side']=='baseline'
    assert entry['side']=='target'
    assert apply_role(entry,{},'data')==entry


@pytest.mark.parametrize('roles',[{'a':'other'},{'b':'target'},{'a':'baseline'},[],{'a':'target','b':'baseline'}])
def test_invalid_roles_are_rejected(roles):
    with pytest.raises(WorkbenchError):validate_roles(roles,['a'])


def test_complete_comparison_roles_are_accepted():
    roles={'a':'target','b':'baseline'}
    assert validate_roles(roles,['a','b'])==roles


def test_frozen_input_validates_original_role_before_task_projection(tmp_path,monkeypatch):
    import json
    import sqlite3
    from contextlib import contextmanager
    from perfsage.workbench.worker import frozen_inputs
    from perfsage.workbench import inputs
    path=tmp_path/'test.ftrace';path.write_text('test')
    entry={'path':str(path),'side':'target'}
    connection=sqlite3.connect(':memory:');connection.row_factory=sqlite3.Row
    connection.execute('CREATE TABLE datasets(id TEXT,project_id TEXT,status TEXT,manifest TEXT)')
    connection.execute('INSERT INTO datasets VALUES(?,?,?,?)',('a','p','ready',json.dumps({'complete':True,'entries':[entry]})))
    class Store:
        @contextmanager
        def db(self):yield connection
    def verify(store,project,original,cancelled):
        assert original['side']=='target'
        return path
    monkeypatch.setattr(inputs,'validate_manifest_entry',verify)
    result=frozen_inputs(Store(),{'project_id':'p','id':'job','attempt':1},
                        {'dataset_ids':['a'],'dataset_roles':{'a':'baseline'}})
    assert result[0]['side']=='baseline'
    assert json.loads(connection.execute('SELECT manifest FROM datasets').fetchone()[0])['entries'][0]['side']=='target'
    connection.close()
