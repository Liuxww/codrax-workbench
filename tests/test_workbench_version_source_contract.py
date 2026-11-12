"""Synthetic messages only; the private version service does not exist yet."""
import copy
import hashlib
import pytest
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.version_source_contract import (
    SCHEMA, lookup_result, download_request, download_receipt,
    options_request, options_result, selected_lookup_request, version_group_selection)


def found():
    payload = b'synthetic trace contents'
    return dict(schema=SCHEMA, status='found', snapshot_id='snapshot-1', version_id='build-1',
                items=[dict(id='object-1', name='sample.ftrace', size=len(payload),
                            sha256=hashlib.sha256(payload).hexdigest(), revision='rev-1', kind='trace')], next_cursor=None)


def lookup_query(version_id='build-1', *, filters=None):
    versions=choices('versions','product-1')
    versions['items'][0]['id']=version_id
    return selected_lookup_request(choices('products'),'product-1',versions,version_id,filters=filters)


@pytest.mark.parametrize('value', [True, False])
def test_jank_only_filter_preserves_boolean(value):
    filters = {'device': 'phone', 'build_type': 'release', 'jank_only': value}
    assert lookup_query(filters=filters)['filters'] == filters
    assert lookup_query()['filters'] == {}


@pytest.mark.parametrize('value', [None, 0, 1, 'true', 'false', [], {}])
def test_jank_only_filter_rejects_non_boolean(value):
    with pytest.raises(WorkbenchError, match='invalid_version_tool_message'):
        lookup_query(filters={'jank_only': value})


def test_original_trace_locator_is_retained_without_becoming_a_download_path():
    message=found();locator=r'\\server\share\music_launch_123\hitrace\sample.ftrace'
    message['items'][0]['trace_path']=locator
    result=lookup_result(message)
    assert result['items'][0]['trace_path']==locator
    assert 'trace_path' not in download_request(result,'object-1')


def test_lookup_selection_and_receipt_do_not_claim_content_validation():
    query = lookup_query(filters={'device': 'phone'})
    assert query['version_id'] == 'build-1' and query['limit'] == 500
    assert query['filters']=={'device':'phone'}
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


def test_test_case_is_preserved_as_metadata_without_claiming_scope():
    value = found()
    value['items'][0]['labels'] = {'test_case':'music-playback','application':'demo'}
    result = lookup_result(value)
    assert result['items'][0]['labels']['test_case']=='music-playback'
    assert 'windows' not in result['items'][0] and 'coverage' not in result
    value['items'][0]['labels']['test_case']=''
    with pytest.raises(WorkbenchError):lookup_result(value)


@pytest.mark.parametrize('status', ['not_found', 'ambiguous'])
def test_unresolved_version_cannot_be_downloaded(status):
    result = dict(schema=SCHEMA, status=status, items=[])
    assert lookup_result(result)['status'] == status
    with pytest.raises(WorkbenchError, match='version_selection_unresolved'):
        download_request(result, 'object-1')


def test_pagination_requires_same_snapshot_and_does_not_claim_complete():
    result = found(); result['next_cursor'] = 'page-2'
    validated = lookup_result(result)
    selected=lookup_query()
    query = dict(selected,cursor=validated['next_cursor'],snapshot_id=validated['snapshot_id'])
    assert query['cursor'] == 'page-2' and query['snapshot_id'] == 'snapshot-1'
    assert validated['next_cursor'] is not None
    assert {key:query[key] for key in selected}==selected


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


@pytest.mark.parametrize('change', [{'revision': 'rev-2'}, {'size': 1}, {'offset': True}])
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
    assert lookup_query('$(not executed)')['version_id'] == '$(not executed)'
    for version, filters in [('', {}), ('x'*257, {}), ('v', []), ('v', {'command': 'run'})]:
        with pytest.raises(WorkbenchError): lookup_query(version, filters=filters)


def choices(action, product_id=None):
    value = dict(schema=SCHEMA, action=action, status='found', snapshot_id=action+'-snapshot',
                 items=[dict(id='product-1' if action=='products' else 'build-1',
                             name='显示名称', revision='rev-1')], next_cursor=None)
    if product_id is not None: value['product_id'] = product_id
    return value


def test_product_then_version_then_file_selection_chain():
    products = options_result(choices('products'), options_request('products'))
    versions = options_result(choices('versions','product-1'), options_request('versions', product_id='product-1'))
    request = selected_lookup_request(products, 'product-1', versions, 'build-1')
    assert request['product_id']=='product-1' and request['version_id']=='build-1'
    assert request['product_revision']=='rev-1' and request['versions_snapshot_id']=='versions-snapshot'
    result = lookup_result(found(), expected_version_id=request['version_id'])
    assert download_request(result, 'object-1')['version_id']=='build-1'
    with pytest.raises(WorkbenchError, match='version_content_changed'):
        lookup_result(found(), expected_version_id='build-2')
    with pytest.raises(WorkbenchError, match='version_product_changed'):
        selected_lookup_request(products, 'product-2', versions, 'build-1')
    with pytest.raises(WorkbenchError, match='version_selection_unresolved'):
        selected_lookup_request(products, 'product-1', versions, '显示名称')


def test_option_pagination_keeps_snapshot_and_product():
    request = options_request('versions', product_id='product-1', cursor='page-2', snapshot_id='versions-snapshot')
    assert options_result(choices('versions','product-1'),request)['product_id']=='product-1'
    changed = choices('versions','product-1');changed['snapshot_id']='different'
    with pytest.raises(WorkbenchError, match='snapshot_expired'):options_result(changed,request)
    with pytest.raises(WorkbenchError):options_request('versions')
    with pytest.raises(WorkbenchError):options_request('products',cursor='page-2')


@pytest.mark.parametrize('change', [
    {'items':[{'id':'product-1','name':'name'}]},
    {'items':[{'id':'product-1','name':'name','revision':'rev','command':'run'}]},
    {'status':'provider_unavailable'}, {'items':[]},
])
def test_option_failures_are_not_usable_choices(change):
    value=choices('products');value.update(change)
    with pytest.raises(WorkbenchError):options_result(value,options_request('products'))


def test_empty_and_same_name_options_do_not_auto_select():
    value=choices('products');value['items'].append(dict(value['items'][0],id='product-2'))
    assert len(options_result(value,options_request('products'))['items'])==2
    value['items'].append(dict(value['items'][0]))
    with pytest.raises(WorkbenchError):options_result(value,options_request('products'))
    empty=dict(choices('versions','product-1'),status='not_found',items=[])
    assert options_result(empty,options_request('versions',product_id='product-1'))['items']==[]
    with pytest.raises(WorkbenchError,match='version_selection_unresolved'):
        selected_lookup_request(choices('products'),'product-1',empty,'build-1')


def selection(side, number):
    return dict(selection_id=side+'-'+str(number), side=side, product_id='product-'+str(number),
                version_id='build-'+str(number), query_id='query-'+str(number), candidate_ids=['object-1','object-2'])


@pytest.mark.parametrize('targets,baselines', [(1,0),(2,0),(1,1),(1,2),(2,1),(2,2)])
def test_version_groups_allow_two_per_side_and_preserve_scope(targets, baselines):
    groups = [selection('target',n) for n in range(targets)] + [selection('baseline',n) for n in range(baselines)]
    original = copy.deepcopy(groups)
    result = version_group_selection(groups)
    assert result == original and groups == original
    result[0]['candidate_ids'].append('extra')
    assert groups == original


@pytest.mark.parametrize('side', ['target','baseline'])
def test_third_version_group_is_rejected(side):
    groups = [selection(side,n) for n in range(3)]
    if side=='baseline':groups.insert(0,selection('target',9))
    with pytest.raises(WorkbenchError,match='version_group_limit_exceeded'):version_group_selection(groups)


def test_version_groups_allow_baseline_and_require_unique_groups_and_selection():
    assert version_group_selection([selection('baseline',1)])[0]['side']=='baseline'
    with pytest.raises(WorkbenchError,match='duplicate_version_group'):version_group_selection([selection('target',1)]*2)
    row=selection('target',1);row['candidate_ids']=['object-1','object-1']
    with pytest.raises(WorkbenchError,match='duplicate_version_candidate'):version_group_selection([row])
    row=selection('target',1);other=dict(row,selection_id='other')
    with pytest.raises(WorkbenchError,match='duplicate_version_candidate'):version_group_selection([row,other])
    row=selection('target',1);row['candidate_ids']=[]
    with pytest.raises(WorkbenchError):version_group_selection([row])
    row=selection('target',1);row['expected_sha256']='browser-value'
    with pytest.raises(WorkbenchError):version_group_selection([row])


def test_receipt_hash_is_metadata_without_input_content_admission():
    request=download_request(found(),'object-1')
    receipt=dict(schema=SCHEMA,candidate_id='object-1',revision='rev-1',offset=0,
                 size=request['expected_size'],sha256='0'*64)
    assert download_receipt(receipt,request)==receipt
