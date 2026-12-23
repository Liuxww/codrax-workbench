"""Storage bytes and publication gates survive bounded JSON transport."""
from contextlib import nullcontext,contextmanager
from copy import deepcopy
import hashlib
import json

import pytest

from perfsage import native_unit
from perfsage.json_stream import utf8_chunks
from perfsage.vnext import native_checkpoints, result_writer
from perfsage.vnext.result_store import ResultReader, write_result
from test_native_unit_orchestration import request, outcome


@pytest.mark.parametrize('ascii_only',[True,False])
def test_stream_bytes_match_encoder_including_long_unicode_and_escapes(ascii_only):
    encoder=json.JSONEncoder(ensure_ascii=ascii_only,allow_nan=False,separators=(',',':'))
    value={'中😀': ['a\\\n\"\t中😀'*20000,None,True,False,-0.0,1e-20,10**30],
           'nested':{1: '整数键',None:0}}
    chunks=list(utf8_chunks(value,encoder))
    assert all(0<len(chunk)<=65536 for chunk in chunks)
    assert b''.join(chunks)==encoder.encode(value).encode('utf8')
    with pytest.raises(ValueError):list(utf8_chunks({'bad':float('nan')},encoder))
    circular=[];circular.append(circular)
    with pytest.raises(ValueError):list(utf8_chunks(circular,encoder))


def test_indexed_bytes_and_offsets_unchanged_for_write_and_update(tmp_path,monkeypatch):
    value=dict(status='completed',receipt_index=[{'messages':['中😀\\\n'*200]*20} for _ in range(30)],
        findings=[dict(observation_id='a',result={'functions':[{'name':'work','start_ns':10**18}]*3})])
    before=deepcopy(value);old=tmp_path/'old.json';new=tmp_path/'new.json'
    with monkeypatch.context() as patch:
        patch.setattr(result_writer,'utf8_chunks',lambda item,encoder:(encoder.encode(item).encode('utf8'),))
        write_result(old,value)
    write_result(new,value)
    assert new.read_bytes()==old.read_bytes()
    updates={'receipt_index':value['receipt_index'][:20],'extra':{'空':'😀'*10000}}
    with monkeypatch.context() as patch:
        patch.setattr(result_writer,'utf8_chunks',lambda item,encoder:(encoder.encode(item).encode('utf8'),))
        result_writer.update_fields(old,updates)
    result_writer.update_fields(new,updates)
    assert new.read_bytes()==old.read_bytes()
    assert ResultReader(new).read()==dict(value,**updates)
    assert value==before


def test_request_identity_keeps_stream_order_with_large_policy():
    config=dict(rules=[dict(name='中文🙂',values=[i,None,False]) for i in range(5000)])
    req=dict(unit_identity='a',manifest=dict(config=config,sources=[{'source_id':i} for i in range(3000)]))
    expected=hashlib.sha256(native_checkpoints._encode(req)).hexdigest()
    assert native_checkpoints._request_identity(dict(req,attempt='b',input_assets=[{}]))==expected
    assert all(len(block)<=65536 for block in utf8_chunks(req,native_checkpoints._ENCODER,inline=config))


def test_final_card_encoding_keeps_index_offsets_and_pool_bytes(tmp_path,monkeypatch):
    from perfsage.vnext.frame_card_records import SCHEMA
    rows=[dict(observation_id=str(i),frame_card=dict(
        target=dict(frame_attribution={'name':'中文🙂'*4000}),
        trace_evidence=dict(events=[{'ns':j,'text':'a"b'} for j in range(2500)])))
        for i in range(2)]
    value=dict(frame_card_schema=SCHEMA,findings=rows)
    with monkeypatch.context() as patch:
        patch.setattr(result_writer,'utf8_chunks',lambda item,encoder,**kw:utf8_chunks(item,encoder))
        write_result(tmp_path/'old.json',value)
    write_result(tmp_path/'new.json',dict(value,findings=iter(rows)))
    assert (tmp_path/'new.json').read_bytes()==(tmp_path/'old.json').read_bytes()
    assert ResultReader(tmp_path/'new.json').read()==value


@pytest.mark.parametrize('indexed',[True,False])
def test_metadata_excludes_receipts_and_their_evidence_without_loading(tmp_path,monkeypatch,indexed):
    value=dict(status='completed',receipt_index=[{'functions':[{'name':'do not hydrate'}]}],findings=[])
    path=tmp_path/'analysis.json'
    if indexed:write_result(path,value)
    else:path.write_text(json.dumps(value),encoding='utf8')
    reader=ResultReader(path)
    def forbidden(*args):raise AssertionError('excluded receipt evidence was hydrated')
    monkeypatch.setattr(reader,'_hydrate',forbidden)
    if indexed:
        span=reader._record_index()['fields']['receipt_index'];original=reader._read_span
        def read(stream,selected):
            assert selected!=span,'excluded receipt was decoded'
            return original(stream,selected)
        monkeypatch.setattr(reader,'_read_span',read)
    assert reader.read_metadata(exclude=('receipt_index',))=={'status':'completed'}
    assert reader.has_field('receipt_index')
    with pytest.raises(ValueError):reader.read_metadata(exclude='receipt_index')
    with pytest.raises(ValueError):reader.read_metadata(exclude=[None])
    with pytest.raises(ValueError):reader.read_metadata(exclude=[[]])


def test_checkpoint_has_exact_bytes_digest_and_identity_without_whole_encode(tmp_path,monkeypatch):
    value=request();result=outcome(value)
    result['analysis']['extra']=[{'中😀':'quoted\\\n'*500} for _ in range(300)]
    expected=native_checkpoints._encode(result)
    identity=hashlib.sha256(native_checkpoints._encode({key:item for key,item in value.items()
        if key not in ('attempt','input_assets','continuation','budget_receipt','execution_slots')})).hexdigest()
    def forbidden(*args):raise AssertionError('whole container serialization')
    monkeypatch.setattr(native_checkpoints,'_encode',forbidden)
    reference=native_checkpoints._save_outcome(tmp_path,value,result,nullcontext,lambda:False)
    assert (tmp_path/'unit.json').read_bytes()==expected
    assert reference['sha256']==hashlib.sha256(expected).hexdigest()
    assert reference['bytes']==len(expected) and reference['request_identity']==identity
    assert native_checkpoints._load_outcome(reference)==result


def test_derived_legacy_receipts_keep_bytes_order_and_existing_references(tmp_path,monkeypatch):
    part={'functions':[{'name':'函数😀'*100} for _ in range(100)]}
    raw=native_checkpoints._encode(part)
    existing={'schema':'native-analysis-unit-reference/1','path':'keep frozen reference'}
    def forbidden(*args):raise AssertionError('whole derived receipt serialization')
    monkeypatch.setattr(native_checkpoints,'_encode',forbidden)
    references=native_checkpoints.stage_derived_receipts(tmp_path,[existing,part],'fp',nullcontext,lambda:False)
    assert references[0] is existing
    assert references[1]['sha256']==hashlib.sha256(raw).hexdigest() and references[1]['bytes']==len(raw)
    assert (tmp_path/'native-unit-checkpoints'/'derived-1.json').read_bytes()==raw


@pytest.mark.parametrize('failure_step', ['write', 'fsync'])
def test_staged_binary_publication_failure_preserves_old_file_and_cleans_partial(tmp_path, monkeypatch, failure_step):
    from perfsage import report_recovery
    path=tmp_path/'checkpoint.json';path.write_bytes(b'old')
    def disk_full(*args):
        raise OSError('disk full')
    if failure_step=='fsync':monkeypatch.setattr(report_recovery.os,'fsync',disk_full)
    with pytest.raises(OSError,match='disk full'):
        with report_recovery.staged_binary(path) as (stream,commit):
            stream.write(b'partial')
            if failure_step=='write':disk_full()
            commit()
    assert path.read_bytes()==b'old' and list(tmp_path.iterdir())==[path]


def test_large_checkpoint_does_not_allocate_a_second_serialized_container(tmp_path):
    import tracemalloc
    value=request();result=outcome(value)
    result['analysis']['bulk']=[{'text':'x'*512,'value':123}]*20000
    tracemalloc.start()
    try:
        reference=native_checkpoints._save_outcome(tmp_path,value,result,nullcontext,lambda:False)
        _,peak=tracemalloc.get_traced_memory()
    finally:tracemalloc.stop()
    assert reference['bytes']>10*1024*1024
    assert peak<2*1024*1024  # Transport allocation only; input exists before tracing.


@pytest.mark.parametrize('phase',['encode','publish','gate'])
def test_checkpoint_cancellation_cleans_spool_and_preserves_previous_artifacts(tmp_path,monkeypatch,phase):
    value=request();result=outcome(value)
    native_checkpoints._save_outcome(tmp_path,value,result,nullcontext,lambda:False)
    before={path.name:path.read_bytes() for path in tmp_path.iterdir()}
    result['analysis']['extra']=['中😀'*10000 for _ in range(30)]
    state={'cancel':False,'calls':0}
    def cancelled():
        state['calls']+=1
        return state['cancel'] or (phase=='encode' and state['calls']>=3)
    def guard():
        state['cancel']=state['cancel'] or phase=='gate'
        return nullcontext()
    if phase=='publish':
        original=native_checkpoints._spooled
        @contextmanager
        def cancel_before_publish(*args):
            with original(*args) as prepared:
                state['cancel']=True
                yield prepared
        monkeypatch.setattr(native_checkpoints,'_spooled',cancel_before_publish)
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_checkpoints._save_outcome(tmp_path,value,result,guard,cancelled)
    assert {path.name:path.read_bytes() for path in tmp_path.iterdir()}==before


def test_report_skips_receipt_decode_without_disabling_native_decisions(tmp_path,monkeypatch):
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.external_report import project_report
    from perfsage.vnext import legacy_report_adapter
    from test_report_adapter_contracts import input_cases
    value=deepcopy(input_cases()['chart/aosp'])
    value.update(unit_count=1,receipt_index=[{'functions':[{'name':'large retained evidence'}]}])
    path=tmp_path/'analysis.json';write_result(path,value)
    original=ResultReader._read_span;seen=[]
    def read(reader,stream,span):
        if reader.path==path:
            assert span!=reader._record_index()['fields']['receipt_index']
        return original(reader,stream,span)
    monkeypatch.setattr(ResultReader,'_read_span',read)
    saved=legacy_report_adapter._saved_frame_explanations
    def decisions(*args,**kwargs):
        seen.append(kwargs['native_required'])
        return saved(*args,**kwargs)
    monkeypatch.setattr(legacy_report_adapter,'_saved_frame_explanations',decisions)
    prepare(path)
    assert seen and all(seen)
    with project_report(path) as (report,metadata):
        assert list(report['frame']['items'])
        assert 'receipt_index' not in metadata
    assert ResultReader(path).has_field('receipt_index')


@pytest.mark.parametrize('case',['chart/aosp','comparison'])
def test_receipt_exclusion_preserves_entire_report_projection(tmp_path,monkeypatch,case):
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.external_report import project_report
    from test_report_adapter_contracts import input_cases
    value=deepcopy(input_cases()[case]);value['receipt_index']=[{'functions':[{'name':'unused'}]}]
    path=tmp_path/'analysis.json';write_result(path,value);prepare(path)
    def materialize(value):
        if isinstance(value,dict):return {key:materialize(item) for key,item in value.items()}
        if isinstance(value,list):return [materialize(item) for item in value]
        return value
    with project_report(path) as (report,_):after=materialize(report)
    original=ResultReader.read_metadata
    with monkeypatch.context() as patch:
        patch.setattr(ResultReader,'read_metadata',lambda reader,**kwargs:original(reader))
        with project_report(path) as (report,_):before=materialize(report)
    assert after==before
