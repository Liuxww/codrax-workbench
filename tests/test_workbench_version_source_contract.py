"""Synthetic messages only; the private version service does not exist yet."""
import copy
import hashlib
import pytest
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.version_source_contract import (
    SCHEMA, lookup_request, lookup_result, download_request, download_receipt)


def found():
    payload = b'synthetic trace contents'
    return dict(schema=SCHEMA, status='found', snapshot_id='snapshot-1', version_id='build-1',
                items=[dict(id='object-1', name='sample.ftrace', size=len(payload),
                            sha256=hashlib.sha256(payload).hexdigest(), revision='rev-1', kind='trace')], next_cursor=None)


def test_lookup_selection_and_receipt_do_not_claim_content_validation():
    query = lookup_request('version 123', filters={'device': 'phone'})
    assert query['version'] == 'version 123' and query['limit'] == 500
    result = lookup_result(found())
    request = download_request(result, 'object-1')
    assert request['snapshot_id'] == 'snapshot-1' and request['expected_size'] == 24
    receipt = dict(schema=SCHEMA, candidate_id='object-1', revision='rev-1', offset=0,
                   size=request['expected_size'], sha256=request['expected_sha256'])
    assert download_receipt(receipt, request) == receipt
    # No filesystem path, code or causal conclusion is emitted by this boundary.
    assert 'path' not in request and 'verified' not in receipt


def test_multiple_files_need_explicit_selection_and_preserve_input():
    result = found()
    result['items'].append(dict(result['items'][0], id='object-2', name='other.ftrace'))
    original = copy.deepcopy(result)
    assert download_request(result, 'object-2')['candidate_id'] == 'object-2'
    assert result == original
    with pytest.raises(WorkbenchError, match='version_candidate_not_found'):
        download_request(result, 'first-or-latest')


@pytest.mark.parametrize('status', ['not_found', 'ambiguous'])
def test_unresolved_version_cannot_be_downloaded(status):
    result = dict(schema=SCHEMA, status=status, items=[])
    assert lookup_result(result)['status'] == status
    with pytest.raises(WorkbenchError, match='version_selection_unresolved'):
        download_request(result, 'object-1')


def test_pagination_requires_same_snapshot_and_does_not_claim_complete():
    result = found(); result['next_cursor'] = 'page-2'
    validated = lookup_result(result)
    query = lookup_request('version 123', cursor=validated['next_cursor'], snapshot_id=validated['snapshot_id'])
    assert query['cursor'] == 'page-2' and query['snapshot_id'] == 'snapshot-1'
    assert validated['next_cursor'] is not None
    with pytest.raises(WorkbenchError): lookup_request('version 123', cursor='page-2')


@pytest.mark.parametrize('change', [
    {'sha256': None}, {'sha256': 'not-a-hash'}, {'revision': ''}, {'size': True},
    {'size': -1}, {'name': '../escape.ftrace'}, {'name': 'C:\\file.ftrace'},
    {'url': 'https://private/file'}, {'kind': 'command'}, {'labels': {'command': 'run'}},
])
def test_missing_identity_and_arbitrary_fields_are_rejected(change):
    result = found(); result['items'][0].update(change)
    with pytest.raises(WorkbenchError): lookup_result(result)


def test_duplicate_objects_and_unbounded_page_rejected():
    result = found(); result['items'] *= 2
    with pytest.raises(WorkbenchError): lookup_result(result)
    result = found(); result['items'] *= 501
    with pytest.raises(WorkbenchError): lookup_result(result)


@pytest.mark.parametrize('change', [{'revision': 'rev-2'}, {'size': 1}, {'sha256': '0'*64}, {'offset': True}])
def test_content_drift_receipt_rejected(change):
    request = download_request(found(), 'object-1', offset=2)
    receipt = dict(schema=SCHEMA, candidate_id='object-1', revision='rev-1', offset=2,
                   size=request['expected_size'], sha256=request['expected_sha256'])
    receipt.update(change)
    with pytest.raises(WorkbenchError, match='version_content_changed'): download_receipt(receipt, request)


@pytest.mark.parametrize('offset', [-1, True, 24, '0'])
def test_invalid_resume_offset_rejected(offset):
    with pytest.raises(WorkbenchError): download_request(found(), 'object-1', offset=offset)


def test_filters_and_version_are_bounded_data():
    assert lookup_request('$(not executed)')['version'] == '$(not executed)'
    for version, filters in [('', {}), ('x'*257, {}), ('v', []), ('v', {'command': 'run'})]:
        with pytest.raises(WorkbenchError): lookup_request(version, filters=filters)
