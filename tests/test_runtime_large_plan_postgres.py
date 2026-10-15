"""Identical large-plan contracts on PostgreSQL, when explicitly configured."""
import inspect
import pytest
from test_runtime_postgres import repository
import test_runtime_large_plan as scenarios


@pytest.mark.parametrize('scenario',[value for name,value in vars(scenarios).items()
    if name.startswith('test_') and callable(value) and set(inspect.signature(value).parameters)<={'repository','monkeypatch'}],
    ids=lambda value:value.__name__)
def test_large_plan_contract(repository,monkeypatch,scenario):
    arguments={'repository':repository}
    if 'monkeypatch' in inspect.signature(scenario).parameters:arguments['monkeypatch']=monkeypatch
    scenario(**arguments)
