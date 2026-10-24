"""Bounded native reduction transport, ownership and saved-result equivalence."""
import io
import json
import math
import time
import tracemalloc

import pytest

from perfsage import native_unit
from perfsage.json_stream import read_json_chunks
from perfsage.vnext import native_execution
from perfsage.vnext.external_rows import JsonRows


def calculation():
    return dict(schema='perfsage-vnext-analysis/1',run_id='bounded-run',
        analysis_fingerprint='bounded-fp',status='partial',sources=[],metrics=[],
        findings=[],groups=[],formal_groups=[],scope_views=[],coverage={},
        comparison_contract={},ledgers={},hypothesis_validation={},
        impact_attribution={},grouping_coverage={},decisions=[],optimizations=[])


def invoke_stream(monkeypatch,rows,*,suffix=b'}'):
    metadata=calculation();metadata.pop('findings')
    def invoke(request,entry,cancelled,progress=None,*,stream):
        stream(json.dumps(metadata,separators=(',',':')).encode()[:-1]+b',"findings":[')
        for index,row in enumerate(rows()):
            if index:stream(b',')
            stream(json.dumps(row,ensure_ascii=False,separators=(',',':')).encode())
        stream(b']'+suffix)
        return {'schema':'native-stream-result/1'}
    monkeypatch.setattr(native_unit,'_invoke',invoke)


def reduce_trace(tmp_path,**kwargs):
    return native_execution._reduce({'run_id':'bounded-run','config':{}},[],
        'bounded-fp',{},cancelled=lambda:False,workspace=tmp_path,streamed=True,**kwargs)


def test_large_population_stays_external_after_actual_projection(tmp_path,monkeypatch,record_property):
    count=512;payload='x'*32768
    invoke_stream(monkeypatch,lambda:iter(()))
    reduce_trace(tmp_path)['findings'].close()
    invoke_stream(monkeypatch,lambda:(dict(observation_id=str(i),result={'detail':payload}) for i in range(count)))
    tracemalloc.start();started=time.perf_counter()
    result=reduce_trace(tmp_path)
    current,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
    record_property('decode_seconds',time.perf_counter()-started)
    record_property('retained_bytes',current);record_property('peak_bytes',peak)
    try:
        assert isinstance(result['findings'],JsonRows)
        assert len(result['findings'])==count
        assert result['findings'][-1]['observation_id']==str(count-1)
        # The input alone is 16 MiB; metadata and row offsets are bounded here.
        assert current<2*1024*1024 and peak<5*1024*1024
    finally:
        if isinstance(result['findings'],JsonRows):result['findings'].close()


def test_sink_preserves_numbers_nested_fields_and_duplicate_last_value(tmp_path):
    value={'findings':[{'id':2**100+1,'negative':-0.0,'fraction':0.1,'large':1e300,
                       'text':'中文🙂','nested':[None,True,False,[],{}]}],
           'nested':{'findings':[1,2]},'negative':-0.0,'id':2**101+1}
    with JsonRows(directory=tmp_path) as rows:
        raw=json.dumps(value,ensure_ascii=False).encode()
        result=read_json_chunks(io.BytesIO(raw),findings=rows)
        assert result['findings'] is rows
        assert dict(result,findings=list(rows))==value
        assert type(rows[0]['id']) is int and math.copysign(1,rows[0]['negative'])==-1
        assert math.copysign(1,result['negative'])==-1
        for raw in (b'{"findings":[1],"findings":[2,3]}',
                    b'{"findings":false,"findings":[2]}',
                    b'{"findings":[1],"findings":null}',
                    b'{"findings":[1],"findings":{"findings":[]}}',
                    b'{"findings":[]}',b'{"other":[]}',
                    b'{"":{"findings":[1,2]}}',
                    b'{"findings":[{"":{"findings":[1,2]}}],"":{"findings":[3]}}',
                    b'{"findings.item":[1],"findings":[[1,2],{"":[]}]}'):
            actual=read_json_chunks(io.BytesIO(raw),findings=rows)
            if actual.get('findings') is rows:actual=dict(actual,findings=list(rows))
            assert actual==json.loads(raw)


def test_external_rows_logical_equality_and_interleaved_iteration(tmp_path):
    expected=[{'id':1,'detail':[]},{'id':2,'detail':[1]}]
    with JsonRows(directory=tmp_path) as rows:
        assert rows==[] and not rows!=[]
        for row in expected:rows.append_row(row)
        assert rows==expected and expected==rows
        assert rows!=[] and []!=rows and rows!=list(reversed(expected))
        left=iter(rows);right=iter(rows)
        assert next(left)==next(right)==expected[0]
        assert rows[0]==expected[0]  # Random access cannot move either cursor.
        first=next(left);first['detail'].append(2)
        assert next(right)==expected[1]
        with pytest.raises(StopIteration):next(left)
        with pytest.raises(StopIteration):next(right)


@pytest.mark.parametrize('shape',['text','events'])
def test_same_process_population_residency_comparison(tmp_path,monkeypatch,record_property,shape):
    import gc
    import hashlib
    import psutil
    from contextlib import nullcontext
    from types import SimpleNamespace
    from perfsage.vnext import run_publication
    from perfsage.vnext.native_preview_projection import PreviewRows
    # Warm the complete path before either measured arm.
    invoke_stream(monkeypatch,lambda:iter(()))
    reduce_trace(tmp_path)['findings'].close()
    process=psutil.Process();process.memory_full_info()
    template=({'detail':'x'*32768} if shape=='text' else
              {'functions':[dict(name='function-'+str(i),start_ns=2**70+i,
                                 states_ns={'running':123,'sleeping':456},depth=i,
                                 path=['root','function-'+str(i)]) for i in range(64)]})
    count=512 if shape=='text' else 256
    invoke_stream(monkeypatch,lambda:(dict(observation_id=str(i),result=template) for i in range(count)))
    streamed=native_unit.reduce_streamed
    def materialized(*args,findings=None,**kwargs):return streamed(*args,**kwargs)
    monkeypatch.setattr(run_publication,'append_event',lambda *args,**kwargs:None)
    monkeypatch.setattr(run_publication,'render_run',lambda run:None)
    catalog=SimpleNamespace(save_groups=lambda *args:None,stage=lambda *args,**kwargs:None)
    metrics={};digests=[];saved=[]
    for mode,decoder in (('materialized',materialized),('external',streamed)):
        monkeypatch.setattr(native_unit,'reduce_streamed',decoder)
        gc.collect();before=process.memory_full_info().uss
        tracemalloc.start();started=time.perf_counter()
        result=reduce_trace(tmp_path)
        elapsed=time.perf_counter()-started
        retained,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
        metrics[mode]=dict(seconds=elapsed,retained_bytes=retained,peak_bytes=peak,
                           uss_delta_bytes=process.memory_full_info().uss-before)
        digest=hashlib.sha256()
        for row in result['findings']:
            digest.update(json.dumps(row,sort_keys=True,separators=(',',':')).encode())
        digests.append(digest.hexdigest())
        if isinstance(result['findings'],PreviewRows):result['findings'].close()
        del result
        # Allocation tracing distorts event-heavy decoding; also time the
        # production path with tracing disabled in the same warmed process.
        gc.collect();started=time.perf_counter()
        result=reduce_trace(tmp_path)
        metrics[mode]['untraced_seconds']=time.perf_counter()-started
        directory=tmp_path/mode;directory.mkdir()
        context=SimpleNamespace(run=directory,manifest={'run_id':'bounded-run'},config={},
            publication_guard=nullcontext,catalog=catalog)
        result['elapsed_ms']=1
        writing=time.perf_counter()
        result=run_publication.publish_trace(context,result,[])
        metrics[mode]['write_seconds']=time.perf_counter()-writing
        metrics[mode]['pipeline_seconds']=time.perf_counter()-started
        saved.append(hashlib.sha256((directory/'analysis.json').read_bytes()).hexdigest())
        del result
        for key,value in metrics[mode].items():record_property(mode+'_'+key,value)
    assert digests[0]==digests[1]
    assert saved[0]==saved[1]
    assert metrics['external']['retained_bytes']<metrics['materialized']['retained_bytes']/4


def test_workflow_projection_never_reloads_full_external_evidence(tmp_path,monkeypatch):
    from perfsage.vnext.native_preview_projection import PreviewRows
    from perfsage.vnext.native_result_projection import trace_result
    rows=[dict(observation_id='one',analysis_depth='deep',investigation_plan={'profile':'cpu'},
        thread_selection={'truncated':True},result={'wakeup_source_graph':{'status':'budget_exhausted'},
        'functions':[{'large':'proof'}]}),
        dict(observation_id='two',analysis_depth='shallow',investigation_plan={'profile':'none'},result={})]
    manifest={'run_id':'bounded-run','config':{}}
    expected=trace_result(dict(calculation(),findings=rows),manifest)
    with PreviewRows(directory=tmp_path) as external:
        for row in rows:external.append_row(row)
        def forbidden(*args):raise AssertionError('workflow metadata reopened full evidence')
        monkeypatch.setattr(PreviewRows,'__iter__',forbidden)
        actual=trace_result(dict(calculation(),findings=external),manifest)
        assert actual['findings'] is external
        assert {k:v for k,v in actual.items() if k!='findings'}=={k:v for k,v in expected.items() if k!='findings'}


@pytest.mark.parametrize('raw',[b'',b'{"findings":[{}',b'{"findings":[1,',
    b'{"findings":[]} trailing',b'{"findings":[]} {}',b'{"findings":["\xff"]}'])
def test_sink_rejects_truncated_trailing_and_invalid_json(tmp_path,raw):
    with JsonRows(directory=tmp_path) as rows:
        with pytest.raises(ValueError):read_json_chunks(io.BytesIO(raw),findings=rows)


def test_preview_projection_is_once_and_values_remain_independent(tmp_path,monkeypatch):
    from perfsage.vnext.native_result_projection import trace_result
    facts=dict(schema='native-frame-preview-facts/1',start_ns=100,end_ns=200,
               tracks=[],relations=[])
    saved=[dict(observation_id='1',result={'frame_trace_window':facts,
        'wakeup_source_graph':{'status':'budget_exhausted'}}),
        dict(observation_id='2',thread_selection={'truncated':True},result={'frame_trace_window':facts})]
    invoke_stream(monkeypatch,lambda:iter(saved))
    result=reduce_trace(tmp_path)
    try:
        expected=trace_result(dict(calculation(),findings=saved),{'run_id':'bounded-run','config':{}})
        assert dict(result,findings=list(result['findings']))==expected
        assert 'metric_thread_investigation_budget_truncated' in result['limitations']
        assert 'wakeup_graph_budget_exhausted_frontier_saved' in result['limitations']
        first=result['findings'][0]
        first['result']['frame_trace_window']['tracks'].append({'changed':True})
        assert result['findings'][0]==expected['findings'][0]
        assert result['findings'][1]==expected['findings'][1]
    finally:result['findings'].close()


@pytest.mark.parametrize('failure',['parse','cancel','preview','projection'])
def test_failed_reduction_closes_all_owned_rows(tmp_path,monkeypatch,failure):
    from perfsage.vnext.native_preview_projection import PreviewRows
    from perfsage.vnext import native_result_projection
    owned=[];initialize=PreviewRows.__init__;append=PreviewRows.append_row;cancel=[False]
    def track(self,*args,**kwargs):initialize(self,*args,**kwargs);owned.append(self)
    def append_row(self,row):
        append(self,row)
        if failure=='cancel':cancel[0]=True
    monkeypatch.setattr(PreviewRows,'__init__',track)
    monkeypatch.setattr(PreviewRows,'append_row',append_row)
    row={'observation_id':'one','result':{'detail':'x'*70000}}
    if failure=='preview':
        row['result']['frame_trace_window']={'schema':'native-frame-preview-facts/1'}
    invoke_stream(monkeypatch,lambda:iter([row,row]),suffix=b'} trailing' if failure=='parse' else b'}')
    if failure=='projection':
        def reject(*args):raise native_unit.NativeUnitRejected('projection failed')
        monkeypatch.setattr(native_result_projection,'trace_result',reject)
    with pytest.raises((native_unit.NativeUnitRejected,native_unit.NativeUnitCancelled,KeyError)):
        native_execution._reduce({'run_id':'bounded-run','config':{}},[],'bounded-fp',{},
            cancelled=lambda:cancel[0],workspace=tmp_path,streamed=True)
    assert owned and all(row._file.closed for row in owned)
    assert list(tmp_path.iterdir())==[]


@pytest.mark.parametrize('fail',[False,True])
def test_formal_publisher_transfers_rows_to_saved_pool_and_closes(tmp_path,monkeypatch,fail):
    from contextlib import nullcontext
    from types import SimpleNamespace
    from perfsage.vnext import run_publication
    from perfsage.vnext.native_preview_projection import PreviewRows
    from perfsage.vnext.result_store import read_result,ResultFindings
    from test_result_store import fixture
    value=fixture();expected=value['findings']
    rows=PreviewRows(directory=tmp_path)
    for row in expected:rows.append_row(row)
    value=dict(value,findings=rows,groups=[],run_id='bounded-run',status='partial',elapsed_ms=1)
    catalog=SimpleNamespace(save_groups=lambda *args:None,stage=lambda *args,**kwargs:None)
    context=SimpleNamespace(run=tmp_path,manifest={'run_id':'bounded-run'},config={},
        publication_guard=nullcontext,catalog=catalog)
    monkeypatch.setattr(run_publication,'append_event',lambda *args,**kwargs:None)
    def render(run):
        if fail:raise OSError('report writer failed')
    monkeypatch.setattr(run_publication,'render_run',render)
    if fail:
        with pytest.raises(OSError,match='report writer failed'):
            run_publication.publish_trace(context,value,[])
    else:
        result=run_publication.publish_trace(context,value,[])
        assert isinstance(result['findings'],ResultFindings)
        assert list(result['findings'])==expected
        assert read_result(tmp_path/'analysis.json')['findings']==expected
        mutated=result['findings'][0]
        mutated['result']['new']={'changed':True}
        assert result['findings'][0]==expected[0]
        from perfsage.vnext.run_store import write_json
        original=tmp_path/'materialized';original.mkdir()
        write_json(original/'analysis.json',dict(value,findings=expected))
        assert (tmp_path/'analysis.json').read_bytes()==(original/'analysis.json').read_bytes()
    assert rows._file.closed


@pytest.mark.parametrize('fail',[False,True])
def test_embedded_callback_retains_rows_until_explicit_close(tmp_path,monkeypatch,fail):
    from contextlib import nullcontext
    from types import SimpleNamespace
    invoke_stream(monkeypatch,lambda:iter([{'observation_id':'embedded','result':{}}]))
    result=reduce_trace(tmp_path);rows=result['findings']
    monkeypatch.setattr(native_unit,'implementation_identity',lambda:{})
    monkeypatch.setattr(native_execution,'stage_derived_receipts',lambda *args:[])
    monkeypatch.setattr(native_execution,'history_reduction_input',lambda *args:{})
    monkeypatch.setattr(native_execution,'_reduce',lambda *args,**kwargs:result)
    context=SimpleNamespace(run=tmp_path,analysis_fingerprint='bounded-fp',workers=1,
        manifest={'run_id':'bounded-run','config':{}},publication_guard=nullcontext,started=time.perf_counter())
    def publish(value,history):
        assert value is result and history==[]
        if fail:raise OSError('embedded callback failed')
        return value
    if fail:
        with pytest.raises(OSError,match='embedded callback failed'):
            native_execution.publish_receipts(context,[],1,load_history=lambda:[],publish=publish)
        assert rows._file.closed
    else:
        actual=native_execution.publish_receipts(context,[],1,load_history=lambda:[],publish=publish)
        assert actual is result and actual['findings'] is rows
        assert not (tmp_path/'analysis.json').exists()
        assert rows[0]['observation_id']=='embedded'
        rows.close();assert rows._file.closed


def test_native_reduction_projection_matches_materialized_result(tmp_path):
    from contextlib import nullcontext
    from test_native_result_stream import execution_request
    from perfsage.vnext.native_checkpoints import _save_native_checkpoint
    from perfsage.vnext.native_result_projection import trace_result
    request=execution_request(tmp_path)
    reference,_=_save_native_checkpoint(tmp_path/'checkpoint',request,nullcontext,lambda:False)
    frozen=dict(kind='trace',analysis_fingerprint=request['analysis_fingerprint'],
        implementation=request['implementation'],manifest=request['manifest'],excluded_sources=[])
    data=dict(schema='native-analysis-unit-reduce/1',receipts=[reference],frozen_input=frozen,
        reduction_workspace=str(tmp_path),execution_slots=1)
    manifest=frozen['manifest']
    expected=trace_result(native_unit.reduce(data),manifest)
    assert expected['findings']
    actual=native_execution._reduce(manifest,data['receipts'],frozen['analysis_fingerprint'],
        frozen['implementation'],workspace=tmp_path,cancelled=lambda:False,streamed=True)
    try:
        assert isinstance(actual['findings'],JsonRows)
        assert dict(actual,findings=list(actual['findings']))==expected
    finally:actual['findings'].close()
