"""Run identical dispatch-index contracts against PostgreSQL."""
import inspect
import pytest
from test_runtime_postgres import repository
import test_runtime_dispatch_index as dispatch


@pytest.mark.parametrize('scenario',[value for name,value in vars(dispatch).items()
    if name.startswith('test_') and callable(value)],ids=lambda value:value.__name__)
def test_dispatch_contract(repository,monkeypatch,scenario):
    arguments={'repository':repository}
    if 'monkeypatch' in inspect.signature(scenario).parameters:arguments['monkeypatch']=monkeypatch
    scenario(**arguments)
