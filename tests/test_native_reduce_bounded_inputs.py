"""Real native bounded reduction: immutable bytes, identities and cleanup."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext.checkpoint_codec import encode
from test_native_version_memory import request


def rewrite(reference,document):
    raw=json.dumps(document,ensure_ascii=False,separators=(',',':')).encode('utf-8')
    Path(reference['path']).write_bytes(raw)
    reference.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())


def private_temp(tmp_path,monkeypatch):
    directory=tmp_path/'private-temp';directory.mkdir()
    monkeypatch.setenv('TMP',str(directory));monkeypatch.setenv('TEMP',str(directory))
    return directory


def test_verified_snapshot_survives_public_input_changes_after_barrier(tmp_path,monkeypatch):
    directory=private_temp(tmp_path,monkeypatch)
    data=request(tmp_path/'inputs',4,100,comparison=True)
    data['reduction_workspace']=str(directory)
    expected=native_unit.reduce(data)
    original={ref['path']:Path(ref['path']).read_bytes() for ref in data['receipts']}
    changed=[]
    def observe(progress):
        if progress['phase']=='unit_reduction' and not changed:
            changed.append(True)
            for path in original:Path(path).write_bytes(b'changed after verification')
    try:
        assert native_unit.reduce(data,progress=observe)==expected
        assert changed
    finally:
        for path,raw in original.items():Path(path).write_bytes(raw)
    assert not list(directory.glob('perfsage-reduce-*'))
    assert native_unit.reduce(data)==expected


@pytest.mark.parametrize('phase',['receipt_validation','unit_reduction','business_projection',
    'business_row_merge','business_statistics','business_history','explanation_common',
    'explanation_work','explanation_merge','output_encoding'])
def test_cancellation_removes_private_snapshots_and_resume_is_equal(tmp_path,monkeypatch,phase):
    directory=private_temp(tmp_path,monkeypatch)
    data=request(tmp_path/'inputs',4,100)
    data['reduction_workspace']=str(directory)
    expected=native_unit.reduce(data)
    original={ref['path']:hashlib.sha256(Path(ref['path']).read_bytes()).hexdigest() for ref in data['receipts']}
    class Stop(RuntimeError):pass
    def observe(progress):
        if progress['phase']==phase and (phase!='receipt_validation' or progress['verified_units']>=1):
            raise Stop('stop at '+phase)
    with pytest.raises(Stop,match='stop at'):native_unit.reduce(data,progress=observe)
    assert not list(directory.glob('perfsage-reduce-*'))
    assert original=={path:hashlib.sha256(Path(path).read_bytes()).hexdigest() for path in original}
    assert native_unit.reduce(data)==expected


def test_lossless_shared_fields_unknown_extensions_and_large_identity(tmp_path,monkeypatch):
    directory=private_temp(tmp_path,monkeypatch)
    data=request(tmp_path/'inputs',3,50,comparison=True)
    for reference in data['receipts']:
        document=json.loads(Path(reference['path']).read_bytes())
        document['analysis']['unknown_extension']=[dict(value='kept 中文 \\" '*100)]
        document['analysis']['file_identity']={'inode':2**90,'signed':-2**90}
        document['receipt']['payload']['unknown_extension']=copy.deepcopy(document['analysis']['unknown_extension'])
        rewrite(reference,document)
    full=native_unit.reduce(data)
    for reference in data['receipts']:
        document=json.loads(Path(reference['path']).read_bytes())
        rewrite(reference,encode(document,lambda:False))
    compact=native_unit.reduce(data)
    assert compact==full
    assert compact['file_identity']=={'inode':2**90,'signed':-2**90}
    assert 'kept 中文' in compact['unknown_extension'][0]['value']
    assert not list(directory.glob('perfsage-reduce-*'))


def test_duplicate_conflict_and_late_invalid_receipt_keep_validation_order(tmp_path,monkeypatch):
    directory=private_temp(tmp_path,monkeypatch)
    data=request(tmp_path/'inputs',2,10)
    duplicate=copy.deepcopy(data['receipts'][0])
    document=json.loads(Path(duplicate['path']).read_bytes())
    duplicate['path']=str(tmp_path/'conflict.json')
    document['analysis']['unknown_extension']='must reject'
    rewrite(duplicate,document);data['receipts'].insert(1,duplicate)
    with pytest.raises(native_unit.NativeUnitRejected,match='conflicting duplicate'):
        native_unit.reduce(data)
    data['receipts'][-1]['sha256']='0'*64
    with pytest.raises(native_unit.NativeUnitRejected,match='integrity check failed'):
        native_unit.reduce(data)
    assert not list(directory.glob('perfsage-reduce-*'))


def test_byte_different_but_equal_business_replay_keeps_full_comparison(tmp_path):
    data=request(tmp_path/'inputs',2,5)
    expected=native_unit.reduce(data)
    duplicate=copy.deepcopy(data['receipts'][0]);document=json.loads(Path(duplicate['path']).read_bytes())
    document['continuation']={'different_recovery_envelope':'not a business conflict'}
    raw=json.dumps(document,ensure_ascii=True,sort_keys=True,indent=2).encode('utf-8')
    path=tmp_path/'formatted-duplicate.json';path.write_bytes(raw)
    duplicate.update(path=str(path),bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    data['receipts'].insert(1,duplicate)
    assert native_unit.reduce(data)==expected


@pytest.mark.parametrize('payload',[None,[],42,{}])
def test_reduction_view_preserves_invalid_payload_errors(tmp_path,payload):
    data=request(tmp_path/'inputs',2,1)
    reference=data['receipts'][0]
    document=json.loads(Path(reference['path']).read_bytes())
    document['receipt']['payload']=payload;rewrite(reference,document)
    message='population receipt payload has an unsupported schema' if isinstance(payload,dict) else 'receipt identity or payload is incomplete'
    with pytest.raises(native_unit.NativeUnitRejected,match=message):native_unit.reduce(data)


def test_runtime_workspace_does_not_change_frozen_input_and_cleans_up(tmp_path,monkeypatch):
    data=request(tmp_path/'inputs',3,20);original=copy.deepcopy(data)
    expected=native_unit.reduce(data)
    workspace=tmp_path/'workspace';workspace.mkdir()
    for key in ('TMP','TEMP','TMPDIR'):monkeypatch.setenv(key,str(tmp_path/'absent-temp'))
    assert native_unit.reduce(dict(data,reduction_workspace=str(workspace)))==expected
    assert data==original and not list(workspace.iterdir())
    missing=tmp_path/'missing-workspace'
    with pytest.raises(native_unit.NativeUnitRejected,match='storage unavailable'):
        native_unit.reduce(dict(data,reduction_workspace=str(missing)))
    assert not missing.exists()
    assert native_unit.reduce(dict(data,reduction_workspace=str(workspace)))==expected


@pytest.mark.parametrize('path',['relative-directory','bad\0path'])
def test_invalid_runtime_workspace_is_rejected(tmp_path,path):
    with pytest.raises(native_unit.NativeUnitRejected,match='invalid .*workspace'):
        native_unit.reduce(dict(request(tmp_path/'inputs',2,1),reduction_workspace=path))


def test_orchestrator_uses_task_workspace_through_real_native_reduction(tmp_path,monkeypatch):
    from perfsage.vnext.native_execution import _reduce
    from perfsage.vnext.native_result_projection import trace_result
    data=request(tmp_path/'inputs',3,3)
    for reference in data['receipts']:
        document=json.loads(Path(reference['path']).read_bytes())
        for source in document['analysis']['sources']:source['status']='observed'
        rewrite(reference,document)
    frozen=copy.deepcopy(data['frozen_input'])
    expected=trace_result(native_unit.reduce(data),frozen['manifest'])
    original=native_unit.reduce;captured=[]
    def observed(value,**kwargs):
        captured.append(copy.deepcopy(value))
        return original(value,**kwargs)
    monkeypatch.setattr(native_unit,'reduce',observed)
    for key in ('TMP','TEMP','TMPDIR'):monkeypatch.setenv(key,str(tmp_path/'absent-temp'))
    actual=_reduce(frozen['manifest'],data['receipts'],'fp',frozen['implementation'],
        cancelled=lambda:False,workers=2,workspace=tmp_path)
    assert actual==expected
    assert captured[0]['reduction_workspace']==str(tmp_path.resolve())
    assert captured[0]['frozen_input']==frozen==data['frozen_input']
    assert not list(tmp_path.glob('perfsage-reduce-*'))


@pytest.mark.parametrize('duplicate',['none','identical','conflicting_result'])
@pytest.mark.parametrize('association_complete',[True,False])
def test_positive_evidence_view_equals_existing_embedded_contract(tmp_path,duplicate,association_complete):
    from test_native_parallel_4_population_history import _hypothesis
    data=request(tmp_path/'inputs',3,1)
    hypothesis=dict(_hypothesis('h:lock','lock_contention',[]),status='supported',impact_duration_ns=10)
    first=dict(observation_id='positive-a',source_id='source-0',side='target',metric_kind='jank',
        start_ns=1000000,end_ns=2000000,duration_ns=1000000,thread_id=100,
        scope_identity={'id':'positive-scope'},hypotheses=[hypothesis],result={'large':'evidence '*1000})
    if not association_complete:first['scope']={'detector':'present_fence'}
    second=copy.deepcopy(first)
    if duplicate=='none':second.update(observation_id='positive-b',source_id='source-1')
    if duplicate=='conflicting_result':second['result']['large']='different full evidence'
    embedded=[]
    for index,reference in enumerate(data['receipts']):
        document=json.loads(Path(reference['path']).read_bytes())
        document['analysis']['findings']=[first] if index==0 else [second] if index==1 else []
        document['receipt']['payload']['target_observation_ids']=['positive-a','positive-b']
        if index==2:document['receipt']['payload']['hypothesis_validation']['hypotheses']=[hypothesis]
        rewrite(reference,document)
        embedded.append(dict(document['receipt'],analysis=document['analysis']))
    # This is the already supported explicit embedded contract, using the same
    # C++ rules. No fixture output is regenerated and no new fallback is added.
    expected=native_unit.reduce(dict(data,receipts=embedded))
    assert native_unit.reduce(data)==expected
