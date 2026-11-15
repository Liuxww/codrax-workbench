"""Real native streaming preserves complete checkpoint/reduction contracts."""
from contextlib import nullcontext,contextmanager
from copy import deepcopy
import hashlib
import io
import json
import math

import pytest

from perfsage import native_unit
from perfsage.json_stream import read_json_chunks
from perfsage.vnext.checkpoint_codec import decode
from perfsage.vnext.native_checkpoints import _save_outcome,_save_native_checkpoint,_load_outcome


def without_probe_timings(value):
    """Independent native calls have different probe timings, not different facts."""
    if isinstance(value,list):return [without_probe_timings(row) for row in value]
    if not isinstance(value,dict):return value
    return {key:without_probe_timings({k:v for k,v in item.items() if k!='elapsed_ns'})
            if key=='runnable_contention' and isinstance(item,dict) else without_probe_timings(item)
            for key,item in value.items()}


def execution_request(tmp_path):
    from test_native_parallel_1_sources_scopes import _config,_source,FACT_TRACE
    from perfsage.vnext.native_execution import _request
    source=_source('stream-target',FACT_TRACE)
    source['sha256']=hashlib.sha256(FACT_TRACE.read_bytes()).hexdigest()
    manifest=dict(run_id='stream-run',config=_config(),sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'stream-unit','stream-fingerprint',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    return request


def test_incremental_numbers_strings_and_identity_are_exact():
    value={'id':2**100+1,'negative':-0.0,'float':0.1,'large':1e300,'text':'中文🙂'*50000,
           'nested':[None,True,False,[],{},[1,{'a':2}]]}
    actual=read_json_chunks(io.BytesIO(json.dumps(value,ensure_ascii=False).encode()))
    assert actual==value and type(actual['id']) is int
    assert math.copysign(1,actual['negative'])==-1


def test_incremental_reader_cancels_between_chunks():
    stream=io.BytesIO(json.dumps({'text':'x'*300000}).encode())
    with pytest.raises(native_unit.NativeUnitCancelled):
        read_json_chunks(stream,cancelled=lambda:stream.tell()>=65536)


@pytest.mark.parametrize('raw',[b'',b'{} trailing',b'{} {}'])
def test_incremental_reader_rejects_incomplete_or_trailing_documents(raw):
    with pytest.raises(ValueError):read_json_chunks(io.BytesIO(raw))


def test_checkpoint_stream_preserves_complete_outcome_and_source_assets(tmp_path):
    request=execution_request(tmp_path);before=deepcopy(request)
    original=native_unit.execute(request);original.pop('diagnostics',None)
    reference,header=_save_native_checkpoint(tmp_path/'stream',request,nullcontext,lambda:False)
    restored=_load_outcome(reference)
    assert request==before and without_probe_timings(restored)==without_probe_timings(original)
    assert 'findings' not in header['analysis'] and 'payload' not in header['receipt']
    assert restored['continuation']['assets']==original['continuation']['assets']
    assert reference['sha256']==hashlib.sha256(open(reference['path'],'rb').read()).hexdigest()
    assert reference['bytes']==header['streamed_bytes']
    assert header['streamed_bytes']>0


def test_stream_chunks_are_bounded_and_same_durable_business_json(tmp_path):
    request=execution_request(tmp_path);chunks=[];started=[]
    header=native_unit.execute_checkpoint(request,chunks.append,on_stream=lambda:started.append(True))
    assert started==[True] and chunks and max(map(len,chunks))<=65536
    actual=decode(json.loads(b''.join(chunks)))
    expected=native_unit.execute(request);expected.pop('diagnostics',None)
    assert without_probe_timings(actual)==without_probe_timings(expected) and header['streamed_bytes']==sum(map(len,chunks))


@pytest.mark.parametrize('mode',['cancel','writer','gate'])
def test_stream_failure_preserves_previous_checkpoint_and_cleans_temporary(tmp_path,mode):
    request=execution_request(tmp_path)
    old=native_unit.execute(request);old_reference=_save_outcome(tmp_path/'saved',request,old,nullcontext,lambda:False)
    old_bytes=open(old_reference['path'],'rb').read();cancelled=[False]
    if mode=='writer':
        def write(chunk):raise OSError('disk writer failed')
        with pytest.raises(OSError,match='disk writer failed'):
            native_unit.execute_checkpoint(request,write)
    else:
        @contextmanager
        def guard():
            if mode=='gate':cancelled[0]=True
            yield
        def started():
            if mode=='cancel':cancelled[0]=True
        with pytest.raises(native_unit.NativeUnitCancelled):
            _save_native_checkpoint(tmp_path/'saved',request,guard,lambda:cancelled[0],on_stream=started)
    assert open(old_reference['path'],'rb').read()==old_bytes
    assert not list((tmp_path/'saved').glob('*.tmp'))


def test_streamed_reduce_matches_original_and_cleans_scratch(tmp_path):
    from test_native_version_memory import request
    data=request(tmp_path/'input',4,20,comparison=True)
    data['reduction_workspace']=str(tmp_path)
    expected=native_unit.reduce(data);progress=[]
    actual=native_unit.reduce_streamed(data,workspace=tmp_path,progress=progress.append)
    assert actual==expected and progress[-1]['phase']=='result_decoding'
    assert not list(tmp_path.glob('perfsage-reduce-*.tmp'))


def test_production_checkpoint_stream_and_replay_keep_reference(tmp_path):
    from perfsage.vnext.native_execution import _execute_jobs
    request=execution_request(tmp_path);job={'request':request,'batch':{'sources':request['manifest']['sources']}}
    config=request['manifest']['config']
    first=_execute_jobs(tmp_path,[job],config,2,nullcontext,lambda:False,resume=False,checkpoint_stream=True)
    second=_execute_jobs(tmp_path,[job],config,2,nullcontext,lambda:False,resume=True,checkpoint_stream=True)
    assert first==second and first[0]['continuation_observation_ids']==second[0]['continuation_observation_ids']


def test_streamed_reduce_cancellation_still_rejects_before_execution(tmp_path):
    from test_native_version_memory import request
    data=request(tmp_path/'input',2,1)
    with pytest.raises(native_unit.NativeUnitCancelled):
        native_unit.reduce_streamed(data,workspace=tmp_path,cancelled=lambda:True)


def owned_request(tmp_path, codrax=None):
    from test_native_unit_sources_production import TRACE
    from test_native_tool_boundary import FRAME_PREFIX
    from perfsage.vnext.configuration import load_configuration
    from perfsage.vnext.native_execution import _request
    trace=tmp_path/'actual.ftrace'
    trace.write_text(FRAME_PREFIX+TRACE.replace('sched_switch:','unused_event:'),encoding='utf8')
    config=load_configuration();config['jank_detection']['mode']='frame_duration'
    config['trace_streamer']={'enabled':False};config['llm']={'enabled':False};config['codrax']['enabled']=True
    if codrax:config['codrax'].update(codrax)
    source=dict(source_id='s',path=str(trace),format='text_ftrace',
                sha256=hashlib.sha256(trace.read_bytes()).hexdigest(),side='target',status='observed')
    manifest=dict(run_id='test',config=config,sources=[source],metrics=[],local_scopes=[])
    request=_request(manifest,'unit','fp',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'native-facts'))]
    return request,native_unit.execute(request)


def test_owned_tool_plan_apply_and_checkpoint_match_existing_transport(tmp_path):
    from perfsage.vnext.native_tools import _native
    from test_native_tool_boundary import reply
    request,original=owned_request(tmp_path)
    expected_plan=_native('plan',original,lambda:False,state={})
    assert expected_plan['plan']['codrax']
    expected=_native('apply',original,lambda:False,plan=expected_plan['plan'],replies=reply(expected_plan['plan']))
    expected.pop('diagnostics',None)
    with native_unit.execute_owned(request) as owned:
        planned=_native('plan',owned,lambda:False,state={})
        assert without_probe_timings(planned)==without_probe_timings(expected_plan)
        assert _native('apply',owned,lambda:False,plan=planned['plan'],replies=reply(planned['plan'])) is owned
        ref,header=_save_native_checkpoint(tmp_path/'owned',request,nullcontext,lambda:False,producer=owned.write_checkpoint)
        assert 'findings' not in header['analysis']
        assert without_probe_timings(_load_outcome(ref))==without_probe_timings(expected)
        with pytest.raises(native_unit.NativeUnitRejected,match='consumed'):
            owned.plan_tools({},lambda:False)
    owned.close()
    with pytest.raises(native_unit.NativeUnitRejected,match='closed'):
        owned.plan_tools({},lambda:False)


def test_owned_production_tools_replay_reuses_successful_reply(tmp_path,monkeypatch):
    from perfsage.vnext import codrax_runner
    from perfsage.vnext.native_execution import _execute_jobs
    request,original=owned_request(tmp_path,codrax=dict(executables=[dict(id='fake',path='unused')],timeout_seconds=1));calls=[]
    def tool(*args,**kwargs):
        calls.append(args[2]);return dict(result=dict(status='unknown',conclusions=[]))
    monkeypatch.setattr(codrax_runner,'_execute',tool)
    config=request['manifest']['config']
    job={'request':request,'batch':{'sources':request['manifest']['sources']}}
    first=_execute_jobs(tmp_path,[job],config,2,nullcontext,lambda:False,resume=False,checkpoint_stream=True)
    replay=_execute_jobs(tmp_path,[job],config,2,nullcontext,lambda:False,resume=True,checkpoint_stream=True)
    assert first==replay and len(calls)==1
    assert calls[0]['preanalysis']['schema']=='perfsage-preanalysis/2'
    assert without_probe_timings(calls[0]['preanalysis']['finding'])==without_probe_timings(original['analysis']['findings'][0])


def test_owned_writer_failure_never_replaces_checkpoint(tmp_path):
    request=execution_request(tmp_path)
    original=native_unit.execute(request)
    ref=_save_outcome(tmp_path/'saved',request,original,nullcontext,lambda:False)
    before=open(ref['path'],'rb').read()
    with native_unit.execute_owned(request) as owned:
        def broken(chunk):raise OSError('owned disk failure')
        with pytest.raises(OSError,match='owned disk failure'):
            owned.write_checkpoint(broken,cancelled=lambda:False)
    assert open(ref['path'],'rb').read()==before


def test_owned_tool_reservation_survives_reexecution_without_spending_twice(tmp_path):
    request,_=owned_request(tmp_path)
    with native_unit.execute_owned(request) as owned:
        planned=owned.plan_tools({},lambda:False)
        assert planned['plan']['codrax']
    with native_unit.execute_owned(request) as replay:
        with pytest.raises(native_unit.NativeUnitCancelled):
            replay.plan_tools(planned['state'],lambda:True)
        assert without_probe_timings(replay.plan_tools(planned['state'],lambda:False))==without_probe_timings(planned)
