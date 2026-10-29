"""Validated version-tool messages; no tool execution or dataset admission.

The internal tool is not implemented yet. Messages are intentionally independent
of HTTP, credentials, storage paths and analysis configuration.
"""
import re
import hashlib
from pathlib import PurePosixPath
from .contracts import WorkbenchError, fields


SCHEMA = 'perfsage-version-source/1'
MAX_PAGE_ITEMS = 500
MAX_CATALOG_ITEMS = 5000
MAX_GROUPS_PER_SIDE = 2


def version_group_selection(groups):
    """Validate a selection draft; query metadata must be resolved by the server.

    A selection group is a source scope for this submission, not a persistent
    issue identity. This function does not download or admit analysis inputs.
    """
    if not isinstance(groups, list) or not 1 <= len(groups) <= 2 * MAX_GROUPS_PER_SIDE:
        raise WorkbenchError('invalid_version_groups')
    counts = {'target': 0, 'baseline': 0}
    selected = []
    identities, objects = set(), set()
    for group in groups:
        fields(group, ('selection_id', 'side', 'product_id', 'version_id', 'query_id', 'candidate_ids'),
               ('selection_id', 'side', 'product_id', 'version_id', 'query_id'))
        side = group['side']
        if not isinstance(side, str) or side not in counts:
            raise WorkbenchError('invalid_version_groups')
        counts[side] += 1
        if counts[side] > MAX_GROUPS_PER_SIDE:
            raise WorkbenchError('version_group_limit_exceeded')
        row = {key: _text(group[key]) for key in ('selection_id', 'product_id', 'version_id', 'query_id')}
        if row['selection_id'] in identities:
            raise WorkbenchError('duplicate_version_group')
        identities.add(row['selection_id'])
        if 'candidate_ids' not in group:
            selected.append(dict(row, side=side))
            continue
        candidates = group['candidate_ids']
        if not isinstance(candidates, list) or not 1 <= len(candidates) <= MAX_PAGE_ITEMS:
            raise WorkbenchError('invalid_version_groups')
        candidate_ids = [_text(value) for value in candidates]
        for candidate in candidate_ids:
            identity = (side, row['query_id'], candidate)
            if identity in objects:
                raise WorkbenchError('duplicate_version_candidate')
            objects.add(identity)
        selected.append(dict(row, side=side, candidate_ids=candidate_ids))
    return selected


def _text(value, maximum=256):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or any(ord(c) < 32 for c in value):
        raise WorkbenchError('invalid_version_tool_message')
    return value


def options_request(action, *, product_id=None, cursor=None, snapshot_id=None):
    """Discover choices one step at a time; versions belong to one product."""
    if action not in ('products', 'versions'):
        raise WorkbenchError('invalid_version_tool_message')
    result = dict(schema=SCHEMA, action=action, limit=MAX_PAGE_ITEMS)
    if action == 'versions':
        result['product_id'] = _text(product_id)
    elif product_id is not None:
        raise WorkbenchError('invalid_version_tool_message')
    if (cursor is None) != (snapshot_id is None):
        raise WorkbenchError('invalid_version_tool_message')
    if cursor is not None:
        result.update(cursor=_text(cursor, 1024), snapshot_id=_text(snapshot_id))
    return result


def options_result(value, request, *, max_items=MAX_PAGE_ITEMS):
    """Validate tool-provided options, keeping empty distinct from unavailable."""
    action = request.get('action')
    if action not in ('products', 'versions'):
        raise WorkbenchError('invalid_version_tool_message')
    fields(value, ('schema', 'action', 'status', 'product_id', 'snapshot_id', 'items', 'next_cursor'),
           ('schema', 'action', 'status', 'snapshot_id', 'items'))
    if value['schema'] != SCHEMA or value['action'] != action or value['status'] not in ('found', 'not_found'):
        raise WorkbenchError('invalid_version_tool_message')
    if action == 'versions':
        if value.get('product_id') != request.get('product_id'):
            raise WorkbenchError('version_product_changed', 409)
    elif value.get('product_id') is not None:
        raise WorkbenchError('invalid_version_tool_message')
    snapshot = _text(value['snapshot_id'])
    if request.get('snapshot_id') is not None and snapshot != request['snapshot_id']:
        raise WorkbenchError('snapshot_expired', 409)
    items = value['items']
    if not isinstance(items, list) or len(items) > max_items:
        raise WorkbenchError('invalid_version_tool_message')
    choices = []
    for item in items:
        fields(item, ('id', 'name', 'revision'), ('id', 'name', 'revision'))
        choices.append({key: _text(item[key]) for key in ('id', 'name', 'revision')})
    if len({item['id'] for item in choices}) != len(choices):
        raise WorkbenchError('invalid_version_tool_message')
    cursor = None if value.get('next_cursor') is None else _text(value['next_cursor'], 1024)
    if (value['status'] == 'found' and not choices) or (value['status'] == 'not_found' and (choices or cursor)):
        raise WorkbenchError('invalid_version_tool_message')
    result = dict(schema=SCHEMA, action=action, status=value['status'], snapshot_id=snapshot,
                  items=choices, next_cursor=cursor)
    if action == 'versions':
        result['product_id'] = request['product_id']
    return result


def selected_lookup_request(products, product_id, versions, version_id, *, filters=None):
    """Query only explicit selections returned by the tool, never display names."""
    products = options_result(products, options_request('products'), max_items=MAX_CATALOG_ITEMS)
    versions = options_result(versions, options_request('versions', product_id=product_id), max_items=MAX_CATALOG_ITEMS)
    selected_product = [item for item in products['items'] if item['id'] == product_id]
    selected_version = [item for item in versions['items'] if item['id'] == version_id]
    if len(selected_product) != 1 or len(selected_version) != 1:
        raise WorkbenchError('version_selection_unresolved', 409)
    allowed = fields({} if filters is None else filters, ('device', 'build_type'))
    return dict(schema=SCHEMA, action='lookup', product_id=product_id,
                product_revision=selected_product[0]['revision'], version_id=version_id,
                version_revision=selected_version[0]['revision'],
                products_snapshot_id=products['snapshot_id'], versions_snapshot_id=versions['snapshot_id'],
                filters={key: _text(value) for key, value in allowed.items()}, limit=MAX_PAGE_ITEMS)


def lookup_request(version, *, filters=None, cursor=None, snapshot_id=None):
    """Version is an opaque business identifier, never a command or path."""
    result = dict(schema=SCHEMA, action='lookup', version=_text(version), limit=MAX_PAGE_ITEMS)
    filters = fields({} if filters is None else filters, ('product', 'device', 'build_type'))
    result['filters'] = {key: _text(value) for key, value in filters.items()}
    if (cursor is None) != (snapshot_id is None):
        raise WorkbenchError('invalid_version_tool_message')
    if cursor is not None:
        result.update(cursor=_text(cursor, 1024), snapshot_id=_text(snapshot_id))
    return result


def _candidate(value):
    if isinstance(value,dict) and 'file_path' in value:
        from .version_path_downloads import logical_path
        value=dict(value)
        path=logical_path(value['file_path']);prefix=logical_path(value.get('path_prefix',''))
        value.setdefault('id',hashlib.sha256(path.encode()).hexdigest())
        value.setdefault('name',PurePosixPath(path).name)
        value.setdefault('kind','trace')
        value.setdefault('revision','path-snapshot')
        value.setdefault('size',0);value.setdefault('sha256',None)
        value['file_path'],value['path_prefix']=path,prefix
    fields(value, ('id', 'name', 'size', 'sha256', 'revision', 'kind', 'labels','file_path','path_prefix','trace_path'),
           ('id', 'name', 'size', 'sha256', 'revision', 'kind'))
    name = _text(value['name'], 255)
    if name in ('.', '..') or name.rstrip(' .') != name or any(c in name for c in '/\\:\x00'):
        raise WorkbenchError('invalid_version_tool_message')
    path_only='file_path' in value and type(value['size']) is int and value['size']==0 and value['sha256'] is None
    if not path_only and (type(value['size']) is not int or value['size'] <= 0):
        raise WorkbenchError('invalid_version_tool_message')
    if not path_only and (not isinstance(value['sha256'], str) or not re.fullmatch('[a-f0-9]{64}', value['sha256'])):
        raise WorkbenchError('invalid_version_tool_message')
    if value['kind'] not in ('trace', 'metrics', 'windows'):
        raise WorkbenchError('invalid_version_tool_message')
    labels = fields(value.get('labels', {}), ('operation', 'application', 'device', 'test_case'))
    result=dict(id=_text(value['id']), name=name, size=value['size'], sha256=value['sha256'],
                revision=_text(value['revision']), kind=value['kind'],
                labels={key: _text(text) for key, text in labels.items()})
    if 'file_path' in value:result.update(file_path=value['file_path'],path_prefix=value['path_prefix'])
    if 'trace_path' in value:result['trace_path']=_text(value['trace_path'],4096)
    return result


def lookup_result(value, *, expected_version_id=None):
    """Return a fresh, bounded projection; ambiguity is never resolved here."""
    fields(value, ('schema', 'status', 'snapshot_id', 'version_id', 'items', 'next_cursor','path_prefix'),
           ('schema', 'status', 'items'))
    if value['schema'] != SCHEMA or value['status'] not in ('found', 'not_found', 'ambiguous'):
        raise WorkbenchError('invalid_version_tool_message')
    items = value['items']
    if not isinstance(items, list) or len(items) > MAX_PAGE_ITEMS:
        raise WorkbenchError('invalid_version_tool_message')
    if 'path_prefix' in value:
        from .version_path_downloads import logical_path
        prefix=logical_path(value['path_prefix'])
        items=[dict(item,path_prefix=item.get('path_prefix',prefix)) if isinstance(item,dict) and 'file_path' in item else item for item in items]
    result = dict(schema=SCHEMA, status=value['status'], items=[_candidate(item) for item in items])
    if len({item['id'] for item in result['items']}) != len(items):
        raise WorkbenchError('invalid_version_tool_message')
    if value['status'] != 'found':
        if items or value.get('next_cursor') is not None or value.get('snapshot_id') is not None or value.get('version_id') is not None:
            raise WorkbenchError('invalid_version_tool_message')
        return result
    if not items:
        raise WorkbenchError('invalid_version_tool_message')
    result.update(snapshot_id=_text(value.get('snapshot_id')), version_id=_text(value.get('version_id')))
    if expected_version_id is not None and result['version_id'] != _text(expected_version_id):
        raise WorkbenchError('version_content_changed', 409)
    result['next_cursor'] = None if value.get('next_cursor') is None else _text(value['next_cursor'], 1024)
    return result


def download_request(result, candidate_id, *, offset=0):
    """Address only an explicitly selected object in a validated snapshot."""
    result = lookup_result(result)
    if result['status'] != 'found':
        raise WorkbenchError('version_selection_unresolved', 409)
    matches = [item for item in result['items'] if item['id'] == candidate_id]
    if len(matches) != 1:
        raise WorkbenchError('version_candidate_not_found', 404)
    item = matches[0]
    if type(offset) is not int or not 0 <= offset < item['size']:
        raise WorkbenchError('invalid_version_tool_message')
    return dict(schema=SCHEMA, action='download', snapshot_id=result['snapshot_id'],
                version_id=result['version_id'], candidate_id=item['id'], revision=item['revision'],
                expected_size=item['size'], expected_sha256=item['sha256'], offset=offset)


def download_receipt(value, request):
    """A valid receipt is metadata only, not proof that local bytes are valid."""
    fields(value, ('schema', 'candidate_id', 'revision', 'offset', 'size', 'sha256'),
           ('schema', 'candidate_id', 'revision', 'offset', 'size', 'sha256'))
    if (value['schema'] != SCHEMA or value['candidate_id'] != request['candidate_id']
            or value['revision'] != request['revision'] or type(value['offset']) is not int
            or value['offset'] != request['offset'] or type(value['size']) is not int
            or value['size'] != request['expected_size'] or value['sha256'] != request['expected_sha256']):
        raise WorkbenchError('version_content_changed', 409)
    return dict(value)
