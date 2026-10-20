"""Population authority contracts against an explicit PostgreSQL fixture."""
import inspect
import pytest
from test_runtime_postgres import repository
import test_runtime_population_snapshot as scenarios


@pytest.mark.parametrize('scenario',[value for name,value in vars(scenarios).items()
    if name.startswith('test_') and callable(value)],ids=lambda value:value.__name__)
def test_population_contract(repository,monkeypatch,scenario):
    values={'repository':repository}
    if 'monkeypatch' in inspect.signature(scenario).parameters:values['monkeypatch']=monkeypatch
    scenario(**values)
