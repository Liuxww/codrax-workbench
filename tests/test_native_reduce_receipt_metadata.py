"""Final reduced metadata must not re-emit original durable unit payloads."""
from contextlib import nullcontext
from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.native_checkpoints import _load_outcome
from test_native_version_memory import request as trace_request
from test_native_window_direct import saved_unit, reduce_request
from test_native_parallel_1_sources_scopes import _source, _config, STARTUP_TRACE


HEADER_KEYS={'schema','unit_identity','analysis_unit_identity','analysis_fingerprint',
             'kind','run_id','source_identities','receipt_metadata_schema'}


def assert_metadata(result,originals):
    assert result['unit_count']==len(originals)
    assert len(result['receipt_index'])==len(originals)
    for projected,original in zip(result['receipt_index'],originals):
        assert set(projected)<=HEADER_KEYS
        assert projected['receipt_metadata_schema']=='native-analysis-unit-receipt-metadata/1'
        for key in HEADER_KEYS-{'receipt_metadata_schema'}:
            if key in original:assert projected[key]==original[key]
            else:assert key not in projected
        assert not {'payload','configuration','budget_receipt'}.intersection(projected)


def body(result):
    return {key:value for key,value in result.items() if key!='receipt_index'}


def update_reference(reference,document):
    raw=json.dumps(document,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode('utf8')
    Path(reference['path']).write_bytes(raw)
    reference.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())


@pytest.mark.parametrize('count',[1,2,4])
def test_verified_trace_index_is_metadata_and_preserves_every_business_record(tmp_path,count):
    data=trace_request(tmp_path,count=count)
    originals=[json.loads(Path(ref['path']).read_text(encoding='utf8')) for ref in data['receipts']]
    before=deepcopy(data)
    reduced=native_unit.reduce(data)
    assert data==before
    assert_metadata(reduced,[value['receipt'] for value in originals])
    assert [row['source_id'] for row in reduced['sources']]==['source-%d'%i for i in range(count)]
    for index,source in enumerate(reduced['sources']):
        assert source['fixture_evidence']==originals[index]['analysis']['sources'][0]['fixture_evidence']
        ref=data['receipts'][index]
        assert hashlib.sha256(Path(ref['path']).read_bytes()).hexdigest()==ref['sha256']


def test_final_metadata_size_does_not_depend_on_unconsumed_payload_or_config(tmp_path):
    data=trace_request(tmp_path,count=2)
    initial=native_unit.reduce(data)
    for reference in data['receipts']:
        document=json.loads(Path(reference['path']).read_text(encoding='utf8'))
        # Valid, ignored optional data, never mistaken for required business facts.
        document['receipt']['payload']['transport_only_fixture']='payload-sentinel-'+'x'*(256*1024)
        document['receipt']['configuration']={'unconsumed_config_fixture':'config-sentinel-'+'y'*(256*1024)}
        document['receipt']['budget_receipt']={'unconsumed_budget_fixture':'z'*(64*1024)}
        update_reference(reference,document)
    enlarged=native_unit.reduce(data)
    assert body(enlarged)==body(initial)
    assert enlarged['receipt_index']==initial['receipt_index']
    assert len(json.dumps(enlarged['receipt_index']))<8192


def test_identical_replay_and_cancel_recovery_keep_original_order_and_sources(tmp_path):
    data=trace_request(tmp_path,count=2)
    data['receipts'].insert(1,deepcopy(data['receipts'][0]))
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.reduce(data,cancelled=lambda:True)
    result=native_unit.reduce(data)
    assert [row['unit_identity'] for row in result['receipt_index']]==['unit-0','unit-1']
    assert result['unit_count']==2
    assert native_unit.reduce(data)==result


@pytest.mark.parametrize('mutation',['payload','analysis','missing_payload','digest'])
def test_original_integrity_and_duplicate_conflicts_are_not_weakened(tmp_path,mutation):
    data=trace_request(tmp_path,count=1)
    duplicate=deepcopy(data['receipts'][0])
    document=json.loads(Path(duplicate['path']).read_text(encoding='utf8'))
    duplicate['path']=str(tmp_path/'duplicate.json')
    if mutation=='payload':document['receipt']['payload']['conflicting_proof']='changed'
    elif mutation=='analysis':document['analysis']['sources'][0]['fixture_evidence'][0]['name']='changed'
    elif mutation=='missing_payload':document['receipt'].pop('payload')
    update_reference(duplicate,document)
    if mutation=='digest':duplicate['sha256']='0'*64
    data['receipts'].append(duplicate)
    with pytest.raises(native_unit.NativeUnitRejected):native_unit.reduce(data)


def test_window_metadata_keeps_canonical_raw_facts_and_checkpoint_recovery(tmp_path,monkeypatch):
    data,outcome,reference=saved_unit(tmp_path/'window')
    reduced=native_unit.reduce(reduce_request(data,[reference]))
    assert_metadata(reduced,[outcome['receipt']])
    original=outcome['analysis']['window_calculations'][0]
    saved=reduced['window_calculations'][0]
    for key in ('window','conclusion','frame_count','frame_decision','raw_trace_window',
                'findings','observations','explanation_coverage'):
        assert saved.get(key)==original.get(key),key
    assert [x['primary_conclusion'] for x in saved['details']]==[x['primary_conclusion'] for x in original['details']]
    restored=_load_outcome(reference)
    assert restored['continuation']==outcome['continuation']
    assert restored['receipt']['payload']==outcome['receipt']['payload']
    assert native_unit.reduce(reduce_request(data,[reference]))==reduced
    from perfsage.vnext.native_result_projection import mode_result
    from perfsage.vnext.window_report import build_fence_window_payload
    from perfsage.reporting import ReportRenderer
    old_saved=deepcopy(reduced)
    old_saved['receipt_index']=[deepcopy(outcome['receipt'])]
    def no_analysis(*args,**kwargs):raise AssertionError('report must not execute/reduce again')
    monkeypatch.setattr(native_unit,'execute',no_analysis)
    monkeypatch.setattr(native_unit,'reduce',no_analysis)
    fresh_payload=build_fence_window_payload(mode_result(reduced,data['manifest'],'fence-gap'))
    assert fresh_payload==build_fence_window_payload(mode_result(old_saved,data['manifest'],'fence-gap'))
    assert '<html' in ReportRenderer().render(fresh_payload)


def test_startup_callbacks_keep_execute_payload_while_reduced_index_is_small(tmp_path,monkeypatch):
    path=tmp_path/'startup.ftrace'
    path.write_text(STARTUP_TRACE.read_text(encoding='utf8'),encoding='utf8')
    source=_source('startup-source',path)
    from perfsage.vnext.native_execution import _request
    from perfsage.vnext.native_checkpoints import _save_outcome
    manifest=dict(run_id='metadata-startup',config=_config(),sources=[source],metrics=[],
        local_scopes=[],comparison_context={})
    request=_request(manifest,'metadata-startup-unit','metadata-startup-fingerprint',
        native_unit.implementation_identity(),kind='startup')
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'/'startup-source'))]
    outcome=native_unit.execute(request)
    assert outcome['receipt']['payload'].get('startup_calculations')
    reference=_save_outcome(tmp_path/'checkpoints',request,outcome,nullcontext,lambda:False)
    frozen=dict(kind='startup',analysis_fingerprint=outcome['analysis_fingerprint'],
        implementation=request['implementation'],manifest=request['manifest'])
    result=native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=[reference],frozen_input=frozen))
    assert_metadata(result,[outcome['receipt']])
    assert result['startup_calculations']['startups']
    for key in ('status','startups','applications','findings','errors'):
        assert result['startup_calculations'].get(key)==outcome['analysis']['startup_calculations'].get(key),key
    restored=_load_outcome(reference)
    assert restored['receipt']['payload']==outcome['receipt']['payload']
    from perfsage.startup_report import render_startup_report
    calculation=result['startup_calculations']
    monkeypatch.setattr(native_unit,'execute',lambda *a,**kw:pytest.fail('startup report re-executed'))
    monkeypatch.setattr(native_unit,'reduce',lambda *a,**kw:pytest.fail('startup report reduced again'))
    assert '<body class="startup-report">' in render_startup_report(
        dict(calculation,native_startup_schema=calculation['schema']))


def test_plain_and_indexed_saved_results_read_both_old_and_metadata_index(tmp_path):
    from perfsage.vnext.result_store import ResultReader,write_result
    data=trace_request(tmp_path/'units',count=1)
    original=json.loads(Path(data['receipts'][0]['path']).read_text(encoding='utf8'))
    result=native_unit.reduce(data)
    old=deepcopy(result);old['receipt_index']=[original['receipt']]
    metadata=[]
    for name,value in [('old',old),('new',result)]:
        for indexed in (False,True):
            path=tmp_path/('%s-%s.json'%(name,indexed))
            if indexed:write_result(path,value)
            else:path.write_text(json.dumps(value,ensure_ascii=False),encoding='utf8')
            reader=ResultReader(path)
            assert reader.has_field('receipt_index')
            assert reader.read_metadata()['unit_count']==1
            metadata.append(reader.read_metadata(exclude=('receipt_index',)))
    assert all(value==metadata[0] for value in metadata)
