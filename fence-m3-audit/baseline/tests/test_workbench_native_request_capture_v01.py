"""Bounded actual-argument IO only; fake calls never prove native execution."""
import importlib.util
import json
from pathlib import Path
import hashlib
import tracemalloc
import time

import pytest

ROOT=Path(__file__).resolve().parents[1]


def module():
    spec=importlib.util.spec_from_file_location('request_capture_staged',ROOT/'scripts/workbench_benchmark.py')
    b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b);return b


def fake(request):return {'status':'synthetic-transport-only'}


def state():return dict(calls=[],executions=[],implementation=dict(abi=1,artifact_sha256='a'*64))


def test_actual_argument_unicode_bytes_and_pre_post_hash(tmp_path):
    b=module();request={'schema':'example/1','x':['中文',3,True,None,1.25],'ordered':{'b':1,'a':2}}
    evidence=b._capture_native_request(state(),tmp_path,'native_execute',request,fake)
    raw=Path(evidence['path']).read_bytes()
    assert raw==json.dumps(request,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
    assert evidence['sha256']==hashlib.sha256(raw).hexdigest()
    assert evidence['known_native_wrapper'] is False
    b._finish_native_request(evidence,request,None)
    assert evidence['callee_status']=='returned' and evidence['request_unchanged_after_call'] is True
    assert 'CABI encoded buffer' in evidence['boundary']


def test_real_wrapper_registration_without_executing_it(tmp_path):
    from perfsage import native_unit
    b=module();e=b._capture_native_request(state(),tmp_path,'global_reduce',{'schema':'example/1'},native_unit.reduce)
    assert e['known_native_wrapper'] is True and len(e['callable']['code_sha256'])==64
    assert e['callee_status']=='not_observed'  # registration alone is not successful execution.


def test_spoofed_callable_name_is_not_registered_native_wrapper(tmp_path):
    b=module()
    def impostor(request):pass
    impostor.__module__='perfsage.native_unit';impostor.__qualname__='execute'
    e=b._capture_native_request(state(),tmp_path,'native_execute',{},impostor)
    assert e['known_native_wrapper'] is False


def test_request_mutation_does_not_become_unchanged_success(tmp_path):
    b=module();request={'x':1};e=b._capture_native_request(state(),tmp_path,'native_execute',request,fake)
    request['x']=2;b._finish_native_request(e,request,None)
    assert e['request_unchanged_after_call'] is False
    assert json.loads(Path(e['path']).read_text())=={'x':1}


@pytest.mark.parametrize('kind',('bytes','nodes','depth','container','string','calls','archive'))
def test_preflight_limit_rejects_before_open_or_wide_child_walk(tmp_path,monkeypatch,kind):
    b=module();s=state();request={'x':1}
    if kind=='bytes':monkeypatch.setattr(b,'_REQUEST_DOCUMENT_BYTES',1)
    elif kind=='nodes':monkeypatch.setattr(b,'_REQUEST_NODES',1)
    elif kind=='depth':monkeypatch.setattr(b,'_REQUEST_DEPTH',0)
    elif kind=='container':
        monkeypatch.setattr(b,'_REQUEST_CONTAINER_ITEMS',2);request=[object(),object(),object()]
    elif kind=='string':monkeypatch.setattr(b,'_REQUEST_STRING_CHARS',1);request={'long':'x'}
    elif kind=='calls':s['request_capture_count']=b._REQUEST_ARCHIVE_CALLS;request=object()
    elif kind=='archive':s['request_archive_bytes']=b._REQUEST_ARCHIVE_BYTES;request=object()
    def noopen(*args,**kwargs):raise AssertionError('capacity preflight must precede file open')
    monkeypatch.setattr(Path,'open',noopen)
    e=b._capture_native_request(s,tmp_path,'native_execute',request,fake)
    assert e['status']=='not_recorded' and 'capacity exceeded' in e['reason']


@pytest.mark.parametrize('value',(float('nan'),float('inf'),{1:'key'},object()))
def test_invalid_json_never_writes_evidence(tmp_path,value):
    b=module();e=b._capture_native_request(state(),tmp_path,'native_execute',value,fake)
    assert e['status']=='not_recorded' and not list(tmp_path.iterdir())


def test_cycles_rejected_without_materializing_graph(tmp_path):
    b=module();request=[];request.append(request)
    assert b._capture_native_request(state(),tmp_path,'native_execute',request,fake)['status']=='not_recorded'


def test_failed_io_still_charged_against_evidence_disk_bound(tmp_path,monkeypatch):
    b=module();s=state()
    def denied(*args,**kwargs):raise PermissionError('test write denial')
    monkeypatch.setattr(Path,'open',denied)
    e=b._capture_native_request(s,tmp_path,'native_execute',{'x':'a'},fake)
    assert e['status']=='not_recorded' and e['error_type']=='PermissionError'
    assert s['request_archive_bytes']==len(b'{"x":"a"}')


@pytest.mark.parametrize('failure',(MemoryError,KeyboardInterrupt))
def test_resource_failure_and_cancel_not_swallowed(tmp_path,monkeypatch,failure):
    b=module()
    def abort(*args,**kwargs):raise failure('do not swallow')
    monkeypatch.setattr(b,'_request_digest',abort)
    with pytest.raises(failure):b._capture_native_request(state(),tmp_path,'native_execute',{},fake)


@pytest.mark.parametrize('raises', (False,True))
def test_actual_call_seam_separates_returned_raised_and_preserves_callee(tmp_path,monkeypatch,raises):
    from perfsage import native_unit
    b=module();s=state();request={'schema':'actual-argument/1'};result={'analysis':{},'continuation':{}}
    error=ValueError('callee rejection');calls=[]
    def callee(argument):
        assert argument is request;calls.append(argument)
        if raises:raise error
        return result
    monkeypatch.setattr(native_unit,'execute',callee)
    with b._measure_boundaries(s,tmp_path):
        if raises:
            with pytest.raises(ValueError) as caught:native_unit.execute(request)
            assert caught.value is error
        else:assert native_unit.execute(request) is result
    row=s['calls'][0];e=row['request_capture']
    assert len(calls)==1 and e['known_native_wrapper'] is False
    assert e['callee_status']==('raised' if raises else 'returned')
    assert e['request_unchanged_after_call'] is True
    if raises:assert e['return_sha256'] is None and row['error_type']=='ValueError'
    else:assert e['return_sha256']==row['result_sha256']


def test_ordinary_capture_failure_does_not_prevent_real_callee(tmp_path,monkeypatch):
    from perfsage import native_unit
    b=module();s=state();result={'continuation':{}}
    monkeypatch.setattr(b,'_request_digest',lambda *args:(_ for _ in ()).throw(OSError('capture failed')))
    monkeypatch.setattr(native_unit,'execute',lambda request:result)
    with b._measure_boundaries(s,tmp_path):assert native_unit.execute({'schema':'argument/1'}) is result
    e=s['calls'][0]['request_capture'];assert e['status']=='not_recorded' and e['callee_status']=='returned'


def test_streaming_extra_memory_not_total_document_size(tmp_path):
    b=module();measure=[]
    for count in (8,128):
        # Input residency is outside tracemalloc: only validation/streaming extra cost measured.
        request={'rows':[str(n)+'x'*32768 for n in range(count)]};s=state()
        tracemalloc.start();start=time.perf_counter()
        e=b._capture_native_request(s,tmp_path/str(count),'global_reduce',request,fake)
        b._finish_native_request(e,request,None)
        _,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
        assert e['status']=='captured' and e['request_unchanged_after_call'] is True
        measure.append(dict(input_bytes=e['bytes'],extra_peak_bytes=peak,seconds=time.perf_counter()-start))
    assert measure[1]['input_bytes']>measure[0]['input_bytes']*10
    assert measure[1]['extra_peak_bytes']<2*1024*1024
    assert measure[1]['extra_peak_bytes']<measure[0]['extra_peak_bytes']+512*1024
    (tmp_path/'local-memory-cost.json').write_text(json.dumps(measure,indent=2))
    print('request capture local memory/cost',measure)


def test_callable_object_is_unknown_without_blocking_capture(tmp_path):
    b=module()
    class Callable:
        def __call__(self,request):return request
    e=b._capture_native_request(state(),tmp_path,'native_execute',{},Callable())
    assert e['status']=='captured' and e['known_native_wrapper'] is False


def test_fixed_text_chunks_and_escaped_unicode_bytes():
    b=module();request={'x':'\x01中😀'*20000}
    chunks=b._request_chunks(request)
    digest=hashlib.sha256();largest=0
    for piece in chunks:largest=max(largest,len(piece));digest.update(piece.encode('utf-8'))
    assert largest<=4096
    assert digest.hexdigest()==hashlib.sha256(json.dumps(request,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()).hexdigest()


def test_capture_io_failure_does_not_replace_callee_exception(tmp_path,monkeypatch):
    from perfsage import native_unit
    b=module();error=ValueError('original callee error');s=state()
    monkeypatch.setattr(b,'_request_digest',lambda *args:(_ for _ in ()).throw(OSError('capture failed')))
    def reject(request):raise error
    monkeypatch.setattr(native_unit,'execute',reject)
    with b._measure_boundaries(s,tmp_path):
        with pytest.raises(ValueError) as caught:native_unit.execute({})
    assert caught.value is error
    assert s['calls'][0]['request_capture']['status']=='not_recorded'


def test_native_elapsed_excludes_separate_capture_clock(tmp_path,monkeypatch):
    from perfsage import native_unit
    b=module();clock=[0.];s=state();result={'continuation':{}}
    monkeypatch.setattr(b.time,'perf_counter',lambda:clock[0])
    def capture(*args):
        clock[0]+=10
        return dict(status='not_recorded',before_call_seconds=10.)
    def finish(e,*args):e['after_call_seconds']=7.;clock[0]+=7
    def callee(request):clock[0]+=2;return result
    monkeypatch.setattr(b,'_capture_native_request',capture);monkeypatch.setattr(b,'_finish_native_request',finish)
    monkeypatch.setattr(native_unit,'execute',callee)
    with b._measure_boundaries(s,tmp_path):assert native_unit.execute({}) is result
    row=s['calls'][0]
    assert row['elapsed_seconds']==2 and row['request_capture']['before_call_seconds']==10
    assert row['request_capture']['after_call_seconds']==7 and row['diagnostic_archive_seconds']==7


def test_original_wrapper_with_fake_invoke_cannot_claim_registered_native_success(tmp_path,monkeypatch):
    from perfsage import native_unit
    b=module()
    monkeypatch.setattr(native_unit,'_invoke',lambda *args:{'fake':'not native'})
    e=b._capture_native_request(state(),tmp_path,'native_execute',{},native_unit.execute)
    assert e['known_native_wrapper'] is False and e['invoke_callable']['known_source'] is False


def test_implementation_descriptor_is_small_frozen_snapshot(tmp_path):
    b=module();s=state();e=b._capture_native_request(s,tmp_path,'native_execute',{},fake)
    s['implementation']['artifact_sha256']='b'*64
    assert e['implementation']==dict(abi=1,artifact_sha256='a'*64)


def test_native_cancelled_error_propagates_without_evidence_fallback(tmp_path,monkeypatch):
    from perfsage.native_unit import NativeUnitCancelled
    b=module()
    def cancel(*args):raise NativeUnitCancelled('cancelled')
    monkeypatch.setattr(b,'_request_digest',cancel)
    with pytest.raises(NativeUnitCancelled):b._capture_native_request(state(),tmp_path,'native_execute',{},fake)
