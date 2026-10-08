"""Validated version-tool messages; no tool execution or dataset admission.

The internal tool is not implemented yet. Messages are intentionally independent
of HTTP, credentials, storage paths and analysis configuration.
"""
import re
from .contracts import WorkbenchError, fields


SCHEMA = 'perfsage-version-source/1'
MAX_PAGE_ITEMS = 500


def _text(value, maximum=256):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum or any(ord(c) < 32 for c in value):
        raise WorkbenchError('invalid_version_tool_message')
    return value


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
    fields(value, ('id', 'name', 'size', 'sha256', 'revision', 'kind', 'labels'),
           ('id', 'name', 'size', 'sha256', 'revision', 'kind'))
    name = _text(value['name'], 255)
    if name in ('.', '..') or name.rstrip(' .') != name or any(c in name for c in '/\\:\x00'):
        raise WorkbenchError('invalid_version_tool_message')
    if type(value['size']) is not int or value['size'] <= 0:
        raise WorkbenchError('invalid_version_tool_message')
    if not isinstance(value['sha256'], str) or not re.fullmatch('[a-f0-9]{64}', value['sha256']):
        raise WorkbenchError('invalid_version_tool_message')
    if value['kind'] not in ('trace', 'metrics', 'windows'):
        raise WorkbenchError('invalid_version_tool_message')
    labels = fields(value.get('labels', {}), ('operation', 'application', 'device'))
    return dict(id=_text(value['id']), name=name, size=value['size'], sha256=value['sha256'],
                revision=_text(value['revision']), kind=value['kind'],
                labels={key: _text(text) for key, text in labels.items()})


def lookup_result(value):
    """Return a fresh, bounded projection; ambiguity is never resolved here."""
    fields(value, ('schema', 'status', 'snapshot_id', 'version_id', 'items', 'next_cursor'),
           ('schema', 'status', 'items'))
    if value['schema'] != SCHEMA or value['status'] not in ('found', 'not_found', 'ambiguous'):
        raise WorkbenchError('invalid_version_tool_message')
    items = value['items']
    if not isinstance(items, list) or len(items) > MAX_PAGE_ITEMS:
        raise WorkbenchError('invalid_version_tool_message')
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
