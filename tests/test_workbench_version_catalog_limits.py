"""Catalog totals and subsequent selection remain distinct from wire page limits."""
import sqlite3
from contextlib import contextmanager

import pytest

from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.version_provider import VersionCatalog
from perfsage.workbench.version_source_contract import (
    SCHEMA, options_request, options_result, selected_lookup_request)


class CatalogStore:
    def __init__(self):
        self.connection = sqlite3.connect(':memory:')
        self.connection.row_factory = sqlite3.Row
        self.connection.execute('CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)')

    @contextmanager
    def db(self, write=False):
        with self.connection:
            yield self.connection


class CatalogProvider:
    settings = dict(id='test', revision='1', timeout_seconds=30)

    def __init__(self, action, count):
        self.action, self.count = action, count
        self.calls = []

    def catalog(self, message, timeout=None):
        self.calls.append(dict(message))
        action = message['action']
        if action == 'lookup':
            return dict(schema=SCHEMA, status='found', snapshot_id='files',
                        version_id=message['version_id'], next_cursor=None,
                        items=[dict(id='trace', name='sample.ftrace', revision='r',
                                    kind='trace', size=1, sha256='0' * 64)])
        count = self.count if action == self.action else 1
        offset = int(message.get('cursor', '0'))
        end = min(offset + message['limit'], count)
        result = dict(schema=SCHEMA, action=action, status='found', snapshot_id=action,
                      items=[dict(id=str(i), name=str(i), revision='r') for i in range(offset, end)],
                      next_cursor=str(end) if end < count else None)
        if action == 'versions':
            result['product_id'] = message['product_id']
        return result


@pytest.mark.parametrize('action', ['products', 'versions'])
@pytest.mark.parametrize('count', [520, 5000, 5001])
def test_catalog_total_and_selection(action, count):
    store = CatalogStore()
    provider = CatalogProvider(action, count)
    catalog = VersionCatalog(store, provider)
    try:
        if count > 5000:
            with pytest.raises(WorkbenchError, match='version_catalog_limit_exceeded'):
                products = catalog.query('project', 'products')
                catalog.query('project', 'versions', products['query_id'], '0')
            return
        products = catalog.query('project', 'products')
        product_id = str(count-1) if action == 'products' else '0'
        versions = catalog.query('project', 'versions', products['query_id'], product_id)
        assert len((products if action == 'products' else versions)['items']) == count
        # Public query_id is not part of the underlying stored result contract.
        product_result = catalog.load(products['query_id'], 'project', 'products')['result']
        version_result = catalog.load(versions['query_id'], 'project', 'versions')['result']
        version_id = str(count-1) if action == 'versions' else '0'
        selected = selected_lookup_request(product_result, product_id, version_result, version_id)
        assert selected['product_id'] == product_id
        assert selected['version_id'] == version_id
        # Exercise the actual post-selection path, including stored catalogs.
        files = catalog.query('project', 'lookup', versions['query_id'], version_id)
        assert files['version_id'] == version_id
        assert files['items'][0]['id'] == 'trace'
        assert provider.calls[-1]['action'] == 'lookup'
        assert provider.calls[-1]['product_id'] == product_id
        assert provider.calls[-1]['version_id'] == version_id
        assert all(call['limit'] == 500 for call in provider.calls)
    finally:
        store.connection.close()


def test_individual_options_page_still_rejects_501_items():
    provider = CatalogProvider('products', 501)
    request = options_request('products')
    response = provider.catalog(dict(request, limit=501))
    with pytest.raises(WorkbenchError, match='invalid_version_tool_message'):
        options_result(response, request)
