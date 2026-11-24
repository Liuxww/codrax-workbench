"""Storage aliases retain full logical outcomes and independent mutable reads."""
from copy import deepcopy
import json
import pytest
from perfsage import native_unit
from perfsage.vnext.checkpoint_codec import decode,SUBTREE_SCHEMA


def without_computation_stopwatch(value):
    """Exclude only the per-query steady_clock profiler when comparing reruns."""
    if isinstance(value,dict):
        return {key:without_computation_stopwatch(child) for key,child in value.items()
                if not (value.get('schema')=='runnable-contention/1' and key=='elapsed_ns')}
    if isinstance(value,list):return [without_computation_stopwatch(child) for child in value]
    return value


def packed():
    value=dict(schema='native-analysis-unit-result/1',analysis=dict(findings=[dict(
        functions=[dict(name='work',file_identity=18446744073709551615)],
        sleep_investigation=dict(text='evidence'*200),result={})]),receipt=dict(payload={}))
    base=['analysis','findings',0]
    value['checkpoint_codec']=dict(schema=SUBTREE_SCHEMA,receipt_payload_from_analysis=['findings'],
        nested_fields=[[base+['result','functions'],base+['functions']],
                       [base+['result','wait_chain'],base+['wait_chain']],
                       [base+['wait_chain'],base+['sleep_investigation']]])
    return value


def test_subtree_aliases_restore_before_receipt_aliases_without_mutating_input():
    value=packed();before=deepcopy(value);restored=decode(value)
    row=restored['analysis']['findings'][0]
    assert row['wait_chain']==row['sleep_investigation']==row['result']['wait_chain']
    assert row['functions']==row['result']['functions']
    row['result']['functions'][0]['name']='changed'
    assert row['functions'][0]['name']=='work'
    assert restored['receipt']['payload']['findings'][0]['result']['functions'][0]['name']=='work'
    assert value==before
    resumed=decode(value,resume_only=True)
    assert resumed['analysis']['findings'][0]['result']['functions']==row['functions']
    assert resumed['receipt']['payload']=={}


@pytest.mark.parametrize('fault',['duplicate','missing','occupied','cross_source','bool_index','unknown_codec_key'])
def test_invalid_subtree_aliases_do_not_change_input(fault):
    value=packed()
    if fault=='duplicate':value['checkpoint_codec']['nested_fields']*=2
    if fault=='missing':del value['analysis']['findings'][0]['functions']
    if fault=='occupied':value['analysis']['findings'][0]['wait_chain']={}
    if fault=='cross_source':value['checkpoint_codec']['nested_fields'][0][1][1]='other'
    if fault=='bool_index':value['checkpoint_codec']['nested_fields'][0][1][2]=True
    if fault=='unknown_codec_key':value['checkpoint_codec']['unexpected']=True
    before=deepcopy(value)
    with pytest.raises(native_unit.NativeUnitRejected,match='shared-field'):decode(value)
    assert value==before


def test_real_native_checkpoint_subtrees_match_expanded_result(tmp_path):
    from test_checkpoint_shared_native import _long_dependency_request
    from perfsage.vnext.native_checkpoints import _save_native_checkpoint,_load_outcome,durable_outcome
    from contextlib import nullcontext
    request=_long_dependency_request(tmp_path)
    original=native_unit.execute(request)
    reference,_=_save_native_checkpoint(tmp_path/'checkpoints',request,nullcontext,lambda:False)
    encoded=json.loads(open(reference['path'],encoding='utf8').read())
    assert encoded['checkpoint_codec']['schema']==SUBTREE_SCHEMA
    assert reference['bytes']<len(json.dumps(durable_outcome(original),ensure_ascii=False).encode())
    restored=_load_outcome(reference)
    assert restored==decode(encoded)  # Same committed bytes preserve stopwatch values too.
    assert without_computation_stopwatch(restored)==without_computation_stopwatch(durable_outcome(original))


@pytest.mark.parametrize('fault',['duplicate','missing','occupied','cross_source','bool_index','unknown_codec_key'])
def test_invalid_subtree_alias_is_rejected_by_native_after_correct_hash(tmp_path,fault):
    import hashlib
    from pathlib import Path
    from test_native_version_memory import request
    data=request(tmp_path/'inputs',2,1);ref=data['receipts'][0]
    value=json.loads(Path(ref['path']).read_bytes());packet=packed()
    value['analysis']['storage_test']=packet['analysis']['findings']
    value['checkpoint_codec']=packet['checkpoint_codec']
    value['checkpoint_codec']['receipt_payload_from_analysis']=[]
    for pair in value['checkpoint_codec']['nested_fields']:
        for path in pair:path[1]='storage_test'
    if fault=='duplicate':value['checkpoint_codec']['nested_fields']*=2
    if fault=='missing':del value['analysis']['storage_test'][0]['functions']
    if fault=='occupied':value['analysis']['storage_test'][0]['wait_chain']={}
    if fault=='cross_source':value['checkpoint_codec']['nested_fields'][0][1][1]='other'
    if fault=='bool_index':value['checkpoint_codec']['nested_fields'][0][1][2]=True
    if fault=='unknown_codec_key':value['checkpoint_codec']['unexpected']=True
    raw=json.dumps(value).encode();Path(ref['path']).write_bytes(raw)
    ref.update(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    with pytest.raises(native_unit.NativeUnitRejected,match='shared-field'):native_unit.reduce(data)


def test_fence_stream_transport_restores_full_logical_result(tmp_path,monkeypatch):
    packet=packed();document=dict(scope_findings=packet['analysis']['findings'])
    aliases=deepcopy(packet['checkpoint_codec']['nested_fields'])
    for pair in aliases:
        for path in pair:path[1]='scope_findings'
    def invoke(request,operation,cancelled,progress,*,stream):
        assert request['result_subtree_codec']=='native-result-shared-subtrees/2'
        stream(json.dumps(dict(document,_native_subtree_aliases=aliases)).encode())
        return dict(schema='native-stream-result/1',subtree_codec=request['result_subtree_codec'],subtree_aliases_field='_native_subtree_aliases')
    monkeypatch.setattr(native_unit,'_invoke',invoke)
    request=dict(frozen_input=dict(kind='fence-gap'));before=deepcopy(request)
    value=native_unit.reduce_streamed(request,workspace=tmp_path)
    row=value['scope_findings'][0]
    assert row['result']['functions']==row['functions']
    assert '_native_subtree_aliases' not in value
    row['result']['functions'][0]['name']='changed'
    assert row['functions'][0]['name']=='work' and request==before


def test_fence_stream_rejects_unpaired_codec_without_returning_partial_result(tmp_path,monkeypatch):
    def invoke(*args,stream,**kwargs):
        stream(b'{"scope_findings":[]}');return dict(schema='native-stream-result/1')
    monkeypatch.setattr(native_unit,'_invoke',invoke)
    with pytest.raises(native_unit.NativeUnitRejected,match='rebuild'):
        native_unit.reduce_streamed(dict(frozen_input=dict(kind='fence-gap')),workspace=tmp_path)


@pytest.mark.parametrize('aliases',[None,{},'invalid'])
def test_fence_stream_rejects_invalid_streamed_alias_table(tmp_path,monkeypatch,aliases):
    def invoke(request,*args,stream,**kwargs):
        stream(json.dumps(dict(scope_findings=[],_native_subtree_aliases=aliases)).encode())
        return dict(schema='native-stream-result/1',subtree_codec=request['result_subtree_codec'],
                    subtree_aliases_field='_native_subtree_aliases')
    monkeypatch.setattr(native_unit,'_invoke',invoke)
    with pytest.raises(native_unit.NativeUnitRejected,match='streamed subtree aliases'):
        native_unit.reduce_streamed(dict(frozen_input=dict(kind='fence-gap')),workspace=tmp_path)


def test_real_fence_stream_v2_and_explicit_v1_preserve_full_result(tmp_path):
    from io import BytesIO
    from test_native_window_direct import saved_unit,reduce_request
    from perfsage.vnext.checkpoint_codec import _restore_subtrees
    from perfsage.workbench.compute_pool import ComputeClient, ComputePool
    data,_,reference=saved_unit(tmp_path/'input')
    request=reduce_request(data,[reference])
    original=native_unit.reduce(request)
    pool=ComputePool(1)
    pool.start()
    try:
        pool.register('attempt',(1,'attempt'))
        client=ComputeClient(pool.address,'attempt',1)
        streamed=native_unit.reduce_streamed(request,workspace=tmp_path,compute=lambda:client.acquire(1,lambda:None))
    finally:pool.close()
    assert streamed==original
    with BytesIO() as stream:
        header=native_unit._invoke(dict(request,result_subtree_codec='native-result-shared-subtrees/1'),
            'perfsage_reduce_analysis_units',lambda:False,stream=stream.write)
        old=json.loads(stream.getvalue())
    assert header['subtree_codec']=='native-result-shared-subtrees/1'
    aliases=header['subtree_aliases']
    if aliases:old=_restore_subtrees({'analysis':old},aliases,lambda:False)['analysis']
    assert old==original
    assert '_native_subtree_aliases' not in streamed
