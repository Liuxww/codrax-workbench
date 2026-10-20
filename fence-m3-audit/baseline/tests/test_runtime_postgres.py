"""The same authority contracts on an explicit PostgreSQL test database."""
import os
import uuid

import pytest

pytest.importorskip('psycopg')
if not os.environ.get('PERFSAGE_TEST_POSTGRES_DSN'):
    pytest.skip('requires an explicit PostgreSQL test DSN',allow_module_level=True)

import psycopg
from psycopg.rows import dict_row
from perfsage.runtime.database import PostgreSQLDatabase
from perfsage.runtime.repository import DurableTaskRepository
import test_runtime_commit_authority as authority


@pytest.fixture
def repository():
    dsn=os.environ['PERFSAGE_TEST_POSTGRES_DSN']
    schema='codrax_proof_'+uuid.uuid4().hex
    with psycopg.connect(dsn) as connection:
        connection.execute('CREATE SCHEMA '+schema)
    factory=lambda:psycopg.connect(dsn,options='-c search_path='+schema,row_factory=dict_row)
    try:yield DurableTaskRepository(PostgreSQLDatabase(factory)).initialize()
    finally:
        # Only this freshly generated fixture namespace is removed.
        assert schema.startswith('codrax_proof_') and schema[len('codrax_proof_'):].isalnum()
        with psycopg.connect(dsn) as connection:connection.execute('DROP SCHEMA '+schema+' CASCADE')


@pytest.mark.parametrize('scenario',[
    value for name,value in vars(authority).items() if name.startswith('test_') and callable(value)
],ids=lambda value:value.__name__)
def test_authority_contract(repository,scenario):
    scenario(repository)
