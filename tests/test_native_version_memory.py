"""Verified file receipts, complete output retention and reducer ownership."""
import copy
import hashlib
import json
from pathlib import Path
import pytest
from perfsage import native_unit
from test_native_parallel_4_population_history import _receipt


def request(directory,count=3,proof_rows=4,*,comparison=False):
    directory.mkdir(parents=True,exist_ok=True)
    implementation=native_unit.implementation_identity()
    sources=[];references=[]
    for index in range(count):
        receipt=_receipt('unit-%d'%index,'source-%d'%index,[])
        analysis=receipt.pop('analysis')
        source=receipt['source_identities'][0];sources.append(source)
        if comparison and index%2:
            source['side']='baseline';analysis['sources'][0]['side']='baseline'
        # Business evidence remains complete; the final receipt index retains
        # only accepted-unit identities, not another copy of that evidence.
        # No real Trace or private settings are included.
        proof=[dict(event=n,name='proof-'+str(index)+'-'+'x'*192) for n in range(proof_rows)]
        analysis['sources'][0]['fixture_evidence']=proof
        receipt['payload']['fixture_evidence']=copy.deepcopy(proof)
        outcome=dict(schema='native-analysis-unit-result/1',unit_identity=receipt['unit_identity'],
            analysis_fingerprint='fp',receipt=receipt,analysis=analysis,continuation={})
        path=directory/('unit-%d.json'%index)
        raw=json.dumps(outcome,ensure_ascii=False,separators=(',',':')).encode()
        path.write_bytes(raw)
        references.append(dict(schema='native-analysis-unit-reference/1',path=str(path.resolve()),
            sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw),unit_identity=receipt['unit_identity'],
            analysis_fingerprint='fp',implementation=implementation,source_identities=receipt['source_identities']))
    return dict(schema='native-analysis-unit-reduce/1',receipts=references,
        frozen_input=dict(kind='trace',analysis_fingerprint='fp',implementation=implementation,
            manifest=dict(run_id='run-1',config=dict(budgets=dict(max_history_queries=8),history_runs=[]),
                          sources=sources,metrics=[],selected_history=[]),excluded_sources=[]))


def test_verified_version_reduction_retains_every_receipt_and_business_proof(tmp_path):
    data=request(tmp_path);original=copy.deepcopy(data)
    result=native_unit.reduce(data)
    assert data==original
    for ref in data['receipts']:
        assert hashlib.sha256(Path(ref['path']).read_bytes()).hexdigest()==ref['sha256']
    assert result['unit_count']==3
    assert [row['unit_identity'] for row in result['receipt_index']]==['unit-0','unit-1','unit-2']
    assert len(result['sources'])==3
    for index in range(3):
        assert len(result['sources'][index]['fixture_evidence'])==4
        metadata=result['receipt_index'][index]
        assert metadata['receipt_metadata_schema']=='native-analysis-unit-receipt-metadata/1'
        assert 'payload' not in metadata and 'configuration' not in metadata
        assert metadata['source_identities']==data['receipts'][index]['source_identities']


def test_verified_duplicate_still_checks_original_business_analysis(tmp_path):
    data=request(tmp_path,1)
    ref=copy.deepcopy(data['receipts'][0]);path=tmp_path/'duplicate.json'
    outcome=json.loads((tmp_path/'unit-0.json').read_text())
    outcome['analysis']['sources'][0]['fixture_evidence'][0]['name']='conflict'
    raw=json.dumps(outcome,separators=(',',':')).encode();path.write_bytes(raw)
    ref.update(path=str(path.resolve()),sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw))
    data['receipts'].append(ref)
    with pytest.raises(native_unit.NativeUnitRejected,match='conflicting duplicate analysis unit receipt'):
        native_unit.reduce(data)


def test_identical_file_replay_keeps_first_accepted_receipt_order(tmp_path):
    data=request(tmp_path,2);data['receipts'].insert(1,copy.deepcopy(data['receipts'][0]))
    result=native_unit.reduce(data)
    assert result['unit_count']==2
    assert [row['unit_identity'] for row in result['receipt_index']]==['unit-0','unit-1']


def test_compact_record_index_uses_full_content_and_preserves_first_seen_order(tmp_path):
    data=request(tmp_path,2)
    for ref,values in zip(data['receipts'],[['A','B'],['A','C']]):
        path=Path(ref['path']);outcome=json.loads(path.read_text())
        outcome['analysis']['fixture_rows']=[dict(id='same',evidence=value) for value in values]
        raw=json.dumps(outcome,separators=(',',':')).encode();path.write_bytes(raw)
        ref.update(sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw))
    result=native_unit.reduce(data)
    assert result['fixture_rows']==[dict(id='same',evidence=value) for value in ['A','B','C']]


def test_target_and_baseline_source_counts_survive_owned_receipt_release(tmp_path):
    result=native_unit.reduce(request(tmp_path,4,comparison=True))
    assert result['analysis_mode']=='comparison'
    assert result['target_source_count']==result['baseline_source_count']==2
    assert len(result['receipt_index'])==4
